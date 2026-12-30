"""Compare translation methods directly against the same private llama.cpp instance."""
import asyncio,json,time,sys,types,hashlib
from pathlib import Path
from unittest.mock import patch
import httpx
root=Path(__file__).parent
import short
class Trace(list):
    def __init__(self,src):
        super().__init__(src)
        self.written=[]
    def __setitem__(self,k,v):
        self.written.append(k)
        super().__setitem__(k,v)
async def run(which,name,src,context):
    mod=types.ModuleType('isolated')
    code=(root/'second.py').read_text(encoding='utf8')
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
        if which=='second':
            out=await t._translate('auto','Chinese (Traditional)',src)
        else:
            async with httpx.AsyncClient(base_url='http://hymt:8080',timeout=300,trust_env=False) as client:
                out=await short.translate(client,which,src,context,Trace(src),mod)
        latency=round(time.perf_counter()-start,3)
    kept=[i for i,s in enumerate(src) if s==out[i]]
    expected={i for i,s in enumerate(src) if s not in t.uncertain and '□' not in s and '�' not in s}
    assert set(out.written)==expected and len(src)==len(out) and all(out)
    assert all(src[i]==out[i] for i in set(range(len(src)))-expected)
    print(json.dumps(dict(name=name,version=which,seconds=latency,writes=out.written,kept=kept,src=src,out=out,calls=calls,context=context),ensure_ascii=False),flush=True)
async def main():
    final=sys.argv[1]=='holdout'
    files=['frozen.sha256','code.sha256']+(['selection.sha256'] if final else [])
    for f in files:
        for line in (root/f).read_text().splitlines():
            h,n=line.split('  ')
            assert hashlib.sha256((root/n).read_bytes()).hexdigest()==h
    variants=['second',(root/'selected.txt').read_text().strip()] if final else ['second','native','adjacent']
    cases=json.loads((root/('holdout.json' if final else 'dev.json')).read_text(encoding='utf8'))
    for i,(name,notes,src,*_) in enumerate(cases):
        k=i%len(variants)
        for v in variants[k:]+variants[:k]:
            await run(v,name,src,notes)
asyncio.run(main())
