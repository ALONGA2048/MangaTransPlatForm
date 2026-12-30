"""Generate isolated frontend and worker source from the current desktop code."""
import json
from pathlib import Path
import shutil
import sys

local, root, web, worker = map(Path, sys.argv[1:5])
image = sys.argv[5]
worker_files = json.loads(sys.argv[6]) if len(sys.argv) > 6 else None

def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Local integration changed: {old[:90]}")
    return text.replace(old, new, 1)

def load(path):
    return path.read_text(encoding="utf-8-sig")

def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")

# The browser, the library API, and a small authenticated stream relay run on EC2 A.
(web / "server/desk").mkdir(parents=True)
for asset in (local / "server/desk").iterdir():
    if asset.is_file() and asset.suffix in {".html", ".js", ".css", ".png", ".webp", ".jpg", ".svg"}:
        shutil.copyfile(asset, web / "server/desk" / asset.name)
shutil.copyfile(root / "Dockerfile.web", web / "Dockerfile")
shutil.copyfile(root / "requirements.txt", web / "requirements.txt")
shutil.copyfile(root / "compose.web.yaml", web / "compose.yaml")
save(web / "server/web.py", load(root / "web.py"))

# Web gates the selectors at runtime.
for asset in ("home.html", "translator.js"):
    target = web / "server/desk" / asset
    save(target, load(target).replace("本機", "私有伺服器"))
library = load(local / "server/library.py")
first = library.index('    if engine == "hymt":')
end = library.index('    if len(translated) > 70:', library.index('    from manga_translator.translators.claude_local'))
library = library[:first] + """    if engine not in ("claude", "hymt"):
        raise HTTPException(400, "不支援此翻譯模型。")
    translated = await request.app.state.translate_title(lang, title.strip(), engine)
""" + library[end:]
library = replace_once(library, 'httponly=True, samesite="strict"',
                       'httponly=True, samesite="strict", secure=os.environ.get("PUBLIC_ORIGIN", "").startswith("https://")')
save(web / "server/library.py", "import os\n"+ library)

js = load(web / "server/desk/app.js")
js = replace_once(js, " $('downloadBook').hidden=!current?.shared;",
                   " $('downloadBook').hidden=!user || !current?.shared;")
js = replace_once(js, "    user=await libraryRequest('/login',data);",
                  "    user=await libraryRequest('/login',data);\n    await loadSharedBooks();")
js = replace_once(js, "    await libraryRequest('/logout',new FormData());",
                  "    await libraryRequest('/logout',new FormData());\n    sharedBooks=[];\n    refreshShelf();\n    loadSharedBooks().catch(()=>{});\n    location.hash='home';")
save(web / "server/desk/app.js", js)

# Only the worker needs OCR weights, the rendering stack, and the Claude config.
manifest = load(root / "compose.worker.yaml").replace("__COTRANS_IMAGE__", image)
files = (
    "server/main.py", "server/sent_data_internal.py",
    "manga_translator/config.py", "manga_translator/ocr/model_manga_ocr.py",
    "manga_translator/rendering/__init__.py", "manga_translator/rendering/comic_layout.py",
    "manga_translator/translators/hymt_local.py", "manga_translator/translators/__init__.py", "manga_translator/translators/claude_local.py",
    "fonts/NotoSansTC-VF.ttf",
)
mounts = "".join(f"      - ./app/{name}:/app/{name}:ro\n" for name in files)
manifest = replace_once(manifest, "volumes:\n  worker-results:", mounts+"volumes:\n  worker-results:")
save(worker / "compose.yaml", manifest)
for file in files:
    dest = worker / "app" / file
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(local / file, dest)
p = worker / "app/server/main.py"
main = load(p)
main = replace_once(main, "from server.library import router as library_router", "import hmac\nfrom fastapi.responses import JSONResponse")
main = replace_once(main, "app.include_router(library_router)\n", "")
main = replace_once(main, 'app.mount("/desk", StaticFiles(directory=str(BASE_DIR / "desk")), name="desk")\n', "")
first, end = main.index('@app.middleware("http")'), main.index("@app.get('/hymt/status')")
main = main[:first] + """WORKER_ROUTES = {
    ("GET", "/claude/status"),
    ("GET", "/hymt/status"),
    ("POST", "/translate/with-form/image/stream"),
    ("POST", "/internal/cotrans/title"),
}
TOKEN_PATH = Path("/run/secrets/cotrans-worker-token")


@app.middleware("http")
async def private_access(request, call_next):
    route = (request.method, request.url.path)
    if route not in WORKER_ROUTES:
        return JSONResponse({"detail": "Worker route not exposed"}, 404)
    try:
        token = TOKEN_PATH.read_text().strip()
    except OSError:
        return JSONResponse({"detail": "Worker token not configured"}, 503)
    # A container on bridge networking may see the Docker gateway as the
    # source. VPC source restriction is enforced by the EC2 security group.
    supplied = request.headers.get("X-Cotrans-Token", "")
    if len(token) < 32 or not token.isascii() or not supplied.isascii() or not hmac.compare_digest(token, supplied):
        return JSONResponse({"detail": "Unauthorized worker request"}, 401)
    return await call_next(request)


@app.post("/internal/cotrans/title")
async def worker_title(title: str = Form(...), lang: str = Form(...), engine: str = Form("claude")):
    if not title.strip() or len(title.strip()) > 70 or lang not in {"CHT", "ENG", "JPN", "KOR"}:
        raise HTTPException(400, "Check title and language.")
    if engine == "hymt":
        if not (await hymt_status())["ready"]:
            raise HTTPException(503, "Hy-MT3 unavailable")
        from manga_translator.translators.hymt_local import HyMTTranslator
        return {"title": await HyMTTranslator().translate_title(lang, title.strip())}
    if engine != "claude":
        raise HTTPException(400, "Unknown engine")
    from manga_translator.translators.claude_local import ClaudeTranslator
    translated = await ClaudeTranslator().translate_title(lang, title.strip())
    return {"title": translated}


""" + main[end:]
main = replace_once(main, "async def hymt_status():", """async def hymt_status():
    if os.getenv("ENABLE_HYMT") != "1":
        return {"ready": False}""")
pos = main.index("    conf = Config.parse_raw(config)", main.index("async def stream_image_form("))
end = pos + len("    conf = Config.parse_raw(config)")
main = main[:pos] + """    try:
        conf = Config.parse_raw(config)
    except ValueError:
        raise HTTPException(422, "Invalid translation config")
    if str(conf.translator.translator) == "hymt":
        if not (await hymt_status())["ready"]:
            raise HTTPException(503, "Hy-MT3 unavailable")""" + main[end:]
save(p, main)

