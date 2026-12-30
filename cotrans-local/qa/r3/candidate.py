"""Hy-MT3 via the private Compose llama.cpp service. No external fallback."""
import json
import re

import httpx

from .common import CommonTranslator, VALID_LANGUAGES


class HyMTTranslator(CommonTranslator):
    _LANGUAGE_CODE_MAP = VALID_LANGUAGES

    context = ""
    uncertain = frozenset()

    @classmethod
    def for_page(cls, config, page):
        # Never store page data in the process-wide translator cache.
        instance = cls()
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
            page = '\n'.join(text for _, text in items)
            # Keep ordinary dialogue and recurring unmapped names together.
            recurring = re.findall(r'[ァ-ヶー]{2,}', page)
            unbound = any(recurring.count(k) > 1 and k not in self.context for k in recurring)
            if (target == '台灣繁體中文' and (not unbound or DIRECT.search(page)) and 1 < len(items) <= 12 and len(page) <= 720
                    and RISK.search(page)):
                # Translate each bubble once using the same page prefix for KV reuse.
                names = dict(re.findall(r'([ァ-ヶー]{2,16})[＝=]([一-龥]{1,10})', self.context))
                def named(text):
                    for jp in sorted(names, key=len, reverse=True):
                        text = text.replace(jp, names[jp])
                    # に marks the lender before 借りる, the recipient before 貸す.
                    return re.sub(r'に(?=借り)', 'から', text)
                guide = '漫画对白。人称不明确时省略代词。'
                if GIVE.search(page):
                    guide += '借りる是向对方借入，貸す是借出。もらう是收到，くれる是别人给我方。区分施受双方。'
                if NEG.search(page):
                    guide += '注意否定范围、双重否定和反问的真实语气。'
                context = f'【背景信息】\n{self.context}\n{guide}\n同页对白（仅供参考）：\n{named(page)}\n'
                for i, text in items:
                    prompt = context + '请结合背景信息将以下文本翻译为台灣繁體中文。\n【待翻译文本】\n' + named(text)
                    # A short, elliptical clause should work without guessing a pronoun.
                    # Keep explicit personal references and first-person benefactives.
                    constraints = {}
                    if (len(text) <= 36 and not PERSON.search(text)
                            and not re.search('もら|くれ|あげ|いただ|くださ|自分', text)):
                        constraints['grammar'] = r'root ::= [^我你您他她咱俺妳\r\n]+'
                    r = await client.post('/v1/chat/completions', json=dict(
                        model='hymt',messages=[dict(role='user', content=prompt)],
                        temperature=0,max_tokens=min(1024,64+3*len(text)),**constraints))
                    r.raise_for_status()
                    choice=r.json()['choices'][0]
                    raw=choice['message']['content'].strip()
                    if (choice['finish_reason']!='stop' or not raw or '\n' in raw
                            or len(raw)>max(12,2*len(text)) or '【' in raw
                            or re.search('[ぁ-んァ-ヶ]',raw)):
                        await self._batch(client,target,[(i,text)],output,plain=True)
                    else:
                        output[i]=_checked(text,raw,target)
            else:
                await self._batch(client, target, items, output)
        return output

    async def _batch(self, client, target, items, output, *, plain=False):
        if not items:
            return
        # Keep the page together when possible. Split oversized or malformed batches.
        if sum(len(s) + 10 for _, s in items) <= 1800:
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
                prompt = f'将以下文本翻译为{target}，注意只需要输出翻译后的结果，不要额外解释：\n{source}'
            body = dict(model='hymt', messages=[dict(role='user', content=prompt)],
                        temperature=0, max_tokens=min(3072, 128 + len(source)*3))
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
                    output[items[0][0]] = _checked(items[0][1], raw, target)
                    return
                try:
                    values = json.loads(raw, object_pairs_hook=_unique)
                except ValueError:
                    values = None
                if (isinstance(values, dict) and values.keys() == {str(i) for i, _ in items}
                        and all(isinstance(s, str) and s.strip() for s in values.values())):
                    for i, original in items:
                        output[i] = _checked(original, values[str(i)].strip(), target)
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


PERSON = re.compile('俺|わたし|ぼく|私|僕|お前|あなた|貴方|君|彼|あたし|あいつ|こちら|こっち|自分')
DIRECT = re.compile('借り|貸[すしさ]|受け取|渡し|もら|くれ|あげ')
GIVE = re.compile('借り|貸[すしさ]|渡し|返し|くれ|もら|あげ|くださ|いただ')
NEG = re.compile('ない|なかっ|じゃ|ません|ぬ[。？！]|わけ|かよ|もんか|って[？?]')
RISK = re.compile(GIVE.pattern+'|'+NEG.pattern+'|に行|に来|帰[るっ]|誰|だれ|しか|だけ|逆|まだ|こっち')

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
