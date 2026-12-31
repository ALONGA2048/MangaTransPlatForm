import json,hashlib
from pathlib import Path
r=Path('/training') if Path('/training').exists() else Path(__file__).resolve().parent
old=r/'run-001';new=r/'run-002'
a=json.loads((old/'before.json').read_text(encoding='utf8'));b=json.loads((old/'after.json').read_text(encoding='utf8'));c=json.loads((new/'after.json').read_text(encoding='utf8'))
assert a['test']==json.loads((new/'before.json').read_text(encoding='utf8'))['test']
result={'conditions':['base NF4, adapter disabled','run-001, unreviewed general text, lr=1e-4','run-002, AI-reviewed dialogue subset, lr=2e-5'],'metrics':[{k:x[k] for k in ['validation_token_weighted_loss','test_chrf','test_samples','validation_samples','seconds']} for x in [a,b,c]],'items':[],'limitations':['same previously inspected regression set, not a blind new test','data and learning rate both changed; no individual causal attribution','AI review, not independent human verification','24 test rows contain only 22 distinct Japanese sources','chrF is string overlap, not semantic accuracy']}
lines=['# 同一測試的逐句比較','', '底模、第一輪與第二輪，使用相同 prompt 與 greedy 解碼。以下不使用改寫參考答案；中文詞句不同不一定代表錯譯。','']
for group in ['test','probes']:
 lines+=['## '+('原保留測試集前 24 筆' if group=='test' else '固定對話探針'),'']
 for i,(x,y,z) in enumerate(zip(a[group],b[group],c[group]),1):
  assert x['source']==y['source']==z['source']
  item={'group':group,'index':i,'source':x['source'],'base':x['prediction'],'run001':y['prediction'],'run002':z['prediction']}
  if 'reference' in x:item['reference']=x['reference']
  result['items'].append(item)
  lines += [f"### {i}. {x['source']}",'']
  if 'reference' in x:lines+=['社群參考：'+x['reference'],'']
  for label,k in [('底模','base'),('第一輪','run001'),('第二輪','run002')]:lines += [label+'：'+item[k].replace('\n',' / '),'']
(new/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
(new/'COMPARISON.md').write_text('\n'.join(lines),encoding='utf8')
print(json.dumps(result['metrics'],ensure_ascii=False,indent=2))
