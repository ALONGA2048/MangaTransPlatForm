import asyncio,json,types
from pathlib import Path
from types import SimpleNamespace
m=types.ModuleType('tested')
exec(Path('/app/manga_translator/translators/hymt_local.py').read_text().replace('from .common import CommonTranslator, VALID_LANGUAGES','CommonTranslator=object; VALID_LANGUAGES={}'),m.__dict__)
class Response:
 def __init__(self,value):self.value=value
 def raise_for_status(self):pass
 def json(self):return {'choices':[{'finish_reason':'stop','message':{'content':self.value}}]}
class Fake:
 def __init__(self,values):self.values=iter(values);self.requests=[]
 async def post(self,url,json):self.requests.append(json);return Response(next(self.values))
async def main():
 for s in ['「別鬧了！」','這個公式是 {x}。','等一下！……']:
  assert not m._has_artifacts(s,s)
 assert m._has_artifacts('ちょっと待って','等一下。」}')
 t=m.HyMTTranslator();t.model='hymt7';t.context='角色小夏，台灣口語'
 f=Fake(['{"0":"等一下。」}"}','等一下，說好的不是這樣吧。']);out=['']
 await t._batch(f,'台灣繁體中文',[(0,'ちょっと待って')],out)
 assert out==['等一下，說好的不是這樣吧。'] and len(f.requests)==2
 assert all('角色小夏' in r['messages'][0]['content'] for r in f.requests)
 assert f.requests[-1]['model']=='hymt7' and 'response_format' not in f.requests[-1]
 f=Fake(['壞了。}','又壞了。}'])
 try:await t._batch(f,'台灣繁體中文',[(0,'待って')],[''])
 except ValueError:pass
 else:raise AssertionError('Persistent artifacts must fail')
 c=SimpleNamespace(hymt_model='7b',hymt_context='test');assert m.HyMTTranslator.for_page(c,SimpleNamespace(text_regions=[])).model=='hymt7'
 print('PASS artifact detection, punctuation preservation, context/model retention and bounded retry')
 source=['マジで？それはさすがに無理だって。','別に怒ってないけど。','ちょっと待って、話が違うじゃん。']
 for model in ['hymt18','hymt7']:
  t=m.HyMTTranslator();t.model=model
  for i in range(3):
   out=await t._translate('auto','Chinese (Traditional)',source)
   assert len(out)==3 and all(not m._has_artifacts(s,r) for s,r in zip(source,out))
   print(model,i,json.dumps(out,ensure_ascii=False),flush=True)
asyncio.run(main())
