import argparse
from fp16_lab import ROOT,train
p=argparse.ArgumentParser();p.add_argument('--mode',choices=['sanity','main'],required=True);p.add_argument('--max-steps',type=int,required=True);p.add_argument('--resume-step',type=int,default=0);a=p.parse_args()
out=ROOT/('sanity-fp16-001' if a.mode=='sanity' else 'run-004-fp16')
if a.mode=='main':
 import json
 gate=json.loads((ROOT/'fp16-v4/gate-review.json').read_text(encoding='utf8'))
 assert gate['passed'] and gate['semantic_cases_passed']==16,'Sanity gate has not passed'
train(out,a.mode,a.max_steps,a.resume_step)
