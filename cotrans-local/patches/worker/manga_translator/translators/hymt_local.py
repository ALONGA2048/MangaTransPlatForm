"""Hy-MT3 via the private Compose llama.cpp service. No external fallback."""
import json
import re

import httpx

from .common import CommonTranslator, VALID_LANGUAGES


class HyMTTranslator(CommonTranslator):
    _LANGUAGE_CODE_MAP = VALID_LANGUAGES

    model = "hymt18"
    context = ""
    uncertain = frozenset()

    @classmethod
    def for_page(cls, config, page):
        # Never store page data in the process-wide translator cache.
        instance = cls()
        instance.model = "hymt7" if getattr(config, "hymt_model", "1.8b") == "7b" else "hymt18"
        instance.context = getattr(config, "hymt_context", "").strip()
        regions = getattr(page, "text_regions", None) or []
        instance.uncertain = {r.text.strip() for r in regions
                              if 0 < (getattr(r, "prob", None) or 1) < 0.55
                              and len(r.text.strip()) <= 10}
        return instance

    async def translate_title(self, lang, title):
        return (await self._translate('auto', self._LANGUAGE_CODE_MAP[lang], [title]))[0]

    async def _translate(self, from_lang, to_lang, queries):
        target = '台灣繁體中文' if to_lang == 'Chinese (Traditional)' else to_lang
        output = list(queries)
        items = [(i, text) for i, text in enumerate(queries) if text.strip()
                 and text.strip() not in self.uncertain and not re.search(r'[�□]', text)]
        if target == '台灣繁體中文':
            for i, source in items:
                if source.strip() in SOUNDS:
                    output[i] = SOUNDS[source.strip()]
            items = [(i, text) for i, text in items if text.strip() not in SOUNDS]
        async with httpx.AsyncClient(base_url='http://hymt:8080', timeout=300, trust_env=False) as client:
            await self._batch(client, target, items, output)
        return output

    async def _batch(self, client, target, items, output, *, plain=False):
        if not items:
            return
        # Keep the page together when possible. Split oversized or malformed batches.
        if sum(len(s) + 10 for _, s in items) <= 650:
            single = len(items) == 1
            source = items[0][1] if single else json.dumps(
                {str(i): s for i, s in items}, ensure_ascii=False)
            notes = self.context
            if target == '台灣繁體中文':
                terms = [f'{jp}＝{tw}' for jp, tw in TERMS.items()
                         if jp in source and jp not in notes]
                if terms:
                    notes += '\n指定譯名：' + '、'.join(terms)
            if items[0][0] and output[items[0][0]-1].strip() and not re.search('[�□ぁ-んァ-ヶ]', output[items[0][0]-1]):
                notes += '\n上句譯文：' + output[items[0][0]-1][:100]
            if target == '台灣繁體中文':
                if re.search('って[？?]|かよ|だろうか', source):
                    notes += ' 說話者反問或引用對方的話，別顛倒說話對象。'
                if re.search('いただ|いたします|ございます|お待ち', source):
                    notes += ' 這段對話語氣客氣，對長輩用「您」。'
            rule = '' if single else '保持 JSON 对象结构和所有数字键不变，逐框翻译值。'
            prompt = ((f'【背景和术语】{notes}\n' if notes else '')
                      + f'将以下文本翻译为{target}，注意只需要输出翻译后的结果，不要额外解释。'
                      '使用自然简短的漫画对白。联系上下句理解指代，省略不确定的主语，'
                      '人名译法一致，保留反问、敬语、请求语气和拟声词。'
                      f'不猜测残缺文字，不添加剧情。{rule}\n{source}')
            if plain:
                prompt += '\n只输出这一个气泡的译文。不要输出 JSON、键名、代码块或结构符号。'
            body = dict(model=self.model, messages=[dict(role='user', content=prompt)],
                        temperature=0, max_tokens=min(1024, 128 + len(source)*3))
            if not single:
                fields = {str(i): {'type': 'string'} for i, _ in items}
                body['response_format'] = {'type': 'json_schema', 'json_schema': {
                    'name': 'page', 'schema': {'type': 'object', 'properties': fields,
                    'required': list(fields), 'additionalProperties': False}}}
            response = await client.post('/v1/chat/completions', json=body)
            response.raise_for_status()
            choice = response.json()['choices'][0]
            raw = choice['message']['content'].strip()
            if raw and choice['finish_reason'] == 'stop':
                if single:
                    if _has_artifacts(items[0][1], raw):
                        if plain:
                            raise ValueError('Hy-MT3 returned structural artifacts after retry')
                        await self._batch(client, target, items, output, plain=True)
                        return
                    output[items[0][0]] = _checked(items[0][1], raw, target)
                    return
                try:
                    values = json.loads(raw, object_pairs_hook=_unique)
                except ValueError:
                    values = None
                if (isinstance(values, dict) and values.keys() == {str(i) for i, _ in items}
                        and all(isinstance(s, str) and s.strip() for s in values.values())):
                    for i, original in items:
                        candidate = values[str(i)].strip()
                        if _has_artifacts(original, candidate):
                            await self._batch(client, target, [(i, original)], output, plain=True)
                            continue
                        output[i] = _checked(original, candidate, target)
                        # One plain translation for mixed Japanese leaking through JSON.
                        # Do not retry intentionally preserved OCR fragments or sound effects.
                        if (target == '台灣繁體中文' and re.search('[ぁ-ん]', output[i])
                                and re.search('[一-龥]', output[i])):
                            await self._batch(client, target, [(i, original)], output, plain=True)
                    return
        if len(items) == 1:
            raise ValueError('Hy-MT3 input too long or incomplete output')
        mid = len(items) // 2
        await self._batch(client, target, items[:mid], output)
        await self._batch(client, target, items[mid:], output)


# Development glossary, applied only when a source term occurs. User notes take precedence.
TERMS = {'鶏':'雞', '鍵':'鑰匙', 'かっくらって':'大口喝',
         '仲間':'同伴', '携帯電話':'手機',
         '自転車':'腳踏車', 'コンビニ':'便利商店', '弁当':'便當'}


# Only exact standalone sound effects, never replace inside dialogue.
SOUNDS = {'ドキドキ':'怦怦', 'ガチャッ':'喀嚓', 'ガタン':'喀噹', 'コンコン':'叩叩',
          'ザーザー':'嘩啦嘩啦', 'ゴロゴロ':'轟隆隆', 'ドン':'砰', 'ダダダ':'噠噠噠'}


def _checked(source, result, target):
    # A pure kana fragment is insufficient evidence for a newly invented number.
    if re.fullmatch(r'[ぁ-ん]{3,8}ー', source) and re.search(r'[十百千萬一二三四五六七八九０-９0-9]', result):
        return source
    if re.fullmatch(r'[ぁ-んァ-ヶー…・．]{2,12}', source) and re.search(
            r'\d|[一二三四五六七八九十百]{2,}|[一二三四五六七八九十百][日月年話章時]', result):
        return source
    if target == '台灣繁體中文':
        result = re.sub(r'請(稍等(?:一下|片刻)?)嗎([?？])', r'可以請您\1嗎\2', result)
        result = result.replace('鶏', '雞').replace('．．．', '……').replace('...', '……')
    return result


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Duplicate translation ID')
    return obj


def _has_artifacts(source, result):
    # Retry generation rather than deleting punctuation that may belong to dialogue.
    if '```' in result and '```' not in source:
        return True
    if any(c in result and c not in source for c in '{}[]'):
        return True
    for left, right in [('「', '」'), ('『', '』')]:
        if result.count(right) > result.count(left) and source.count(right) <= source.count(left):
            return True
    return False
