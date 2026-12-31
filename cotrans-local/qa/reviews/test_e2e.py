import httpx,json,io,secrets,time,sys
from pathlib import Path
from PIL import Image
sys.path.insert(0,'/app/server')
import library,reviews
origin='http://210.240.160.152:5003'
users=['qa'+secrets.token_hex(6),'qa'+secrets.token_hex(6)];password=secrets.token_urlsafe(18)
with library.database() as db:
 for name in users:library.add_account(db,name,password,'member')
clients=[httpx.Client(base_url='http://127.0.0.1:8080',headers={'Host':'210.240.160.152:5003','Origin':origin},timeout=900) for _ in users]
try:
 assert clients[0].get('/api/reviews').status_code==401
 for c,name in zip(clients,users):c.post('/api/library/login',data={'name':name,'password':password}).raise_for_status()
 c=clients[0]
 for _ in range(90):
  if c.get('/hymt/status').json()['ready']:break
  time.sleep(1)
 config={'detector':{'detector':'ctd'},'ocr':{'ocr':'mocr','use_mocr_merge':True},'translator':{'translator':'hymt','hymt_model':'7b','hymt_context':'小夏是同學','target_lang':'CHT','no_text_lang_skip':True,'enable_post_translation_check':False},'inpainter':{'inpainter':'lama_large'},'render':{'font_color':'000000:FFFFFF'}}
 r=c.post('/translate/with-form/image/stream',files={'image':('review-test.png',Path('/tmp/gpu-input.png').read_bytes(),'image/png')},data={'config':json.dumps(config)});r.raise_for_status()
 stream=io.BytesIO(r.content);record=None
 while h:=stream.read(5):
  data=stream.read(int.from_bytes(h[1:],'big'))
  if h[0]==2:raise RuntimeError(data.decode())
  if h[0]==5:record=json.loads(data)
  if h[0]==0:
   with Image.open(io.BytesIO(data)) as im:assert 'cotrans_review' not in im.info
 assert record and record.get('id'),record
 pid=record['id'];d=c.get('/api/reviews/'+pid).json();assert d['model']=='hymt7b' and d['notes']=='小夏是同學' and len(d['frames'])>=2,d
 assert all(f['source'] and f['original'] for f in d['frames'])
 assert clients[1].get('/api/reviews/'+pid).status_code==404
 assert clients[1].put('/api/reviews/'+pid,json={'revision':0,'edits':[]}).status_code==404
 assert clients[1].get('/api/reviews/export.jsonl').text==''
 assert c.get('/api/reviews/export.jsonl').text==''
 original=d['frames'][0].copy()
 edits=[{'frame':0,'source':'今日は「いい天気」ですね。','corrected':'今天「天氣」真好。\n一起出去吧。','approved':True},
        {'frame':1,'source':d['frames'][1]['source'],'corrected':'未核對的草稿','approved':False}]
 r=c.put('/api/reviews/'+pid,json={'revision':0,'edits':edits});r.raise_for_status()
 assert c.put('/api/reviews/'+pid,json={'revision':0,'edits':edits}).status_code==409
 fresh=c.get('/api/reviews/'+pid).json();assert fresh['frames'][0]==original and fresh['edits']['0']['corrected']==edits[0]['corrected']
 lines=c.get('/api/reviews/export.jsonl?model=hymt7b').text.splitlines();assert len(lines)==1
 sample=json.loads(lines[0]);assert sample['messages'][1]['content']==edits[0]['corrected']
 assert sample['metadata']['ocr_original']==original['source'] and sample['metadata']['translation_original']==original['original']
 assert sample['metadata']['context']['next_dialogue'] and sample['metadata']['model']=='hymt7b'
 assert edits[0]['corrected'] not in sample['messages'][0]['content']
 assert c.get('/api/reviews/export.jsonl?model=hymt').text==''
 Path('/tmp/review-test-export.jsonl').write_text(lines[0]+'\n',encoding='utf8')
 print('PASS real OCR/translation snapshot, clean PNG, owner isolation, draft exclusion, immutable originals, stale-write conflict and UTF-8 JSONL export',flush=True)
 print(json.dumps({'frames':d['frames'],'export':sample},ensure_ascii=False),flush=True)
finally:
 for c in clients:c.close()
 with reviews.database() as db:
  for name in users:
   db.execute('DELETE FROM review_edits WHERE page_id IN (SELECT id FROM review_pages WHERE owner=?)',(name,))
   db.execute('DELETE FROM review_pages WHERE owner=?',(name,));db.execute('DELETE FROM sessions WHERE name=?',(name,));db.execute('DELETE FROM accounts WHERE name=?',(name,))
