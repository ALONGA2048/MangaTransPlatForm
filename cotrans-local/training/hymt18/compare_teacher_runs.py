import json,hashlib
from pathlib import Path
r=Path(__file__).resolve().parent
folders=['run-001','run-002','run-003']
base=json.loads((r/'run-001/before.json').read_text(encoding='utf8'))
runs=[base]+[json.loads((r/n/'after.json').read_text(encoding='utf8')) for n in folders]
assert json.loads((r/'run-003/before.json').read_text(encoding='utf8'))['test']==base['test']
labels=['底模','第一輪一般資料','第二輪校訂口語','第三輪7B教師']
result={'conditions':labels,'metrics':[{k:x[k] for k in ['validation_token_weighted_loss','test_chrf','test_samples','validation_samples','seconds']} for x in runs],'items':[],'context':[],'limitations':['known regression set, not a new blind test','24 test rows contain 22 distinct Japanese sources','AI semantic review, no independent human evaluation','NF4 Transformers comparison, not merged GGUF deployment','context timing excluded from primary evaluation seconds']}
lines=['# 四個版本的相同測試逐句比較','','同一原文、prompt、greedy解碼與未改寫社群參考。chrF不等於語意正確率。','']
for group in ['test','probes']:
 lines+=['## '+('保留測試24筆' if group=='test' else '固定探針6筆'),'']
 for i,records in enumerate(zip(*(x[group] for x in runs)),1):
  assert len({x['source'] for x in records})==1
  item={'group':group,'index':i,'source':records[0]['source'],'predictions':dict(zip(labels,[x['prediction'] for x in records]))}
  lines+=[f"### {i}. {item['source']}",'']
  if group=='test':item['reference']=records[0]['reference'];lines+=['原社群參考：'+item['reference'],'']
  for label,x in zip(labels,records):lines+=[label+'：'+x['prediction'].replace('\n',' / '),'']
  result['items'].append(item)
a=json.loads((r/'run-003/before.json').read_text(encoding='utf8'));b=runs[-1]
lines+=['## 未訓練common路線的10筆上下文檢查','','以下沒有人工參考譯文，也不報正確率；保留前後文讓讀者對照。','']
for x,y in zip(a['context_probes'],b['context_probes']):
 assert x['id']==y['id']
 item=dict(x,before=x['prediction'],after=y['prediction']);item.pop('prediction');result['context'].append(item)
 lines+=[f"### {x['id']}",'','前句：'+x['context']['previous_dialogue'][0]['source'],'','本句：'+x['source'],'','後句：'+x['context']['next_dialogue'][0]['source'],'','底模：'+x['prediction'].replace('\n',' / '),'','第三輪：'+y['prediction'].replace('\n',' / '),'']
o=r/'run-003';(o/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');(o/'COMPARISON.md').write_text('\n'.join(lines),encoding='utf8')
print(json.dumps(result['metrics'],ensure_ascii=False,indent=2))
