import httpx,io,json,time
from pathlib import Path
from PIL import Image
n,p=Path('/app/library-data/initial-admin.txt').read_text().splitlines()
c=httpx.Client(base_url='http://127.0.0.1:8080',headers={'Host':'210.240.160.152:5003','Origin':'http://210.240.160.152:5003'},timeout=900)
assert c.get('/hymt/status').status_code==401
c.post('/api/library/login',data={'name':n,'password':p}).raise_for_status()
assert c.get('/hymt/status').json()['ready']
html=c.get('/').text;assert html.count('value="hymt7b"')==2
image=Path('/tmp/gpu-input.png').read_bytes();results=[]
for key,engine,alias in [('1.8b','hymt','hymt18'),('7b','hymt7b','hymt7')]:
 config={'detector':{'detector':'ctd'},'ocr':{'ocr':'mocr','use_mocr_merge':True},'translator':{'translator':'hymt','hymt_model':key,'target_lang':'CHT','no_text_lang_skip':True,'enable_post_translation_check':False},'inpainter':{'inpainter':'lama_large'},'render':{'font_color':'000000:FFFFFF'}}
 t=time.perf_counter();r=c.post('/translate/with-form/image/stream',files={'image':('comparison.png',image,'image/png')},data={'config':json.dumps(config)});r.raise_for_status()
 stream=io.BytesIO(r.content);events=[]
 while header:=stream.read(5):
  payload=stream.read(int.from_bytes(header[1:],'big'))
  if header[0]==2:raise RuntimeError(payload.decode())
  if header[0]==0:
   im=Image.open(io.BytesIO(payload));im.verify();Path('/tmp/output-'+key+'.png').write_bytes(payload);break
  events.append(payload.decode(errors='replace'))
 else:raise RuntimeError('no PNG')
 seconds=round(time.perf_counter()-t,2)
 models=httpx.get('http://hymt:8080/models').json()['data'];loaded=[m['id'] for m in models if m['status']['value']=='loaded'];assert loaded==[alias],models
 title=c.post('/api/library/translate-title',data={'title':'明日の空','lang':'CHT','engine':engine});title.raise_for_status()
 results.append({'model':key,'seconds_including_load':seconds,'bytes':len(payload),'loaded':loaded,'title':title.json(),'events':events});print(json.dumps(results[-1],ensure_ascii=False),flush=True)
# A completed stream released the scheduling lock and status remains available.
assert c.get('/hymt/status').json()['ready']
Path('/tmp/model-switch-e2e.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
print('PASS authenticated model selection, both PNGs, one loaded model and both title engines',flush=True)
