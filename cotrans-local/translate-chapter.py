"""Translate the local Japanese chapter through the running Cotrans API, one page per request."""
import argparse
import json
from pathlib import Path
import struct, time, os, fcntl, io, sys
import httpx
from PIL import Image

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('language', choices=('CHT','ENG','KOR'), nargs='?', default='CHT')
language=parser.parse_args().language
src=Path('/app/server/desk/library/oshi-1')
out=Path('/app/result') / ('oshi-1-'+language.lower())
out.mkdir(exist_ok=True)
lock=(out/'batch.lock').open('a')
fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
config={
 'ocr':{'ocr':'mocr','use_mocr_merge':True},
 'detector':{'detector':'ctd','detection_size':1536,'box_threshold':0.7,'unclip_ratio':2.3},
 'force_simple_sort':True,
 'render':{'direction':'auto' if language=='CHT' else 'horizontal','font_color':'000000:FFFFFF'},
 'translator':{'translator':'claude','target_lang':language,'enable_post_translation_check':False,'no_text_lang_skip':True},
 'inpainter':{'inpainter':'lama_large','inpainting_size':1024},
 'mask_dilation_offset':30
}
pages=[src/f'{n:03}.webp' for n in range(41)]
def publish(state, number, stage):
    complete=[n for n in range(len(pages)) if (out/f'{n:03}.png').is_file()]
    d={'state':state,'page':number,'stage':stage,'total':len(pages),'done':len(complete),'time':time.time()}
    temp=out/'status.tmp'
    temp.write_text(json.dumps(d))
    temp.replace(out/'status.json')
def readexact(stream, n):
    while len(stream[0]) < n:
        stream[0].extend(next(stream[1]))
    data=bytes(stream[0][:n]);del stream[0][:n]
    return data
def handle_page(client,n,file):
    dest=out/f'{n:03}.png'
    if dest.exists():return
    publish('running',n+1,'upload')
    with file.open('rb') as f,client.stream('POST','/translate/with-form/image/stream',files={'image':(file.name,f,'image/webp')},data={'config':json.dumps(config)}) as r:
        r.raise_for_status()
        stream=[bytearray(),r.iter_bytes()]
        while True:
            tag,size=struct.unpack('>BI',readexact(stream,5))
            if size>134217728:raise ValueError('frame')
            data=readexact(stream,size)
            if tag==0:break
            if tag==2:
                import re
                error=re.search(rb'HTTP [0-9]{3}',data)
                raise RuntimeError(error.group().decode() if error else 'worker error')
            if tag==1:
                stage=data.decode().split(':')[0]
                if stage.startswith(('error','cancelled')):raise RuntimeError('translation error')
                if stage.isascii() and len(stage)<48:publish('running',n+1,stage)
    with Image.open(io.BytesIO(data)) as img, Image.open(file) as original:
        img.load()
        if img.format!='PNG' or img.size!=original.size:raise ValueError('dimensions')
    temp=dest.with_suffix('.tmp')
    temp.write_bytes(data)
    temp.replace(dest)
    publish('running',n+1,'saved')
    print('saved',n+1,flush=True)

def translate_page(client, number, file):
    for attempt in range(3):
        try:
            handle_page(client, number, file)
            return
        except (httpx.TransportError, StopIteration, RuntimeError) as error:
            retryable = not isinstance(error, RuntimeError) or str(error) in {
                'worker error', 'translation error', 'HTTP 429', 'HTTP 500',
                'HTTP 502', 'HTTP 503', 'HTTP 504', 'HTTP 529',
            }
            if not retryable or attempt == 2:
                raise
            publish('running', number+1, 'retry')
            time.sleep(15 * (attempt+1))

n=0
try:
    with httpx.Client(base_url='http://127.0.0.1:5003',timeout=900,trust_env=False) as client:
        if not client.get('/claude/status').json()['configured']:raise RuntimeError('missing key')
        for n,file in enumerate(pages):
            translate_page(client,n,file)
    publish('done',len(pages),'finished')
except Exception as exc:
    reason=str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__
    publish('error',n+1,reason)
    sys.exit(reason)
