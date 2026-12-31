import httpx,io,json,secrets,time,sys,hashlib,shutil
from pathlib import Path
from PIL import ImageChops
from PIL import Image
sys.path.insert(0,'/app/server');import library,reviews
users=['qa'+secrets.token_hex(6),'qa'+secrets.token_hex(6)];pw=secrets.token_urlsafe(20);pid=None
with library.database() as db:
 for u in users:library.add_account(db,u,pw,'member')
cs=[httpx.Client(base_url='http://127.0.0.1:8080',headers={'Host':'210.240.160.152:5003','Origin':'http://210.240.160.152:5003'},timeout=900) for _ in users]
try:
 for c,u in zip(cs,users):c.post('/api/library/login',data={'name':u,'password':pw}).raise_for_status()
 c=cs[0]
 for _ in range(90):
  if c.get('/hymt/status').json()['ready']:break
  time.sleep(1)
 conf={'detector':{'detector':'ctd'},'ocr':{'ocr':'mocr','use_mocr_merge':True},'translator':{'translator':'hymt','hymt_model':'1.8b','target_lang':'CHT','no_text_lang_skip':True,'enable_post_translation_check':False},'inpainter':{'inpainter':'lama_large'},'render':{'font_color':'000000:FFFFFF'}}
 r=c.post('/translate/with-form/image/stream',files={'image':('render-test.png',Path('/tmp/gpu-input.png').read_bytes(),'image/png')},data={'config':json.dumps(conf)});r.raise_for_status();stream=io.BytesIO(r.content)
 while h:=stream.read(5):
  payload=stream.read(int.from_bytes(h[1:],'big'))
  if h[0]==2:raise RuntimeError(payload.decode())
  if h[0]==5:pid=json.loads(payload).get('id')
 assert pid
 page=c.get('/api/reviews/'+pid).json();assert page['render_available'],page
 original=c.get('/api/reviews/'+pid+'/images/original');original.raise_for_status();digest=hashlib.sha256(original.content).hexdigest();orig=Image.open(io.BytesIO(original.content)).convert("RGB")
 # No edits must faithfully reproduce the original model rendering.
 t=time.monotonic();r=c.post('/api/reviews/'+pid+'/render',json={'revision':0});r.raise_for_status();v0=r.json();baseurl='/api/reviews/'+pid+'/images/'
 raw=c.get(baseurl+v0['id']).content;assert Image.open(io.BytesIO(raw)).convert("RGB").tobytes()==orig.tobytes(),'No-edit round trip changed pixels'
 edit={'frame':0,'source':page['frames'][0]['source'],'corrected':'這是重新排版後的修正版台詞，比原本長一些。','approved':False}
 c.put('/api/reviews/'+pid,json={'revision':0,'edits':[edit]}).raise_for_status()
 assert c.post('/api/reviews/'+pid+'/render',json={'revision':0}).status_code==409
 r=c.post('/api/reviews/'+pid+'/render',json={'revision':1});r.raise_for_status();v1=r.json();corrected=c.get(baseurl+v1['id']);corrected.raise_for_status();arr=Image.open(io.BytesIO(corrected.content)).convert("RGB");assert arr.size==orig.size and arr.tobytes()!=orig.tobytes()
 diff=ImageChops.difference(arr,orig);x,y,r,b=page['frames'][0]['bounds'];diff.paste((0,0,0),(max(0,x-4),max(0,y-4),min(orig.width,r+4),min(orig.height,b+4)));assert diff.getbbox() is None,'Unexpected image changes outside the edited frame' 
 assert hashlib.sha256(c.get(baseurl+'original').content).hexdigest()==digest
 assert cs[1].get(baseurl+'original').status_code==404
 assert cs[1].get(baseurl+v1['id']).status_code==404
 assert cs[1].post('/api/reviews/'+pid+'/render',json={'revision':1}).status_code==404
 # Empty correction removes lettering, and prior generated versions remain immutable.
 edit['corrected']='';c.put('/api/reviews/'+pid,json={'revision':1,'edits':[edit]}).raise_for_status();r=c.post('/api/reviews/'+pid+'/render',json={'revision':2});r.raise_for_status()
 assert c.get(baseurl+v1['id']).content==corrected.content
 detail=c.get('/api/reviews/'+pid).json();assert len(detail['renders'])==3 and detail['frames']==page['frames']
 Path('/tmp/render-original.png').write_bytes(original.content);Path('/tmp/render-corrected.png').write_bytes(corrected.content)
 print('PASS clean-background capture, exact no-edit pixels, long correction, frame-local pixel changes, empty text, immutable originals/versions, revision conflicts and owner isolation',flush=True)
 print(json.dumps({'page_id':pid,'size':list(orig.size),'versions':detail['renders'],'render_test_seconds':round(time.monotonic()-t,2)},ensure_ascii=False),flush=True)
finally:
 for c in cs:c.close()
 with reviews.database() as db:
  for u in users:
   db.execute('DELETE FROM review_renders WHERE page_id IN (SELECT id FROM review_pages WHERE owner=?)',(u,));db.execute('DELETE FROM review_edits WHERE page_id IN (SELECT id FROM review_pages WHERE owner=?)',(u,));db.execute('DELETE FROM review_pages WHERE owner=?',(u,));db.execute('DELETE FROM sessions WHERE name=?',(u,));db.execute('DELETE FROM accounts WHERE name=?',(u,))
 if pid:
  folder=reviews.IMAGES/pid
  if folder.parent==reviews.IMAGES and folder.is_dir():shutil.rmtree(folder)
