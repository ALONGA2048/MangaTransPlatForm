"""The public-facing Cotrans workbench. The worker is reached over the private network."""
from contextlib import asynccontextmanager
import os
import json
from starlette.formparsers import MultiPartParser, MultiPartException
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
import httpx

import library

WEB = Path(__file__).resolve().parent
PUBLIC_ORIGIN = os.environ.get("PUBLIC_ORIGIN", "http://127.0.0.1:8080").rstrip("/")
PRIVATE_ADDRESS = os.environ.get("COTRANS_WORKER_URL", "").rstrip("/")
WORKER_TOKEN = Path("/run/secrets/cotrans-worker-token")
LOCAL_NAMES = {"127.0.0.1:8080", "localhost:8080"}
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


app = FastAPI(lifespan=startup)
app.include_router(library.router)
app.mount("/desk", StaticFiles(directory=WEB / "desk"), name="desk")


@app.middleware("http")
async def same_origin(request, call_next):
    host = request.headers.get("host", "")
    if host not in LOCAL_NAMES | {urlsplit(PUBLIC_ORIGIN).netloc}:
        return JSONResponse({"detail": "Invalid host"}, 400)
    path = request.url.path
    if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("origin") != PUBLIC_ORIGIN:
        return JSONResponse({"detail": "Origin not allowed"}, 403)
    if path == "/api/library/register" and os.getenv("ALLOW_SIGNUP") != "1":
        return JSONResponse({"detail": "請聯絡管理員取得帳號。"}, 403)
    requires_login = (
        path == TRANSLATE or path in {"/claude/status", "/hymt/status"}
        or (path.startswith("/api/library/books") and os.getenv("PUBLIC_LIBRARY") != "1")
    )
    if requires_login:
        with library.database() as db:
            if not library.account(db, request):
                return JSONResponse({"detail": "請先登入。"}, 401)
    response = await call_next(request)
    if requires_login or path.startswith("/api/library"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


def worker_headers():
    if not PRIVATE_ADDRESS or not WORKER_TOKEN.is_file():
        raise HTTPException(503, "翻譯後端尚未設定。")
    token = WORKER_TOKEN.read_text().strip()
    if len(token) < 32:
        raise HTTPException(503, "內部認證未設定。")
    return {"X-Cotrans-Token": token}


async def translate_title(lang, title, engine="claude"):
    if engine == "hymt" and not (await hymt_status_for_app())["ready"]:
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
    if os.getenv("ENABLE_HYMT") != "1":
        html = html.replace('<option value="hymt">Hy-MT3 1.8B · 私有伺服器 Q8_0</option>', '')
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
            engine = json.loads(fields["config"])["translator"]["translator"]
        finally:
            await fields.close()
    except (MultiPartException, KeyError, TypeError, ValueError):
        raise HTTPException(422, "請明確指定翻譯模型。")
    if engine not in ("hymt", "claude"):
        raise HTTPException(422, "未知翻譯模型。")
    if engine == "hymt" and not (await hymt_status(request))["ready"]:
        raise HTTPException(503, "Hy-MT3 尚未就緒。")
    headers = worker_headers()
    headers["Content-Type"] = request.headers.get("content-type", "application/octet-stream")
    client = request.app.state.worker
    outbound = client.build_request("POST", TRANSLATE, headers=headers, content=bytes(data))
    try:
        upstream = await client.send(outbound, stream=True)
    except httpx.HTTPError as error:
        raise HTTPException(502, "翻譯後端暫時無法連線。") from error
    if upstream.status_code != 200:
        await upstream.aclose()
        raise HTTPException(upstream.status_code, "翻譯後端拒絕請求。")
    return StreamingResponse(upstream.aiter_bytes(), media_type="application/octet-stream",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
                             background=BackgroundTask(upstream.aclose))
