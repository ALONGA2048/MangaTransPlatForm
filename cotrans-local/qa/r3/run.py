"""Compare translation methods directly against the same private llama.cpp instance."""
import asyncio,json,time,sys,types,hashlib
from pathlib import Path
from unittest.mock import patch
import httpx
root=Path(__file__).parent
paths={'old':root/'previous/hymt_local.py','new':root/'candidate.py'}
class Trace(list):
    def __init__(self,src):
        super().__init__(src)
        self.written=[]
    def __setitem__(self,k,v):
        self.written.append(k)
        super().__setitem__(k,v)
async def run(which,name,src,context):
    mod=types.ModuleType('isolated')
    code=paths[which].read_text()
    mod.Trace=Trace
    exec(code.replace('from .common import CommonTranslator, VALID_LANGUAGES','CommonTranslator=object; VALID_LANGUAGES={}').replace('output = list(queries)','output = Trace(queries)'),mod.__dict__)
    t=mod.HyMTTranslator()
    t.context=context
    if name=='sample': t.uncertain={src[0]}
    calls=[]
    post=httpx.AsyncClient.post
    async def audit(self,url,**kw):
        assert str(self.base_url).rstrip('/')=='http://hymt:8080'
        r=await post(self,url,**kw)
        schema=kw['json'].get('response_format',{}).get('json_schema',{}).get('schema',{})
        raw=r.json()['choices'][0]['message']['content']
        detail={'type':'single'}
        if schema:
            try:actual=list(json.loads(raw,object_pairs_hook=mod._unique))
            except Exception:actual=None
            detail={'required':schema['required'],'returned':actual}
        calls.append(detail)
        return r
    with patch.object(httpx.AsyncClient,'post',audit):
        start=time.perf_counter()
        out=await t._translate('auto','Chinese (Traditional)',src)
        latency=round(time.perf_counter()-start,3)
    kept=[i for i,s in enumerate(src) if s==out[i]]
    expected={i for i,s in enumerate(src) if s not in t.uncertain and '□' not in s and '�' not in s}
    assert set(out.written)==expected and len(src)==len(out) and all(out)
    assert all(src[i]==out[i] for i in set(range(len(src)))-expected)
    print(json.dumps(dict(name=name,version=which,seconds=latency,writes=out.written,kept=kept,src=src,out=out,calls=calls,context=context),ensure_ascii=False),flush=True)
async def main():
    if sys.argv[1]=='holdout':
        for line in (root/'locked.sha256').read_text().splitlines():
            digest,file=line.split('  ')
            assert hashlib.sha256((root/file.replace(chr(92),'/')).read_bytes()).hexdigest()==digest
        cases=[(n,s,c) for n,c,s,_ in json.loads((root/'holdout.json').read_text())]
    else:
        cases=[(x['name'],x['src'],'') for x in json.loads((root/'dev.json').read_text())]
    for i,(n,s,c) in enumerate(cases):
        if len(sys.argv)>2 and n not in sys.argv[2:]:continue
        for v in (['old','new'] if i%2==0 else ['new','old']):
            await run(v,n,s,c)
asyncio.run(main())

