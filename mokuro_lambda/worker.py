"""Mokuro image Lambda. Direct invocation only; never accepts model files."""

import base64
from decimal import Decimal
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import uuid

MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_PANELS = 30
MODEL_DIR = Path("/opt/mokuro/model")
DETECTOR = Path("/opt/mokuro/cache/manga-ocr/comictextdetector.pt")


class WorkerError(Exception):
    def __init__(self, message, permission=None):
        super().__init__(message)
        self.permission = permission


def aws(action, call, **kwargs):
    from botocore.exceptions import ClientError

    try:
        return call(**kwargs)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "Unknown")
        if code == "ConditionalCheckFailedException":
            raise
        if code.startswith(("AccessDenied", "Unauthorized")) or code in {"403", "Forbidden"}:
            raise WorkerError(f"AWS 拒絕 {action}。", action) from None
        raise WorkerError(f"AWS 動作 {action} 失敗（{code}）。") from None


@lru_cache
def table():
    import boto3

    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


@lru_cache
def s3():
    import boto3

    return boto3.client("s3")


@lru_cache
def engine():
    import torch
    from mokuro.manga_page_ocr import MangaPageOcr

    if not DETECTOR.is_file() or not (MODEL_DIR / "pytorch_model.bin").is_file():
        raise WorkerError("容器缺少已封裝的 Mokuro 模型。")
    torch.set_num_threads(2)
    # The upstream detector needs legacy checkpoint loading for its bundled model.
    # Only this fixed, build-time file is allowed through that loader.
    original_load = torch.load

    def load_detector(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and Path(file).resolve() == DETECTOR:
            kwargs["weights_only"] = False
        return original_load(file, *args, **kwargs)

    torch.load = load_detector
    try:
        return MangaPageOcr(pretrained_model_name_or_path=str(MODEL_DIR), force_cpu=True)
    finally:
        torch.load = original_load


def detect(data):
    from io import BytesIO
    from PIL import Image, ImageOps, UnidentifiedImageError

    if not data or len(data) > MAX_IMAGE_BYTES:
        raise WorkerError("OCR 圖片大小超出限制。")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="mokuro-") as folder:
        path = Path(folder) / "page.png"
        try:
            with Image.open(BytesIO(data)) as image:
                if image.format not in {"JPEG", "PNG"} or image.width * image.height > 30_000_000:
                    raise WorkerError("OCR 僅接受像素數不超過 3,000 萬的 JPEG 或 PNG。")
                ImageOps.exif_transpose(image).convert("RGB").save(path)
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            raise WorkerError("OCR 無法解碼圖片。") from exc
        output = engine()(path)
    return output, round(time.monotonic() - start, 2)


def as_panels(output):
    width, height = output["img_width"], output["img_height"]

    def axis(start, end, size):
        limit = 1_000_000
        low = round(min(limit, max(0, start / size * limit)))
        high = round(min(limit, max(0, end / size * limit)))
        if high <= low:
            return None
        extent = max(5000, high - low)
        origin = min(limit - extent, max(0, (low + high - extent) // 2))
        return Decimal(origin).scaleb(-6), Decimal(extent).scaleb(-6)

    panels = []
    for block in output["blocks"]:
        text = "\n".join(block["lines"]).strip()
        if not text:
            continue
        box = block["box"]
        if len(box) != 4 or not all(math.isfinite(value) for value in box):
            continue
        x_axis = axis(box[0], box[2], width)
        y_axis = axis(box[1], box[3], height)
        if x_axis and y_axis:
            x, w = x_axis
            y, h = y_axis
            panels.append({"id": uuid.uuid4().hex, "x": x, "y": y, "w": w, "h": h,
                           "text": text.encode()[:4000].decode(errors="ignore")})
    if not panels:
        raise WorkerError("Mokuro 未辨識到可用文字框。")
    if len(panels) > MAX_PANELS:
        raise WorkerError(f"Mokuro 找到 {len(panels)} 格，超過每頁 {MAX_PANELS} 格的上限。")
    return panels


def sample(data):
    output, seconds = detect(data)
    panels = as_panels(output)
    if not any(re.search(r"[\u3040-\u30ff\u3400-\u9fff]", panel["text"]) for panel in panels):
        raise WorkerError("單頁測試未辨識到日文文字。")
    return {"ok": True, "panelCount": len(panels), "seconds": seconds, "page": output}


def finish(item, panels=None, error=None):
    from botocore.exceptions import ClientError

    key = {"PK": item["PK"], "SK": item["SK"]}
    item["ocrStatus"] = "failed" if error else "done"
    if error:
        item["ocrError"] = str(error)
    else:
        item.update(status="recognized", panels=panels)
    revision = item["revision"]
    item["revision"] += 1
    try:
        aws("dynamodb:PutItem", table().put_item, Item=item,
            ConditionExpression="attribute_exists(PK) AND revision = :revision AND ocrJobId = :job AND #version = :version AND ocrStatus = :queued",
            ExpressionAttributeNames={"#version": "version"},
            ExpressionAttributeValues={":revision": revision, ":job": item["ocrJobId"],
                                       ":version": item["version"], ":queued": "queued"})
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return {"ok": True, "applied": False}
        raise
    return {"ok": not error, "applied": True}


def process_job(event):
    sub, comic_id, job_id = (event.get(k) for k in ("sub", "comicId", "jobId"))
    for value, pattern in ((sub, r"[a-fA-F0-9-]{36}"), (comic_id, r"[a-f0-9]{32}"), (job_id, r"[a-f0-9]{32}")):
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise WorkerError("Mokuro 任務識別碼不正確。")
    key = {"PK": f"USER#{sub}", "SK": f"COMIC#{comic_id}"}
    item = aws("dynamodb:GetItem", table().get_item, Key=key, ConsistentRead=True).get("Item")
    if not item or item.get("ocrJobId") != job_id or item.get("ocrStatus") != "queued":
        return {"ok": True, "applied": False}
    try:
        response = aws("s3:GetObjectVersion", s3().get_object, Bucket=os.environ["IMAGE_BUCKET"],
                       Key=item["objectKey"], VersionId=item["version"])
        stream = response["Body"]
        try:
            data = stream.read(MAX_IMAGE_BYTES + 1)
        finally:
            stream.close()
        output, _ = detect(data)
        panels = as_panels(output)
    except WorkerError as exc:
        return finish(item, error=exc)
    except Exception as exc:
        print(f"Mokuro inference failed: {type(exc).__name__}", file=sys.stderr)
        return finish(item, error=WorkerError("Mokuro 推論失敗。請查看 OCR Lambda 日誌。"))
    return finish(item, panels=panels)


def handler(event, context):
    try:
        operation = event.get("operation")
        if operation == "sample":
            result = sample(base64.b64decode(event["image"], validate=True))
            # The cloud deployment gate needs counts only, not the comic text.
            return {key: result[key] for key in ("ok", "panelCount", "seconds")}
        if operation == "ready":
            aws("dynamodb:GetItem", table().get_item, Key={"PK": "SYSTEM#OCR_CHECK", "SK": "CONFIG"})
            return {"ok": True}
        if operation == "ocr":
            return process_job(event)
        raise WorkerError("不支援的 OCR 操作。")
    except WorkerError as exc:
        if event.get("operation") == "ocr":
            # Let Lambda retry errors that could not be recorded on the comic.
            raise RuntimeError(str(exc)) from None
        return {"ok": False, "message": str(exc), "permission": exc.permission}


if __name__ == "__main__":
    path = Path(sys.argv[1])
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise SystemExit("OCR 圖片大小超出限制。")
    print(json.dumps(sample(path.read_bytes()), ensure_ascii=True, default=int))
