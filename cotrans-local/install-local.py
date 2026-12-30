from pathlib import Path

def patch(filename, old, new):
    p=Path(filename)
    s=p.read_text()
    if new in s: return
    assert s.count(old)==1,old
    p.write_text(s.replace(old,new))

patch('manga_translator/config.py','    custom_openai = "custom_openai"','    claude = "claude"\n    custom_openai = "custom_openai"')
patch('manga_translator/translators/__init__.py','from .custom_openai import CustomOpenAiTranslator','from .claude_local import ClaudeTranslator\nfrom .custom_openai import CustomOpenAiTranslator')
patch('manga_translator/translators/__init__.py','GPT_TRANSLATORS = {','GPT_TRANSLATORS = {\n    Translator.claude: ClaudeTranslator,')
patch('server/index.html','          "nllb",','          "claude",\n          "nllb",')
patch('server/index.html','        getTranslatorName(key) {','''        getTranslatorName(key) {
          if (key === "claude") return "Claude Sonnet 5.6";
          if (key === "nllb") return "NLLB (離線)";''')
patch('server/index.html','          "force_simple_sort": true, "render": {"font_size": 19,','          "force_simple_sort": true, "render": {')
patch('server/index.html','          <!-- Target Language -->','''          <span v-if="translator === 'claude'">請在本機執行 Set-ClaudeKey.ps1 設定金鑰。辨識文字將傳送至 Anthropic。</span>
          <!-- Target Language -->''')
patch('server/main.py','app = FastAPI()', '''app = FastAPI()

@app.middleware("http")
async def local_only(request, call_next):
    origin = request.headers.get("origin")
    if request.headers.get("host") not in ("localhost:5003", "127.0.0.1:5003") or (origin and origin not in ("http://127.0.0.1:5003", "http://localhost:5003")):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail":"Local requests only"},status_code=403)
    return await call_next(request)
''')
patch('manga_translator/rendering/__init__.py','    text_render.set_font(font_path)\n    text_regions = list(filter(lambda region: region.translation, text_regions))','''    text_regions = [r for r in text_regions if r.translation]
    if text_regions and all(r.target_lang == 'CHT' for r in text_regions):
        from .comic_layout import draw_page
        return draw_page(img, text_regions)
    text_render.set_font(font_path)\n    text_regions = list(filter(lambda region: region.translation, text_regions))''')
patch('manga_translator/ocr/model_manga_ocr.py','            G.add_edge(u, v)','''            a,b = ubox.aabb,vbox.aabb
            if a.h>a.w and b.h>b.w:
                gap = max(a.x-b.x-b.w,b.x-a.x-a.w)
                if gap > 1.15 * max(a.w,b.w):
                    continue
            G.add_edge(u, v)''')

