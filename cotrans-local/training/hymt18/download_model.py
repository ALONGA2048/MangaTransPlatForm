import urllib.request,json,hashlib
from pathlib import Path
p=Path('cotrans-local/training/hymt18');d=json.loads((p/'model-files.json').read_bytes());rev=d['sha'];folder=p/'base-model';folder.mkdir(exist_ok=True)
files=['config.json','generation_config.json','chat_template.jinja','special_tokens_map.json','tokenizer.json','tokenizer_config.json','LICENSE.txt','model.safetensors']
for name in files:
 dest=folder/name;item=next(x for x in d['siblings'] if x['rfilename']==name)
 if dest.exists() and dest.stat().st_size==item['size']:continue
 urllib.request.urlretrieve(f'https://huggingface.co/tencent/Hy-MT3-1.8B/resolve/{rev}/{name}',str(dest)+'.part')
 actual=hashlib.sha256(Path(str(dest)+'.part').read_bytes()).hexdigest();expected=item.get('lfs',{}).get('sha256')
 if expected and actual!=expected:raise RuntimeError('SHA256 mismatch '+name)
 Path(str(dest)+'.part').rename(dest);print(name,item['size'],actual,flush=True)
(p/'base-model-source.json').write_text(json.dumps({'repository':d['id'],'revision':rev,'files':[{k:v for k,v in x.items() if k in ('rfilename','size','lfs')} for x in d['siblings'] if x['rfilename'] in files]},indent=2))
