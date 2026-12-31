import json,argparse,hashlib
from pathlib import Path
r=Path(__file__).resolve().parent;p=argparse.ArgumentParser();p.add_argument('--step',type=int,required=True);a=p.parse_args();o=r/'sanity-fp16-001'
b=json.loads((o/'eval-step-0000.json').read_text(encoding='utf8'));c=json.loads((o/f'eval-step-{a.step:04}.json').read_text(encoding='utf8'))
items=[]
for x,y in zip(b['items'],c['items']):
 assert x['id']==y['id'];names=list(y['required_name_map'].values());items.append({'id':y['id'],'source':y['source'],'required_facts':y['expected_facts'],'target':y['target'],'before':x['prediction'],'after':y['prediction'],'required_names':names,'all_required_names_present':all(n in y['prediction'] for n in names),'terminated':y['terminated_with_eos']})
summary={'step':a.step,'baseline_loss':b['fixed_train_loss'],'checkpoint_loss':c['fixed_train_loss'],'loss_reduction_fraction':1-c['fixed_train_loss']/b['fixed_train_loss'],'all_names_cases':sum(x['all_required_names_present'] for x in items),'all_generation_terminated':all(x['terminated'] for x in items),'items':items}
(o/f'gate-evidence-step-{a.step:04}.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(summary,ensure_ascii=False,indent=2))
