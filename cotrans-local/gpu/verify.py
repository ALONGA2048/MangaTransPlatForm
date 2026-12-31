import io,json,time
from pathlib import Path
import httpx
from PIL import Image
report={}
c=httpx.Client(timeout=180)
report['health']=c.get('http://hymt:8080/health').json()
report['translations']=[]
for source in ['今日はいい天気ですね。','この本を私に貸してください。','私は彼に本を貸しました。']:
 t=time.perf_counter();r=c.post('http://hymt:8080/v1/chat/completions',json={'model':'hymt','messages':[{'role':'user','content':'將以下日文翻譯為台灣繁體中文，只輸出譯文：'+source}],'temperature':0,'max_tokens':150});r.raise_for_status();v=r.json();report['translations'].append({'source':source,'translation':v['choices'][0]['message']['content'],'seconds':round(time.perf_counter()-t,3),'timings':v.get('timings')})
n,p=Path('/app/library-data/initial-admin.txt').read_text().splitlines()
w=httpx.Client(base_url='http://127.0.0.1:8080',headers={'Host':'210.240.160.152:5003','Origin':'http://210.240.160.152:5003'},timeout=900)
r=w.post('/api/library/login',data={'name':n,'password':p});r.raise_for_status();report['login']=r.status_code
report['status']=w.get('/hymt/status').json()
r=w.post('/api/library/translate-title',data={'title':'明日の空','lang':'CHT','engine':'hymt'});r.raise_for_status();report['title']=r.json()
config={'detector':{'detector':'ctd'},'ocr':{'ocr':'mocr','use_mocr_merge':True},'translator':{'translator':'hymt','target_lang':'CHT','no_text_lang_skip':True,'enable_post_translation_check':False},'inpainter':{'inpainter':'lama_large'},'render':{'font_color':'000000:FFFFFF'}}
t=time.perf_counter();r=w.post('/translate/with-form/image/stream',files={'image':('test.png',Path('/tmp/gpu-input.png').read_bytes(),'image/png')},data={'config':json.dumps(config)});r.raise_for_status()
stream=io.BytesIO(r.content);events=[]
while header:=stream.read(5):
 payload=stream.read(int.from_bytes(header[1:],'big'))
 if header[0]==2:raise RuntimeError(payload.decode())
 if header[0]==0:
  im=Image.open(io.BytesIO(payload));im.verify();Path('/tmp/gpu-output.png').write_bytes(payload);report['image']={'seconds':round(time.perf_counter()-t,2),'bytes':len(payload),'size':im.size};break
 events.append([header[0],payload.decode(errors='replace')])
else:raise RuntimeError('No output PNG')
report['events']=events
Path('/tmp/gpu-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
