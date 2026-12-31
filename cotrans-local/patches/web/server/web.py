"""The public-facing Cotrans workbench. The worker is reached over the private network."""
from contextlib import asynccontextmanager
import os
import asyncio
import json
import re
import hashlib
import time
import struct
import logging
from starlette.formparsers import MultiPartParser, MultiPartException
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
import httpx

import library
import reviews

WEB = Path(__file__).resolve().parent
PUBLIC_ORIGIN = os.environ.get("PUBLIC_ORIGIN", "http://127.0.0.1:8080").rstrip("/")
PRIVATE_ADDRESS = os.environ.get("COTRANS_WORKER_URL", "").rstrip("/")
WORKER_TOKEN = Path("/run/secrets/cotrans-worker-token")
LOCAL_NAMES = {"127.0.0.1:5003", "localhost:5003", "100.78.121.25:5003"}
ALLOWED_ORIGINS = {PUBLIC_ORIGIN} | {"http://" + name for name in LOCAL_NAMES}
PROTECTED_READS = ("books",)
IMAGE_LIMIT = 16 * 1024 * 1024
TRANSLATE = "/translate/with-form/image/stream"


@asynccontextmanager
async def startup(app):
    async with httpx.AsyncClient(base_url=PRIVATE_ADDRESS or "http://127.0.0.1:5003",
                                  trust_env=False, timeout=httpx.Timeout(900, connect=5),
                                  limits=httpx.Limits(max_connections=5)) as client:
        app.state.worker = client
        yield


model_lock = asyncio.Lock()
app = FastAPI(lifespan=startup)
app.include_router(library.router)
app.include_router(reviews.router)
app.mount("/desk", StaticFiles(directory=WEB / "desk"), name="desk")


@app.middleware("http")
async def same_origin(request, call_next):
    host = request.headers.get("host", "")
    if host not in LOCAL_NAMES | {urlsplit(PUBLIC_ORIGIN).netloc}:
        return JSONResponse({"detail": "Invalid host"}, 400)
    path = request.url.path
    if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("origin") not in ALLOWED_ORIGINS:
        return JSONResponse({"detail": "Origin not allowed"}, 403)
    if path == "/api/library/register" and os.getenv("ALLOW_SIGNUP") != "1":
        return JSONResponse({"detail": "請聯絡管理員取得帳號。"}, 403)
    requires_login = (
        path.startswith("/api/reviews") or path == TRANSLATE or path in {"/claude/status", "/hymt/status"}
        or (path.startswith("/api/library/books") and os.getenv("PUBLIC_LIBRARY") != "1")
    )
    if requires_login:
        with library.database() as db:
            if not library.account(db, request):
                return JSONResponse({"detail": "請先登入。"}, 401)
    response = await call_next(request)
    if requires_login or path.startswith(("/api/library", "/api/reviews")):
        response.headers["Cache-Control"] = "private, no-store"
    return response


def worker_headers():
    if not PRIVATE_ADDRESS or not WORKER_TOKEN.is_file():
        raise HTTPException(503, "翻譯後端尚未設定。")
    token = WORKER_TOKEN.read_text().strip()
    if len(token) < 32:
        raise HTTPException(503, "內部認證未設定。")
    return {"X-Cotrans-Token": token}


async def render_review(page_id,edits):
    async with model_lock:
        try:
            response=await app.state.worker.post('/internal/cotrans/render',json={'page_id':page_id,'edits':edits},headers=worker_headers(),timeout=180)
        except httpx.HTTPError:
            raise HTTPException(502,'排版服務暫時無法連線。')
        if not response.is_success:
            try:detail=response.json().get('detail','重新排版失敗。')
            except ValueError:detail='重新排版失敗。'
            raise HTTPException(response.status_code,detail)
        return response.content

app.state.render_review=render_review


async def translate_title(lang, title, engine="claude"):
    async with model_lock:
        return await _translate_title(lang, title, engine)


async def _translate_title(lang, title, engine="claude"):
    if engine in ("hymt", "hymt7b") and not (await hymt_status_for_app())["ready"]:
        raise HTTPException(503, "Hy-MT3 未啟用。")
    try:
        result = await app.state.worker.post("/internal/cotrans/title",
                                              data={"lang": lang, "title": title, "engine": engine},
                                              headers=worker_headers())
        result.raise_for_status()
        return result.json()["title"]
    except (KeyError, ValueError, httpx.HTTPError) as error:
        raise HTTPException(502, "無法連線至書名翻譯服務。") from error


app.state.translate_title = translate_title


@app.get("/")
async def home():
    html = (WEB / "desk/home.html").read_text(encoding="utf-8")
    if os.getenv("DEMO_LOGIN_PREFILL") == "1":
        saved = library.LIBRARY_DATA / "initial-admin.txt"
        if saved.is_file():
            fields = saved.read_text(encoding="utf-8").splitlines()
            if len(fields) == 2:
                payload = json.dumps({"name": fields[0], "password": fields[1]}, ensure_ascii=True)
                payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
                html = html.replace("</head>", '<script type="application/json" id="demoLogin">' + payload + '</script></head>')
    if os.getenv("ENABLE_HYMT") != "1":
        html = re.sub(r'<option value="hymt(?:7b)?"[^>]*>.*?</option>', "", html)
    return HTMLResponse(html, headers={"Cache-Control":"no-store"})


@app.get("/health")
async def health():
    return {"ready": True}


@app.get("/hymt/status")
async def hymt_status(request: Request):
    return await hymt_status_for_app()


async def hymt_status_for_app():
    if os.getenv("ENABLE_HYMT") != "1":
        return {"ready": False}
    try:
        response = await app.state.worker.get("/hymt/status", headers=worker_headers(), timeout=8)
        return {"ready": response.is_success and response.json().get("ready") is True}
    except (ValueError, httpx.HTTPError):
        return {"ready": False}


@app.get("/claude/status")
async def claude_status(request: Request):
    try:
        reply = await request.app.state.worker.get("/claude/status", headers=worker_headers())
        reply.raise_for_status()
        return {"configured": reply.json().get("configured") is True}
    except (ValueError, httpx.HTTPError):
        raise HTTPException(502, "翻譯後端暫時無法連線。")


@app.post(TRANSLATE)
async def translate(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > IMAGE_LIMIT:
            raise HTTPException(413, "上傳上限 16 MiB。")
        data.extend(chunk)
    async def chunks():
        yield bytes(data)
        yield b""
    try:
        fields = await MultiPartParser(request.headers, chunks(), max_files=1, max_fields=1).parse()
        try:
            config = json.loads(fields["config"])
            engine = config["translator"]["translator"]
            filename = fields['image'].filename or 'image'
            image_hash = hashlib.sha256(await fields['image'].read()).hexdigest()
        finally:
            await fields.close()
    except (MultiPartException, KeyError, TypeError, ValueError):
        raise HTTPException(422, "請明確指定翻譯模型。")
    if engine not in ("hymt", "claude"):
        raise HTTPException(422, "未知翻譯模型。")
    if engine in ("hymt", "hymt7b") and not (await hymt_status(request))["ready"]:
        raise HTTPException(503, "Hy-MT3 尚未就緒。")
    headers = worker_headers()
    headers["Content-Type"] = request.headers.get("content-type", "application/octet-stream")
    client = request.app.state.worker
    outbound = client.build_request("POST", TRANSLATE, headers=headers, content=bytes(data))
    with library.database() as db:
        review_owner = library.require_account(db, request)["name"]
    started = time.monotonic()
    await model_lock.acquire()
    try:
        upstream = await client.send(outbound, stream=True)
    except BaseException:
        model_lock.release()
        raise
    if upstream.status_code != 200:
        await upstream.aclose()
        model_lock.release()
        raise HTTPException(upstream.status_code, "翻譯後端拒絕請求。")
    closed = False
    async def close():
        nonlocal closed
        if not closed:
            closed = True
            try:
                await upstream.aclose()
            finally:
                model_lock.release()
    async def content():
        try:
            buffer = bytearray()
            async for chunk in upstream.aiter_bytes():
                buffer.extend(chunk)
                while len(buffer) >= 5:
                    code, size = buffer[0], int.from_bytes(buffer[1:5], 'big')
                    if size > 128*1024*1024:
                        raise ValueError('Upstream frame too large')
                    if len(buffer) < size+5:
                        break
                    payload = bytes(buffer[5:size+5]); del buffer[:size+5]
                    if code == 0:
                        try:
                            info, payload = reviews.create_page(review_owner, payload, config, image_hash,
                                                                filename, time.monotonic()-started)
                        except Exception:
                            logging.exception('Cannot save correction snapshot')
                            info = {'error':'此頁訂正資料保存失敗，請重新翻譯後再試。'}
                        record = json.dumps(info, ensure_ascii=False).encode('utf8')
                        yield b'\x05'+len(record).to_bytes(4,'big')+record
                    yield bytes([code])+len(payload).to_bytes(4,'big')+payload
            if buffer:
                raise ValueError('Incomplete upstream stream')
        finally:
            await close()
    return StreamingResponse(content(), media_type="application/octet-stream",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
                             background=BackgroundTask(close))

