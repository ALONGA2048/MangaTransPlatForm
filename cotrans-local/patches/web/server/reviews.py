from contextlib import contextmanager
from datetime import datetime, timezone
import io, json, secrets, struct, re, shutil
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel, Field
from PIL import Image
import library

router = APIRouter(prefix='/api/reviews')
IMAGES = library.LIBRARY_DATA / 'review-images'
MODELS = {'hymt': 'Hy-MT3-1.8B-Q8_0.gguf', 'hymt7b': 'Hy-MT3-7B-Q4_K_M.gguf', 'claude': 'claude'}

def now():
    return datetime.now(timezone.utc).isoformat()

@contextmanager
def database():
    with library.database() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS review_pages (
          id TEXT PRIMARY KEY, owner TEXT NOT NULL, created TEXT NOT NULL,
          revision INTEGER NOT NULL DEFAULT 0, snapshot TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS review_owner ON review_pages(owner,created);
        CREATE TABLE IF NOT EXISTS review_renders (id TEXT PRIMARY KEY,page_id TEXT NOT NULL,revision INTEGER NOT NULL,created TEXT NOT NULL,texts TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS review_render_page ON review_renders(page_id,created);
        CREATE TABLE IF NOT EXISTS review_edits (
          page_id TEXT NOT NULL, frame INTEGER NOT NULL, source TEXT NOT NULL,
          corrected TEXT NOT NULL, approved INTEGER NOT NULL, updated TEXT NOT NULL,
          PRIMARY KEY(page_id,frame));
        ''')
        yield db

def extract(png):
    with Image.open(io.BytesIO(png)) as image:
        raw = image.info.get('cotrans_review')
        if not raw:
            raise ValueError('Translation response did not include OCR review data')
        meta = json.loads(raw)
    if not isinstance(meta.get('frames'), list) or len(meta['frames']) > 500:
        raise ValueError('Invalid OCR review data')
    # Remove only the internal metadata chunk; preserve image pixels and other chunks.
    clean = bytearray(png[:8]); offset = 8
    while offset + 12 <= len(png):
        size = int.from_bytes(png[offset:offset+4], 'big'); end = offset + size + 12
        if end > len(png): raise ValueError('Incomplete PNG')
        kind = png[offset+4:offset+8]; data = png[offset+8:offset+8+size]
        if not (kind == b'iTXt' and data.startswith(b'cotrans_review\0')):
            clean.extend(png[offset:end])
        offset = end
    return meta, bytes(clean)

def create_page(owner, png, config, image_hash, filename, elapsed):
    meta, clean = extract(png)
    settings = config.get('translator', {})
    engine = settings.get('translator')
    model = 'hymt7b' if engine == 'hymt' and settings.get('hymt_model') == '7b' else engine
    if model not in MODELS: raise ValueError('Unknown review model')
    page = {'schema_version': 1, 'filename': filename[:240], 'image_sha256': image_hash,
            'model': model, 'model_file': MODELS[model], 'target_language': settings.get('target_lang'),
            'notes': str(settings.get('hymt_context', ''))[:360], 'elapsed_seconds': round(elapsed, 3),
            'width': meta['width'], 'height': meta['height'], 'frames': meta['frames']}
    page_id = secrets.token_hex(16)
    folder = IMAGES/page_id
    folder.mkdir(parents=True,exist_ok=False)
    (folder/'original.png').write_bytes(clean)
    key = meta.get('render_key')
    if isinstance(key,str) and re.fullmatch('[0-9a-f]{32}',key):
        bundle=Path('/app/worker-results/review-render')/key
        for name in ('base.png','state.json','alpha.png'):
            if (bundle/name).is_file():shutil.copyfile(bundle/name,folder/name)
    with database() as db:
        db.execute('INSERT INTO review_pages(id,owner,created,snapshot) VALUES(?,?,?,?)',
                   (page_id, owner, now(), json.dumps(page, ensure_ascii=False)))
    return {'id': page_id, 'frames': len(page['frames'])}, clean

def owned(db, request, page_id):
    user = library.require_account(db, request)
    row = db.execute('SELECT * FROM review_pages WHERE id=? AND owner=?', (page_id,user['name'])).fetchone()
    if row is None: raise HTTPException(404, '找不到此訂正紀錄。')
    return row

@router.get('')
def pages(request: Request):
    with database() as db:
        user = library.require_account(db, request)
        rows = db.execute('SELECT * FROM review_pages WHERE owner=? ORDER BY created DESC LIMIT 500', (user['name'],)).fetchall()
        result = []
        for row in rows:
            snap = json.loads(row['snapshot'])
            count = db.execute('SELECT COUNT(*) FROM review_edits WHERE page_id=? AND approved=1', (row['id'],)).fetchone()[0]
            result.append({'id':row['id'], 'created':row['created'], 'filename':snap['filename'],
                           'model':snap['model'], 'frames':len(snap['frames']), 'approved':count})
        return result

@router.get('/export.jsonl')
def export(request: Request, model: str = 'all'):
    if model != 'all' and model not in MODELS: raise HTTPException(422, '不支援的模型。')
    with database() as db:
        owner = library.require_account(db, request)['name']
    def lines():
        with database() as db:
            rows = db.execute('''SELECT p.*,e.frame,e.source,e.corrected,e.updated FROM review_pages p
                JOIN review_edits e ON e.page_id=p.id WHERE p.owner=? AND e.approved=1
                ORDER BY p.created,p.id,e.frame''', (owner,))
            for row in rows:
                snap = json.loads(row['snapshot']); i = row['frame']; frames = snap['frames']; frame = frames[i]
                if model != 'all' and snap['model'] != model: continue
                if snap['target_language'] != 'CHT' or frame.get('source_language') not in ('ja','JPN','Japanese'): continue
                before = [{'frame':j+1,'source':frames[j]['source']} for j in range(max(0,i-2),i)]
                after = [{'frame':j+1,'source':frames[j]['source']} for j in range(i+1,min(len(frames),i+3))]
                context = {'background':snap['notes'],'previous_dialogue':before,'next_dialogue':after}
                prompt = '將日文翻成自然、忠實的台灣繁體中文漫畫對白。只輸出本框譯文，不添加劇情。\n'
                prompt += '參考情境：'+json.dumps(context,ensure_ascii=False)+'\n本框日文：'+row['source']
                item = {'schema_version':1,'sample_id':row['id']+':'+str(i+1),
                    'messages':[{'role':'user','content':prompt},{'role':'assistant','content':row['corrected']}],
                    'metadata':{'page_id':row['id'],'frame':i+1,'filename':snap['filename'],
                        'image_sha256':snap['image_sha256'],'model':snap['model'],'model_file':snap['model_file'],
                        'source_language':'ja','target_language':'zh-TW','ocr_original':frame['source'],
                        'source_corrected':row['source'],'translation_original':frame['original'],
                        'translation_corrected':row['corrected'],'context':context,'updated':row['updated']}}
                yield (json.dumps(item,ensure_ascii=False)+'\n').encode('utf8')
    return StreamingResponse(lines(),media_type='application/x-ndjson',headers={
        'Content-Disposition':'attachment; filename="cotrans-lora.jsonl"','Cache-Control':'private, no-store'})

@router.get('/{page_id}')
def detail(request: Request, page_id: str):
    with database() as db:
        row = owned(db,request,page_id); snap = json.loads(row['snapshot'])
        edits = {e['frame']:dict(e) for e in db.execute('SELECT * FROM review_edits WHERE page_id=?',(page_id,))}
        return {**snap,'id':page_id,'revision':row['revision'],'created':row['created'],
                'edits':edits, 'render_available':(IMAGES/page_id/'base.png').is_file(),
                'original_available':(IMAGES/page_id/'original.png').is_file(),
                'renders':[dict(v) for v in db.execute('SELECT id,revision,created FROM review_renders WHERE page_id=? ORDER BY created DESC',(page_id,))]}

class Edit(BaseModel):
    frame: int = Field(ge=0,le=499)
    source: str = Field(max_length=4000)
    corrected: str = Field(max_length=4000)
    approved: bool = False
class Save(BaseModel):
    revision: int = Field(ge=0)
    edits: list[Edit] = Field(max_length=500)

@router.put('/{page_id}')
def save(request: Request,page_id: str,data: Save):
    with database() as db:
        row = owned(db,request,page_id); snap=json.loads(row['snapshot'])
        seen=set()
        for e in data.edits:
            if e.frame in seen or e.frame >= len(snap['frames']): raise HTTPException(422,'無效或重複的框編號。')
            seen.add(e.frame)
            if e.approved and (not e.source.strip() or not e.corrected.strip()): raise HTTPException(422,'納入訓練前請填寫日文與修正版。')
            if e.approved and (snap['target_language'] != 'CHT' or snap['frames'][e.frame].get('source_language') not in ('ja','JPN','Japanese')):
                raise HTTPException(422,'目前訓練匯出僅支援日文→繁體中文。')
        changed=db.execute('UPDATE review_pages SET revision=revision+1 WHERE id=? AND revision=?',(page_id,data.revision)).rowcount
        if not changed: raise HTTPException(409,'訂正已在另一個分頁更新，請重新開啟後再編輯。')
        for e in data.edits:
            db.execute('INSERT OR REPLACE INTO review_edits VALUES(?,?,?,?,?,?)',
                       (page_id,e.frame,e.source,e.corrected,int(e.approved),now()))
        return {'revision':data.revision+1,'saved':len(data.edits)}


class RenderVersion(BaseModel):
    revision: int = Field(ge=0)

@router.post('/{page_id}/render')
async def render_page(request: Request,page_id: str,data: RenderVersion):
    with database() as db:
        row=owned(db,request,page_id)
        if row['revision']!=data.revision:raise HTTPException(409,'訂正已更新，請重新開啟後再產生譯圖。')
        if not (IMAGES/page_id/'base.png').is_file():
            raise HTTPException(409,'這筆舊紀錄沒有排版背景，請重新翻譯此頁一次。')
        edits=[{'frame':e['frame'],'text':e['corrected']} for e in db.execute('SELECT * FROM review_edits WHERE page_id=? ORDER BY frame',(page_id,))]
    png=await request.app.state.render_review(page_id,edits)
    with Image.open(io.BytesIO(png)) as image:image.verify()
    version=secrets.token_hex(16)
    (IMAGES/page_id/(version+'.png')).write_bytes(png)
    with database() as db:
        db.execute('INSERT INTO review_renders VALUES(?,?,?,?,?)',(version,page_id,data.revision,now(),json.dumps(edits,ensure_ascii=False)))
    return {'id':version,'revision':data.revision}

@router.get('/{page_id}/images/{version}')
def image_version(request: Request,page_id: str,version: str,download: bool=False):
    with database() as db:
        owned(db,request,page_id)
        if version=='original':
            name='original.png';label='original.png'
        else:
            row=db.execute('SELECT revision FROM review_renders WHERE id=? AND page_id=?',(version,page_id)).fetchone()
            if row is None:raise HTTPException(404,'找不到此版本。')
            name=version+'.png';label='corrected-r'+str(row['revision'])+'.png'
    path=IMAGES/page_id/name
    if not path.is_file():raise HTTPException(404,'這筆紀錄沒有保存譯圖，請重新翻譯此頁。')
    return FileResponse(path,media_type='image/png',filename=label,content_disposition_type='attachment' if download else 'inline',
                        headers={'Cache-Control':'private, no-store'})
