"""Run with stdlib + httpx in the Cotrans container. No external traffic."""
import asyncio, pathlib, types, json
m=types.ModuleType('page')
exec(pathlib.Path('/app/manga_translator/translators/hymt_local.py').read_text().replace(
    'from .common import CommonTranslator, VALID_LANGUAGES','CommonTranslator=object; VALID_LANGUAGES={}'),m.__dict__)
n=types.SimpleNamespace
page=m.HyMTTranslator.for_page(n(hymt_context='ユイ＝小唯'),n(text_regions=[n(text='読めない',prob=.31)]))
assert not m.HyMTTranslator().context and page.uncertain=={'読めない'}
assert m._checked('ふめい','十二日','台灣繁體中文')=='ふめい'
class Mock:
    def __init__(self, replies):
        self.replies=iter(replies)
    async def post(self,path,json):
        assert path=='/v1/chat/completions'
        raw=next(self.replies)
        return n(raise_for_status=lambda:None,json=lambda:{'choices':[dict(message={'content':raw},finish_reason='stop')]})
async def test():
    assert await page._translate('auto','Chinese (Traditional)',['読めない','あ�','ドキドキ'])==['読めない','あ�','怦怦']
    for bad in ('{"0":"A","0":"B","1":"C"}','{"0":"A","3":"C"}','{"0":"A","1":""}','invalid'):
        target=['a','b']
        await page._batch(Mock([bad,'甲','乙']),'台灣繁體中文',list(enumerate(target)),target)
        assert target==['甲','乙']
    target=['a','b']
    await page._batch(Mock(['{"1":"乙","0":"甲"}']),'台灣繁體中文',list(enumerate(target)),target)
    assert target==['甲','乙']
    target=['空の色','b']
    await page._batch(Mock(['{"0":"空の色","1":"乙"}','天空的顏色']),'台灣繁體中文',list(enumerate(target)),target)
    assert target==['天空的顏色','乙']
    print('PASS: isolation, OCR, SFX, duplicate/unknown/empty/malformed, split, reordered IDs')
asyncio.run(test())
