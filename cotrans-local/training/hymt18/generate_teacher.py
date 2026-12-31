import json,time,re,subprocess,hashlib
from pathlib import Path

root=Path(__file__).resolve().parent
out=root/'teacher-v3'
candidates=json.loads((out/'candidates.json').read_text(encoding='utf8'))
logpath=out/'teacher-raw.jsonl'
done={json.loads(s)['id'] for s in logpath.read_text(encoding='utf8').splitlines()} if logpath.exists() else set()
bridge_code='''import sys,json,urllib.request
for line in sys.stdin:
 try:
  req=urllib.request.Request('http://hymt:8080/v1/chat/completions',data=line.encode(),headers={'Content-Type':'application/json'})
  with urllib.request.urlopen(req,timeout=180) as response: data=json.load(response)
  print(json.dumps(data,ensure_ascii=False),flush=True)
 except Exception as e: print(json.dumps({'bridge_error':str(e)}),flush=True)
'''
bridge=subprocess.Popen(['docker','exec','-i','manga-local-web-1','python','-u','-c',bridge_code],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding='utf8')

def faults(c,t,reason):
    issues=[]
    if reason!='stop':issues.append('incomplete_generation')
    if not t or len(t)>160:issues.append('empty_or_overlong')
    if re.search('[ぁ-んァ-ヶ]|```|[{}]|本句|前文|後文|譯文：|译文：',t):issues.append('artifact_or_japanese')
    for name in c['explicit_names']:
        if c['name_glossary'][name] not in t:issues.append('missing_name:'+name)
    return issues

try:
    for i,c in enumerate(candidates):
        if c['id'] in done:continue
        ctx=c['context'];gloss='、'.join(k+'＝'+v for k,v in c['name_glossary'].items())
        notes='以下是同一段對話相鄰原文，只作理解指代用途，不能把別句內容加入本句。\n前句（'+ctx['previous_dialogue'][0]['speaker']+'）：'+ctx['previous_dialogue'][0]['source']+'\n本句說話者：'+c['speaker']+'\n後句（'+ctx['next_dialogue'][0]['speaker']+'）：'+ctx['next_dialogue'][0]['source']
        if gloss:notes+='\n固定譯名：'+gloss
        prompt='【背景和术语】'+notes+'\n将以下文本翻译为台灣繁體中文，注意只需要输出翻译后的结果，不要额外解释。使用自然、忠實的漫畫對白。只翻譯最後這一句；保留原句所有人名、數量、時間、否定與反問，不顛倒誰對誰做了什麼。不確定的主語不要亂補，不要翻出說話者標籤，不要添加前後句內容。\n'+c['source']
        attempts=[]
        for attempt in range(2):
            p=prompt+('\n再次注意：只輸出本句完整譯文。'+('人名必須使用：'+gloss if gloss else '') if attempt else '')
            body={'model':'hymt7','messages':[{'role':'user','content':p}],'temperature':0,'max_tokens':160,'seed':20261231}
            started=time.monotonic()
            bridge.stdin.write(json.dumps(body,ensure_ascii=False)+'\n');bridge.stdin.flush()
            response=bridge.stdout.readline()
            if not response:raise RuntimeError('Teacher bridge exited')
            data=json.loads(response)
            if 'bridge_error' in data:raise RuntimeError(data['bridge_error'])
            choice=data['choices'][0];target=choice['message']['content'].strip();issues=faults(c,target,choice['finish_reason'])
            attempts.append({'prompt':p,'prompt_sha256':hashlib.sha256(p.encode()).hexdigest(),'raw':target,'finish_reason':choice['finish_reason'],'automatic_issues':issues,'usage':data.get('usage'),'timings':data.get('timings'),'seconds':time.monotonic()-started})
            if not issues:break
        record={'id':c['id'],'source_record':c,'teacher_model':'Hy-MT3-7B-Q4_K_M.gguf','alias':'hymt7','context_used':True,'status':'complete','candidate_target':target,'rule_pass':not issues,'attempts':attempts}
        with logpath.open('a',encoding='utf8') as f:f.write(json.dumps(record,ensure_ascii=False)+'\n')
        print(json.dumps({'i':i+1,'total':len(candidates),'id':c['id'],'rule_pass':not issues,'attempts':len(attempts),'seconds':round(sum(x['seconds'] for x in attempts),2)},ensure_ascii=False),flush=True)
    print('TEACHER_GENERATION_COMPLETE',flush=True)
finally:
    bridge.stdin.close()
    bridge.wait(timeout=190)
