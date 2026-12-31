import json,subprocess,time,hashlib
from pathlib import Path
r=Path(__file__).resolve().parent;o=r/'teacher-v3'
raw={x['id']:x for x in [json.loads(s) for s in (o/'teacher-raw.jsonl').read_text(encoding='utf8').splitlines()]}
feedback={line.split('\t',1)[0]:line.split('\t',1)[1] for line in (o/'repair-feedback.tsv').read_text(encoding='utf-8-sig').splitlines() if line.strip()}
log=o/'teacher-repair2.jsonl';done={json.loads(s)['id'] for s in log.read_text(encoding='utf8').splitlines()} if log.exists() else set()
bridge_code="""import sys,json,urllib.request
for line in sys.stdin:
 try:
  req=urllib.request.Request('http://hymt:8080/v1/chat/completions',data=line.encode(),headers={'Content-Type':'application/json'})
  with urllib.request.urlopen(req,timeout=180) as response: data=json.load(response)
  print(json.dumps(data,ensure_ascii=False),flush=True)
 except Exception as e: print(json.dumps({'bridge_error':str(e)}),flush=True)
"""
b=subprocess.Popen(['docker','exec','-i','manga-local-web-1','python','-u','-c',bridge_code],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding='utf8')
try:
 for i,(id,note) in enumerate(feedback.items()):
  if id in done:continue
  old=raw[id];background=old['attempts'][0]['prompt'].split('\n将以下文本翻译为',1)[0];prompt=background+'\n【忠實性與術語要求】'+note+'\n将以下文本翻译为台灣繁體中文，注意只需要输出翻译后的结果，不要额外解释。只翻譯本句，保留全部人物關係、時間、否定與語氣，別補充前後句。\n'+old['source_record']['source']
  body={'model':'hymt7','messages':[{'role':'user','content':prompt}],'temperature':0,'max_tokens':160,'seed':20261231};t=time.monotonic()
  b.stdin.write(json.dumps(body,ensure_ascii=False)+'\n');b.stdin.flush();data=json.loads(b.stdout.readline())
  if 'bridge_error' in data:raise RuntimeError(data['bridge_error'])
  choice=data['choices'][0]
  x={'id':id,'review_feedback':note,'feedback_author':'Codex AI bilingual review, not human certification','prompt':prompt,'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),'previous_target':old['candidate_target'],'candidate_target':choice['message']['content'].strip(),'finish_reason':choice['finish_reason'],'usage':data.get('usage'),'seconds':time.monotonic()-t,'teacher_model':old['teacher_model']}
  with log.open('a',encoding='utf8') as f:f.write(json.dumps(x,ensure_ascii=False)+'\n')
  print(json.dumps({'i':i+1,'total':len(feedback),'id':id,'seconds':round(x['seconds'],2)},ensure_ascii=False),flush=True)
finally:
 b.stdin.close();b.wait(timeout=190)
