"""Smoke test only on isolated Compose QA web with ephemeral credentials."""
import httpx, sys, os, secrets, time, json, io
from PIL import Image
sys.path.insert(0, '/app/server')
import library
assert os.environ['PUBLIC_ORIGIN']=='http://127.0.0.1:5081'
origin=os.environ['PUBLIC_ORIGIN']
password=secrets.token_urlsafe()
user='test'+secrets.token_hex(4)
with library.database() as db:
    library.add_account(db,user,password,'admin')
with httpx.Client(base_url='http://127.0.0.1:8080',headers={'Host':'127.0.0.1:5081','Origin':origin},timeout=700) as c:
    assert c.get('/').text.count('value="hymt"')==2
    assert c.get('/hymt/status').status_code==401
    assert c.post('/api/library/login',data=dict(name=user,password=password)).is_success
    print('PASS web login and selectors',flush=True)
    for i in range(150):
        try:
            if c.get('/hymt/status').json().get('ready'):break
        except httpx.HTTPError:pass
        time.sleep(3)
    else:raise RuntimeError('not ready')
    assert c.get('/claude/status').json()==dict(configured=False)
    assert httpx.get('http://worker:5003/hymt/status').status_code==401
    assert c.post('/api/library/translate-title',data=dict(title='空',lang='CHT',engine='unknown')).status_code==400
    r=c.post('/api/library/translate-title',data=dict(title='明日の空',lang='CHT',engine='hymt'))
    print('Title',r.status_code,r.text[:80],flush=True)
    assert r.json()['title']
    api='/translate/with-form/image/stream'
    assert c.post(api,files={'image':('bad.png',b'X')},data={'config':'{}'}).status_code==422
    config=dict(detector=dict(detector='ctd',detection_size=1536),force_simple_sort=True,
        ocr=dict(ocr='mocr',use_mocr_merge=True),render=dict(font_color='000000:FFFFFF'),
        mask_dilation_offset=30,inpainter=dict(inpainter='lama_large',inpainting_size=1024),
        translator=dict(translator='hymt',target_lang='CHT',enable_post_translation_check=False,no_text_lang_skip=True,hymt_context='戰後眾人討論自己的未來。'))
    start=time.perf_counter()
    r=c.post(api,files={'image':('test.jpg',open('/tmp/page.jpg','rb'),'image/jpeg')},data={'config':json.dumps(config)})
    print('stream',r.status_code,flush=True)
    r.raise_for_status()
    stream=io.BytesIO(r.content)
    while header:=stream.read(5):
        payload=stream.read(int.from_bytes(header[1:],'big'))
        if header[0]==0:
            img=Image.open(io.BytesIO(payload))
            assert img.format=='PNG' and img.size==(1070,1600)
            img.verify()
            open('/tmp/cloud.png','wb').write(payload)
            print('PASS cloud PNG',len(payload),round(time.perf_counter()-start,2))
            break
        if header[0]==2:raise RuntimeError('translation failed')
    else:raise RuntimeError('no PNG')
