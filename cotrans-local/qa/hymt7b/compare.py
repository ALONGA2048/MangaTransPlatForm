import asyncio,json,time,types,statistics,hashlib,sys
from pathlib import Path
import httpx
mod=types.ModuleType('review')
code=Path('/app/manga_translator/translators/hymt_local.py').read_text()
exec(code.replace('from .common import CommonTranslator, VALID_LANGUAGES','CommonTranslator=object; VALID_LANGUAGES={}'),mod.__dict__)
cases={'食物口語':['もう食べた？','ううん、まだ。','じゃ、半分こしよう。'],'反問與省略':['今さら逃げろって？','仲間を置いて行けるかよ！'],'授受方向':['ナツに借りた本、返した？','あれなら昨日ナツに返したよ。'],'新短句':['マジで？それはさすがに無理だって。','別に怒ってないけど。','ちょっと待って、話が違うじゃん。']}
calls=[]
original_post=httpx.AsyncClient.post
async def post(self,*args,**kwargs):
 response=await original_post(self,*args,**kwargs)
 if response.is_success:
  data=response.json();calls.append({'timings':data.get('timings'),'usage':data.get('usage'),'finish_reason':data['choices'][0]['finish_reason'],'prompt_sha256':hashlib.sha256(json.dumps(kwargs.get('json'),ensure_ascii=False,sort_keys=True).encode()).hexdigest()})
 return response
httpx.AsyncClient.post=post
async def main():
 async with httpx.AsyncClient(timeout=10) as c:
  for _ in range(120):
   try:
    if (await c.get('http://hymt:8080/health')).is_success:break
   except httpx.HTTPError:pass
   await asyncio.sleep(1)
  else:raise RuntimeError('model not ready')
 await mod.HyMTTranslator()._translate('auto','Chinese (Traditional)',['ありがとうございます。'])
 results=[]
 for name,source in cases.items():
  runs=[]
  for i in range(3):
   calls.clear();t=time.perf_counter();out=await mod.HyMTTranslator()._translate('auto','Chinese (Traditional)',source)
   runs.append({'translation':out,'seconds':round(time.perf_counter()-t,4),'requests':list(calls)})
  results.append({'case':name,'source':source,'median_seconds':statistics.median(x['seconds'] for x in runs),'runs':runs})
 result={'model':sys.argv[1],'context':2048,'translator_sha256':hashlib.sha256(code.encode()).hexdigest(),'cases':results}
 print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
asyncio.run(main())
