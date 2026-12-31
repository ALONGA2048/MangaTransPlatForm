import json,hashlib
from pathlib import Path
r=Path('/training') if Path('/training').exists() else Path(__file__).resolve().parent
out=r/'run-004-fp16';rows=[];steps=[0,32,64,128]
for step in steps:
 p=out/f'eval-step-{step:04}.json'
 if not p.exists():continue
 x=json.loads(p.read_text(encoding='utf8'));item={'step':step,'validation_loss':x['validation_token_weighted_loss_corrected_labels'],'chrf':x['test_chrf'],**x['speed']}
 if step:
  m=json.loads((out/'checkpoints'/f'step-{step:04}'/'metadata.json').read_text(encoding='utf8'));item.update(training_seconds=m['training_seconds'],adapter_sha256=m['adapter_sha256'])
 rows.append(item)
result={'conditions':'original unquantized FP16 base, corrected answer+EOS loss, fixed data and hyperparameters','metrics':rows,'primary_test_rows':24,'distinct_test_sources':22,'fixed_probes':6,'context_probes':10,'limitations':['known regression set, not blind','chrF is character overlap, not semantic accuracy','AI semantic review, no independent human evaluation','HF single-request generation speed, includes prefill; no OCR/rendering','baseline adapter disabled; trained checkpoints unmerged adapters']}
lines=['# FP16固定資料與步數比較','','基準與32／64／128步使用相同原文、prompt、解碼與原參考譯文。','']
available=[(step,json.loads((out/f'eval-step-{step:04}.json').read_text(encoding='utf8'))) for step in steps if (out/f'eval-step-{step:04}.json').exists()]
for group in ['test','probes','context_probes']:
 lines+=['## '+{'test':'原保留測試24筆','probes':'固定探針6筆','context_probes':'原上下文檢查10筆'}[group],'']
 if not available:continue
 for i,rec in enumerate(available[0][1][group]):
  lines+=[f"### {i+1}. {rec['source']}",'']
  if group=='test':lines+=['原社群參考：'+rec['reference'],'']
  if group=='context_probes':lines+=['前句：'+rec['context']['previous_dialogue'][0]['source'],'','後句：'+rec['context']['next_dialogue'][0]['source'],'']
  for step,x in available:lines += [('FP16基準' if not step else f'{step}步')+'：'+x[group][i]['prediction'].replace('\n',' / '),'']
if out.exists():
 (out/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');(out/'COMPARISON.md').write_text('\n'.join(lines),encoding='utf8')
print(json.dumps(result,ensure_ascii=False,indent=2))

