"""Typed JSON and PNG render assets; no model invocation or pickle loading."""
import io,json,re,secrets
from pathlib import Path
from types import SimpleNamespace
from PIL import Image
import numpy as np

BUNDLES=Path('/app/result/review-render')

def capture(ctx):
    regions=getattr(ctx,'text_regions',None) or []
    base=next((getattr(r,'_review_base_png',None) for r in regions if getattr(r,'_review_base_png',None)),None)
    if base is None or not regions or any(r.target_lang not in ('CHT','ENG','KOR') for r in regions):return None
    with Image.open(io.BytesIO(base)) as image:
        if image.size!=ctx.result.size:return None
    key=secrets.token_hex(16);folder=BUNDLES/key;folder.mkdir(parents=True)
    (folder/'base.png').write_bytes(base)
    items=[]
    for i,r in enumerate(regions):
        items.append({'index':i,'bounds':[int(x) for x in r.xyxy], 'lines':np.asarray(r.lines).tolist(),
                      'translation':str(r.translation or ''),'source':str(r.text or ''),
                      'target_lang':r.target_lang,'direction':str(getattr(r,'_direction','auto')),
                      'font_size':float(r.font_size)})
    if ctx.result.mode=='RGBA':ctx.result.getchannel('A').save(folder/'alpha.png')
    (folder/'state.json').write_text(json.dumps({'regions':items},ensure_ascii=False),encoding='utf8')
    return key

def render(page_id,edits):
    if not re.fullmatch('[0-9a-f]{32}',page_id):raise ValueError('Invalid page')
    folder=Path('/app/review-library/review-images')/page_id
    state=json.loads((folder/'state.json').read_text(encoding='utf8'))
    with Image.open(folder/'base.png') as image:canvas=np.array(image.convert('RGB'))
    updates={e.frame:e.text for e in edits}
    if len(updates)!=len(edits) or any(i>=len(state['regions']) for i in updates):raise ValueError('Invalid frame index')
    regions=[]
    for i,r in enumerate(state['regions']):
        text=updates.get(i,r['translation'])
        regions.append(SimpleNamespace(xyxy=np.array(r['bounds']),lines=np.array(r['lines']),translation=text,
            target_lang=r['target_lang'],font_size=r['font_size'],_direction=r['direction']))
    from manga_translator.rendering.comic_layout import draw_page,draw_horizontal_page
    active=[r for r in regions if r.translation.strip()]
    if active:
        if all(r.target_lang=='CHT' for r in active):canvas=draw_page(canvas,active)
        elif all(r.target_lang in ('ENG','KOR') for r in active):canvas=draw_horizontal_page(canvas,active)
        else:raise ValueError('Unsupported language combination')
    result=Image.fromarray(canvas)
    if (folder/'alpha.png').is_file():
        with Image.open(folder/'alpha.png') as alpha:result.putalpha(alpha)
    output=io.BytesIO();result.save(output,format='PNG');return output.getvalue()
