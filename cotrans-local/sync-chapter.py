"""Sync completed pages from the local volume. Never call a translation provider."""
import json
import os
import subprocess
import time
from pathlib import Path
from PIL import Image

root=Path(__file__).resolve().parent/'local-app/server/desk/library'
src=root/'oshi-1'
dest=root/'oshi-1-cht'
dest.mkdir(parents=True,exist_ok=True)
container='manga-cotrans-local'
folder='/app/result/oshi-1-cht'
sizes=[]
for i in range(41):
    with Image.open(src/f'{i:03}.webp') as image:
        sizes.append(image.size)
(root/'oshi-1'/'sizes.json').write_text(json.dumps(sizes))
seen=set()
while len(seen)<41:
    data=subprocess.check_output(['docker','exec',container,'cat',folder+'/status.json'])
    status=json.loads(data)
    for i in range(status['done']):
        if i in seen:continue
        name=f'{i:03}.png'
        target=dest/name
        tmp=dest/(name+'.tmp')
        if not target.exists():
            subprocess.run(['docker','cp',container+':'+folder+'/'+name,str(tmp)],check=True)
        check=target if target.is_file() else tmp
        with Image.open(check) as img:
            assert img.size==sizes[i] and img.format=='PNG',name
            img.load()
        if check==tmp:tmp.replace(target)
        seen.add(i)
        print('Saved',i+1,flush=True)
    tmp=dest/'status.tmp'
    tmp.write_bytes(data)
    tmp.replace(dest/'status.json')
    if status['state']=='error':break
    if len(seen)<41:time.sleep(8)
