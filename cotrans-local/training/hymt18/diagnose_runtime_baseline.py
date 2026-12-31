import json,subprocess,time
from pathlib import Path
r=Path(__file__).resolve().parent;o=r/'diagnostics-001';o.mkdir(exist_ok=True)
old=json.loads((r/'run-001/before.json').read_text(encoding='utf8'))
prefix=json.loads((r/'data/train.jsonl').read_text(encoding='utf8').splitlines()[0])['messages'][0]['content'].rsplit('\n',1)[0]+'\n'
code="""import sys,json,urllib.request
for line in sys.stdin:
 req=urllib.request.Request('http://hymt:8080/v1/chat/completions',data=line.encode(),headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(req,timeout=180) as response: data=json.load(response)
 print(json.dumps(data,ensure_ascii=False),flush=True)
"""
b=subprocess.Popen(['docker','exec','-i','manga-local-web-1','python','-u','-c',code],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding='utf8');items=[]
try:
 for x in old['probes']:
  body={'model':'hymt18','messages':[{'role':'user','content':prefix+x['source']}],'temperature':0,'max_tokens':96,'seed':20261231};t=time.monotonic()
  b.stdin.write(json.dumps(body,ensure_ascii=False)+'\n');b.stdin.flush();data=json.loads(b.stdout.readline());choice=data['choices'][0]
  item={'source':x['source'],'prompt':body['messages'][0]['content'],'q8_prediction':choice['message']['content'].strip(),'nf4_saved_base':x['prediction'],'finish_reason':choice['finish_reason'],'timings':data.get('timings'),'seconds':time.monotonic()-t};items.append(item)
  print(json.dumps(item,ensure_ascii=False),flush=True)
finally:
 b.stdin.close();b.wait(timeout=190)
(o/'llama-q8.json').write_text(json.dumps({'model':'Hy-MT3-1.8B-Q8_0.gguf','adapter_applied':False,'items':items},ensure_ascii=False,indent=2),encoding='utf8')
