"""Hy-MT3 via the private Compose llama.cpp service. No external fallback."""
import json

import httpx

from .common import CommonTranslator, VALID_LANGUAGES


class HyMTTranslator(CommonTranslator):
    _LANGUAGE_CODE_MAP = VALID_LANGUAGES

    async def translate_title(self, lang, title):
        return (await self._translate('auto', self._LANGUAGE_CODE_MAP[lang], [title]))[0]

    async def _translate(self, from_lang, to_lang, queries):
        target = '台灣繁體中文' if to_lang == 'Chinese (Traditional)' else to_lang
        output = list(queries)
        items = [(i, text) for i, text in enumerate(queries) if text.strip()]
        async with httpx.AsyncClient(base_url='http://hymt:8080', timeout=300, trust_env=False) as client:
            await self._batch(client, target, items, output)
        return output

    async def _batch(self, client, target, items, output):
        if not items:
            return
        # Keep the page together when possible. Split oversized or malformed batches.
        if sum(len(s) + 10 for _, s in items) <= 1800:
            single = len(items) == 1
            source = items[0][1] if single else json.dumps(
                {str(i): s for i, s in items}, ensure_ascii=False)
            rule = '' if single else '保持 JSON 对象结构和所有数字键不变，只翻译字符串值，不合并或遗漏。'
            prompt = (f'将以下文本翻译为{target}，注意只需要输出翻译后的结果，不要额外解释。'
                      f'使用自然简短的漫画口语，保留语气和停顿。{rule}\n{source}')
            body = dict(model='hymt', messages=[dict(role='user', content=prompt)],
                        temperature=0, max_tokens=min(3072, 128 + len(source)*3))
            if not single:
                body['response_format'] = {'type': 'json_object'}
            response = await client.post('/v1/chat/completions', json=body)
            response.raise_for_status()
            choice = response.json()['choices'][0]
            raw = choice['message']['content'].strip()
            if raw and choice['finish_reason'] == 'stop':
                if single:
                    output[items[0][0]] = raw
                    return
                try:
                    values = json.loads(raw, object_pairs_hook=_unique)
                except ValueError:
                    values = None
                if (isinstance(values, dict) and values.keys() == {str(i) for i, _ in items}
                        and all(isinstance(s, str) and s.strip() for s in values.values())):
                    for i, _ in items:
                        output[i] = values[str(i)].strip()
                    return
        if len(items) == 1:
            raise ValueError('Hy-MT3 input too long or incomplete output')
        mid = len(items) // 2
        await self._batch(client, target, items[:mid], output)
        await self._batch(client, target, items[mid:], output)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Duplicate translation ID')
    return obj
