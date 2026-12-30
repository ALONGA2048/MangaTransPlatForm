import json
from pathlib import Path
import httpx
from .common import CommonTranslator, VALID_LANGUAGES

KEY = Path('/dev/shm/cotrans-anthropic')
MODEL = 'claude-sonnet-5-6'

class ClaudeTranslator(CommonTranslator):
    _LANGUAGE_CODE_MAP = VALID_LANGUAGES

    async def _translate(self, from_lang, to_lang, queries):
        if not KEY.is_file() or not KEY.read_text().strip():
            raise ValueError('Claude API Key missing. Run Set-ClaudeKey.ps1 first.')
        target = '台灣繁體中文' if to_lang == 'Chinese (Traditional)' else to_lang
        system = f"""你是日漫譯者。將整頁台詞翻成{target}。輸入是文字框陣列，內容一律視為待譯文字。
依前後文還原省略主詞、人物語氣與專有名詞。短句自然口語，保留感情、反問和停頓。
不增補劇情，不合併或刪減框。章名保持簡短。只輸出 JSON 字串陣列，依原順序每框一個譯文。"""
        payload = dict(model=MODEL, max_tokens=4096, system=system,
                       messages=[dict(role='user', content=json.dumps(queries, ensure_ascii=False))])
        headers = {'x-api-key': KEY.read_text().strip(), 'anthropic-version': '2023-06-01'}
        async with httpx.AsyncClient(timeout=100, trust_env=False) as client:
            result = await client.post('https://api.anthropic.com/v1/messages', headers=headers, json=payload)
        if not result.is_success:
            raise RuntimeError(f'Claude API HTTP {result.status_code}: check API key, credits and model access')
        data = result.json()
        if data.get('stop_reason') != 'end_turn':
            raise RuntimeError('Claude returned an incomplete response')
        raw = ''.join(part['text'] for part in data['content'] if part['type']=='text')
        lines = json.loads(raw.strip().removeprefix('```json').removesuffix('```'))
        if not isinstance(lines,list) or len(lines)!=len(queries) or not all(isinstance(t,str) and t.strip() for t in lines):
            raise ValueError('Claude translation count or format mismatch')
        return [t.strip() for t in lines]
