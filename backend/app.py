"""Manga workspace API for API Gateway HTTP API payload 2.0."""

import base64
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
import json
import logging
import math
import os
import re
import struct
import uuid
import zlib

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import ClientError, BotoCoreError

LOG = logging.getLogger(__name__)
LOG.setLevel(os.environ.get("APP_LOG_LEVEL", "INFO").upper())
MIME_TYPES = {"image/jpeg": "jpg", "image/png": "png"}
MAX_PANELS = 30
LANGUAGES = {"en", "ja", "ko", "zh", "zh-TW", "es", "fr", "de"}
DENIED = {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation",
          "UnauthorizedException", "AuthorizationError", "403"}
FRONTEND_ROUTES = {
    "GET /": ("index.html", "text/html"),
    "GET /app.js": ("app.js", "application/javascript"),
    "GET /style.css": ("style.css", "text/css"),
    "GET /config.js": ("config.js", "application/javascript"),
}


class ApiError(Exception):
    def __init__(self, status, message, **details):
        self.status = status
        self.payload = {"message": message, **details}


@lru_cache
def client(service):
    return boto3.client(service, config=Config(
        signature_version="s3v4" if service == "s3" else None,
        connect_timeout=3, read_timeout=8, retries={"total_max_attempts": 1},
    ))


@lru_cache
def table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def aws(action, call, **params):
    try:
        return call(**params)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "Unknown")
        if code in DENIED:
            raise ApiError(403, f"AWS 拒絕 {action}。請確認課程允許既有 Lambda 角色執行此動作。",
                           permission=action) from None
        if code == "ConditionalCheckFailedException":
            raise ApiError(409, "漫畫已變更，請重新開啟後再操作。") from None
        if code in {"NoSuchKey", "NotFound", "404"}:
            raise ApiError(409, "圖片尚未上傳或已不存在。") from None
        if code == "InvalidS3ObjectException":
            raise ApiError(422, "Rekognition 無法讀取 S3 圖片版本。請檢查區域及 s3:GetObjectVersion。") from None
        if code in {"InvalidImageFormatException", "ImageTooLargeException"}:
            raise ApiError(422, f"AWS 無法處理這張圖片（{code}）。") from None
        raise ApiError(502, f"AWS 動作 {action} 失敗（{code}）。") from None
    except BotoCoreError:
        raise ApiError(502, f"無法連線到 {action} 的 AWS 端點，請確認區域與服務可用性。") from None


def now():
    return datetime.now(timezone.utc).isoformat()


def number(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(type(value).__name__)


def reply(status, payload):
    return {"statusCode": status, "headers": {
        "content-type": "application/json; charset=utf-8", "cache-control": "no-store",
    }, "body": json.dumps(payload, ensure_ascii=False, default=number)}


def key_for(sub, comic_id):
    return {"PK": f"USER#{sub}", "SK": f"COMIC#{comic_id}"}


def bucket():
    return os.environ["IMAGE_BUCKET"]


def max_upload():
    return min(int(os.environ.get("MAX_UPLOAD_BYTES", "10485760")), 15 * 1024 * 1024)


def public(item):
    return {k: v for k, v in item.items() if k not in {"PK", "SK", "objectKey", "version", "ocrJobId"}}


def save(item):
    revision = item["revision"]
    item["revision"] += 1
    aws("dynamodb:PutItem", table().put_item, Item=item,
        ConditionExpression="revision = :expected",
        ExpressionAttributeValues={":expected": revision})


def request_body(event):
    try:
        body = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body, validate=True)
        if len(body) > 1_000_000:
            raise ValueError
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, TypeError):
        pass
    raise ApiError(400, "請傳入有效的 JSON 物件。")


def create_upload(sub, body):
    name, mime, size = (body.get(k) for k in ("name", "contentType", "size"))
    source = body.get("sourceLanguage")
    if source is not None and (not isinstance(source, str) or source not in LANGUAGES):
        raise ApiError(400, "原文語言無效。")
    if not isinstance(name, str) or not name.strip() or len(name) > 160:
        raise ApiError(400, "請輸入 1 至 160 字元的圖片名稱。")
    if not isinstance(mime, str) or mime not in MIME_TYPES:
        raise ApiError(400, "請選擇 JPEG 或 PNG。")
    if type(size) is not int or not 8 <= size <= max_upload():
        raise ApiError(400, f"圖片大小上限為 {max_upload()} bytes。")
    comic_id = uuid.uuid4().hex
    object_key = f"users/{sub}/{comic_id}.{MIME_TYPES[mime]}"
    upload = aws("s3:PutObject", client("s3").generate_presigned_post,
                 Bucket=bucket(), Key=object_key, Fields={"Content-Type": mime},
                 Conditions=[{"Content-Type": mime}, ["content-length-range", size, size]],
                 ExpiresIn=300)
    item = {**key_for(sub, comic_id), "id": comic_id, "name": name.strip(),
            "objectKey": object_key, "contentType": mime, "size": size,
            "createdAt": now(), "status": "pending", "revision": 0, "panels": []}
    if source:
        item["sourceLanguage"] = source
    aws("dynamodb:PutItem", table().put_item, Item=item, ConditionExpression="attribute_not_exists(PK)")
    return reply(201, {"id": comic_id, "upload": upload})


def complete_upload(item):
    if item.get("version"):
        return
    response = aws("s3:GetObject", client("s3").get_object, Bucket=bucket(),
                   Key=item["objectKey"], Range="bytes=0-7")
    stream = response["Body"]
    try:
        prefix = stream.read()
    finally:
        stream.close()
    signature = b"\x89PNG\r\n\x1a\n" if item["contentType"] == "image/png" else b"\xff\xd8\xff"
    if (not prefix.startswith(signature) or response.get("ContentType") != item["contentType"]
            or response.get("ContentRange", "").rsplit("/", 1)[-1] != str(item["size"])):
        raise ApiError(422, "圖片內容、格式或大小與上傳宣告不符。")
    if not response.get("VersionId") or response["VersionId"] == "null":
        raise ApiError(503, "漫畫 Bucket 必須啟用版本控制，才能鎖定已驗證的圖片。")
    item.update(version=response["VersionId"], status="ready")
    save(item)


def queue_mokuro(item, sub):
    worker = os.environ.get("MOKURO_WORKER_ARN")
    if not worker or item.get("sourceLanguage") != "ja" or item["panels"] or item.get("ocrStatus"):
        return
    job_id = uuid.uuid4().hex
    item.update(ocrJobId=job_id, ocrStatus="queued", ocrQueuedAt=now())
    save(item)
    try:
        result = aws("lambda:InvokeFunction", client("lambda").invoke, FunctionName=worker,
                     InvocationType="Event", Payload=json.dumps({
                         "operation": "ocr", "sub": sub, "comicId": item["id"], "jobId": job_id,
                     }).encode())
        if result.get("StatusCode") != 202:
            raise ApiError(502, "Mokuro Lambda 未接受非同步任務。")
    except ApiError as exc:
        item.update(ocrStatus="failed", ocrError=exc.payload["message"])
        try:
            save(item)
        except ApiError:
            LOG.warning("Could not record Mokuro submission failure")
        raise


def cancel_pending_ocr(item):
    if item.get("ocrStatus") in {"queued", "failed"}:
        item["ocrStatus"] = "superseded"
        item.pop("ocrError", None)


def list_comics(sub, event):
    params = event.get("queryStringParameters") or {}
    cursor = params.get("cursor")
    query = {"KeyConditionExpression": Key("PK").eq(f"USER#{sub}") & Key("SK").begins_with("COMIC#"),
             "ProjectionExpression": "id, #name, createdAt, #status", "Limit": 50,
             "ExpressionAttributeNames": {"#name": "name", "#status": "status"}}
    if cursor is not None:
        if not re.fullmatch(r"[a-f0-9]{32}", cursor):
            raise ApiError(400, "無效的分頁參數。")
        query["ExclusiveStartKey"] = key_for(sub, cursor)
    result = aws("dynamodb:Query", table().query, **query)
    last = result.get("LastEvaluatedKey")
    return reply(200, {"comics": result["Items"], "cursor": last["SK"][6:] if last else None})


def valid_text(value, max_bytes):
    if not isinstance(value, str):
        return False
    try:
        return len(value.encode("utf-8")) <= max_bytes
    except UnicodeEncodeError:
        return False


def edit_panels(item, body):
    incoming = body.get("panels")
    if type(body.get("revision")) is not int or body["revision"] != item["revision"]:
        raise ApiError(409, "漫畫已變更，請重新開啟後再操作。")
    if not isinstance(incoming, list) or len(incoming) > MAX_PANELS:
        raise ApiError(400, f"每頁最多可儲存 {MAX_PANELS} 個框選。")
    existing = {p["id"]: p for p in item["panels"]}
    panels, seen = [], set()
    for panel in incoming:
        if not isinstance(panel, dict):
            raise ApiError(400, "框選資料格式錯誤。")
        panel_id = panel.get("id")
        if not isinstance(panel_id, str) or not re.fullmatch(r"[a-f0-9]{32}", panel_id) or panel_id in seen:
            raise ApiError(400, "框選 ID 無效或重複。")
        seen.add(panel_id)
        coords = [panel.get(k) for k in ("x", "y", "w", "h")]
        if any(type(v) not in (int, float) or not 0 <= v <= 1 or not math.isfinite(v) for v in coords):
            raise ApiError(400, "框選座標必須介於 0 與 1 之間。")
        x, y, w, h = (Decimal(str(round(v, 6))) for v in coords)
        if w < Decimal("0.005") or h < Decimal("0.005") or x + w > 1 or y + h > 1:
            raise ApiError(400, "框選過小或超出圖片。")
        record = {"id": panel_id, "x": x, "y": y, "w": w, "h": h}
        old = existing.get(panel_id, {})
        if all(old.get(k) == v for k, v in record.items()):
            record = dict(old)
        if "text" in panel:
            original = panel["text"]
            if not valid_text(original, 4000):
                raise ApiError(400, "每格原文最多 4,000 UTF-8 bytes。")
            if original != record.get("text", ""):
                record.pop("translation", None)
                record.pop("target", None)
                record["text"] = original
        if "translation" in panel:
            translation = panel["translation"]
            target = panel.get("target")
            if not valid_text(translation, 8000):
                raise ApiError(400, "每格譯文最多 8,000 UTF-8 bytes。")
            if translation.strip():
                if not isinstance(target, str) or target not in LANGUAGES:
                    raise ApiError(400, "請選擇有效的譯文語言。")
                record.update(translation=translation, target=target)
            else:
                record.pop("translation", None)
                record.pop("target", None)
        panels.append(record)
    status = "ready"
    if any(panel.get("translation") for panel in panels):
        status = "translated"
    elif item["status"] == "recognized" and any(panel.get("text") for panel in panels):
        status = "recognized"
    item.update(panels=panels, status=status)
    cancel_pending_ocr(item)
    item.pop("taskError", None)
    save(item)


def recognize(item):
    if not item["panels"]:
        raise ApiError(400, "請先框選並儲存至少一格。")
    result = aws("rekognition:DetectText", client("rekognition").detect_text, Image={
        "S3Object": {"Bucket": bucket(), "Name": item["objectKey"], "Version": item["version"]},
    })
    lines = []
    for detection in result["TextDetections"]:
        if detection["Type"] == "LINE":
            box = detection["Geometry"]["BoundingBox"]
            lines.append((box["Top"] + box["Height"] / 2, box["Left"] + box["Width"] / 2,
                          detection["DetectedText"]))
    lines.sort()
    for panel in item["panels"]:
        raw = "\n".join(text for y, x, text in lines
                        if panel["x"] <= x <= panel["x"] + panel["w"]
                        and panel["y"] <= y <= panel["y"] + panel["h"])
        panel["text"] = raw.encode("utf-8")[:4000].decode("utf-8", errors="ignore")
        panel.pop("translation", None)
        panel.pop("target", None)


def run_task(item, operation, success):
    try:
        operation()
    except ApiError as exc:
        if exc.status != 400:
            item.update(status="failed", taskError=exc.payload["message"])
            try:
                save(item)
            except ApiError:
                LOG.warning("Could not persist task error status")
        raise
    item["status"] = success
    cancel_pending_ocr(item)
    item.pop("taskError", None)
    save(item)


def check_mokuro_worker(worker):
    if not isinstance(worker, str) or not re.fullmatch(r"arn:aws:lambda:[a-z0-9-]+:\d{12}:function:[a-zA-Z0-9_-]+:\d+", worker):
        raise ApiError(400, "請提供已發佈版本的 Mokuro Lambda ARN。")
    result = aws("lambda:InvokeFunction", client("lambda").invoke, FunctionName=worker,
                 Payload=b'{"operation":"ready"}')
    with result["Payload"] as payload:
        diagnostics = json.load(payload)
    if result.get("FunctionError") or not diagnostics.get("ok"):
        raise ApiError(502, diagnostics.get("message", "Mokuro Lambda 權限檢查失敗。"))
    return reply(200, {"message": "Mokuro Lambda 權限檢查通過。"})


def capability_probe():
    """Verify OCR permission with a synthetic image."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    size = 96
    rows = (b"\x00" + b"\xff" * size) * size
    image = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 0, 0, 0, 0))
             + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    aws("rekognition:DetectText", client("rekognition").detect_text, Image={"Bytes": image})
    worker = os.environ.get("MOKURO_WORKER_ARN")
    if worker:
        check_mokuro_worker(worker)
    return reply(200, {"message": "AWS Rekognition 權限檢查通過。"})


def serve_frontend(route):
    key, content_type = FRONTEND_ROUTES[route]
    result = aws("s3:GetObject", client("s3").get_object,
                 Bucket=os.environ["FRONTEND_BUCKET"], Key=key)
    stream = result["Body"]
    try:
        content = stream.read(1_048_577)
    finally:
        stream.close()
    if len(content) > 1_048_576:
        raise ApiError(503, "前端檔案超過 1 MiB。")
    return {"statusCode": 200, "headers": {
        "content-type": f"{content_type}; charset=utf-8",
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
    }, "body": content.decode("utf-8")}


def dispatch(event):
    if event == {"operation": "checkAppPermissions"}:
        return capability_probe()
    if set(event) == {"operation", "workerArn"} and event["operation"] == "checkMokuroPermission":
        return check_mokuro_worker(event["workerArn"])
    route = event.get("routeKey")
    if route in FRONTEND_ROUTES:
        return serve_frontend(route)
    claims = event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {})
    sub = claims.get("sub", "")
    if not isinstance(sub, str) or not re.fullmatch(r"[a-fA-F0-9-]{36}", sub):
        raise ApiError(401, "請先登入。")
    if route == "POST /uploads":
        return create_upload(sub, request_body(event))
    if route == "GET /comics":
        return list_comics(sub, event)
    comic_id = (event.get("pathParameters") or {}).get("comicId", "")
    if not re.fullmatch(r"[a-f0-9]{32}", comic_id):
        raise ApiError(404, "找不到漫畫。")
    key = key_for(sub, comic_id)
    item = aws("dynamodb:GetItem", table().get_item, Key=key, ConsistentRead=True).get("Item")
    if not item:
        raise ApiError(404, "找不到漫畫。")
    if route == "DELETE /comics/{comicId}":
        aws("s3:DeleteObject", client("s3").delete_object, Bucket=bucket(), Key=item["objectKey"])
        aws("dynamodb:DeleteItem", table().delete_item, Key=key)
        return reply(200, {"deleted": True})
    if route == "POST /comics/{comicId}/complete":
        complete_upload(item)
        queue_mokuro(item, sub)
    elif route == "GET /comics/{comicId}":
        details = public(item)
        if item.get("version"):
            details["imageUrl"] = aws("s3:GetObjectVersion", client("s3").generate_presigned_url,
                                      ClientMethod="get_object", Params={"Bucket": bucket(),
                                      "Key": item["objectKey"], "VersionId": item["version"]}, ExpiresIn=300)
        return reply(200, details)
    elif not item.get("version"):
        raise ApiError(409, "請先完成圖片上傳。")
    elif route == "PATCH /comics/{comicId}/panels":
        edit_panels(item, request_body(event))
    elif route == "POST /comics/{comicId}/recognize":
        run_task(item, lambda: recognize(item), "recognized")
    else:
        raise ApiError(404, "找不到操作。")
    return reply(200, public(item))


def lambda_handler(event, context):
    try:
        response = dispatch(event)
    except ApiError as exc:
        response = reply(exc.status, exc.payload)
    except Exception as exc:
        LOG.error("Unexpected error type=%s", type(exc).__name__)
        response = reply(500, {"message": "伺服器處理失敗，請用 CloudWatch 查詢請求狀態。"})
    LOG.info("request=%s status=%s", getattr(context, "aws_request_id", "-"), response["statusCode"])
    return response
