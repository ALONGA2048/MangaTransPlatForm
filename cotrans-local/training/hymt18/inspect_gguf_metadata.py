import struct,json
from pathlib import Path
r=Path(__file__).resolve().parent;o=r/'diagnostics-001';p=r.parent.parent/'models/Hy-MT3-1.8B-Q8_0.gguf'
fmt={0:'B',1:'b',2:'H',3:'h',4:'I',5:'i',6:'f',7:'?',10:'Q',11:'q',12:'d'}
with p.open('rb') as f:
 def read(n):
  x=f.read(n);assert len(x)==n;return x
 def u32():return struct.unpack('<I',read(4))[0]
 def u64():return struct.unpack('<Q',read(8))[0]
 def string(keep=True):
  n=u64()
  if keep:return read(n).decode('utf8')
  f.seek(n,1)
 def value(kind,keep=True):
  if kind in fmt:
   size=struct.calcsize('<'+fmt[kind]);v=struct.unpack('<'+fmt[kind],read(size))[0];return v if keep else None
  if kind==8:return string(keep)
  if kind==9:
   sub=u32();n=u64()
   if sub in fmt:
    f.seek(n*struct.calcsize('<'+fmt[sub]),1);return {'array_type':sub,'length':n}
   assert sub==8,sub
   for _ in range(n):string(False)
   return {'array_type':sub,'length':n}
  raise ValueError(kind)
 assert read(4)==b'GGUF';version=u32();tensors=u64();n=u64();meta={}
 for _ in range(n):
  key=string();kind=u32();v=value(kind)
  if not key.startswith('tokenizer.') or key=='tokenizer.chat_template':meta[key]=v
 result={'version':version,'tensor_count':tensors,'metadata_count':n,'metadata':meta}
(o/'gguf-metadata.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(result,ensure_ascii=False,indent=2))
