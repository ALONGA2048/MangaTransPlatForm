import json,hashlib,time,torch
from pathlib import Path
from safetensors.torch import load_file
from transformers import AutoModelForCausalLM,AutoTokenizer
from peft import PeftModel
from fp16_lab import generate,read_rows,ROOT,write_json
r=ROOT;o=r/'run-004-fp16';torch.set_num_threads(4);checks=[]
for step in [32,64,128]:
 p=o/'checkpoints'/f'step-{step:04}';meta=json.loads((p/'metadata.json').read_text(encoding='utf8'));w=load_file(p/'adapter/adapter_model.safetensors');assert len(w)==128 and all(torch.isfinite(t).all() for t in w.values())
 assert all(bool((t!=0).any()) for name,t in w.items() if 'lora_B' in name)
 assert hashlib.sha256((p/'adapter/adapter_model.safetensors').read_bytes()).hexdigest()==meta['adapter_sha256']
 state=torch.load(p/'training-state.pt',map_location='cpu',weights_only=False);assert state['step']==step and all(int(x['step'])==step for x in state['optimizer']['state'].values())
 checks.append({'step':step,'tensors_finite':128,'optimizer_actual_steps':step,'sha256':meta['adapter_sha256']});del w,state
base=AutoModelForCausalLM.from_pretrained(r/'base-model',dtype=torch.float16,device_map={'':0},attn_implementation='eager',local_files_only=True).eval();tok=AutoTokenizer.from_pretrained(r/'base-model')
model=PeftModel.from_pretrained(base,o/'checkpoints/step-0032/adapter',adapter_name='s32',is_trainable=False)
for step in [64,128]:model.load_adapter(o/'checkpoints'/f'step-{step:04}'/'adapter',adapter_name=f's{step}',is_trainable=False)
model.eval();tests=read_rows(r/'data/test.jsonl')[:24];prefix=read_rows(r/'data/train.jsonl')[0]['messages'][0]['content'].rsplit('\n',1)[0]+'\n';bench=[]
def measure(step):
 ev=json.loads((o/f'eval-step-{step:04}.json').read_text(encoding='utf8'));cases=[(x['messages'],y['prediction']) for x,y in zip(tests,ev['test'])]
 cases += [([{'role':'user','content':prefix+x['source']}],x['prediction']) for x in ev['probes']]
 for i in [0,3,17]:
  got=generate(model,tok,cases[i][0])['prediction'];assert got==cases[i][1],('warmup',step,i,got,cases[i][1])
 output=[]
 for i,(messages,expected) in enumerate(cases):
  result=generate(model,tok,messages);assert result['prediction']==expected,(step,i,result['prediction'],expected);output.append(result)
  if (i+1)%10==0:print(json.dumps({'phase':'reload_benchmark','step':step,'completed':i+1,'total':30}),flush=True)
 seconds=sum(x['seconds'] for x in output);tokens=sum(x['generated_tokens_including_eos'] for x in output)
 result={'step':step,'requests':30,'all_reload_predictions_match':True,'generation_seconds':seconds,'mean_request_seconds':seconds/30,'generated_tokens_including_eos':tokens,'tokens_per_second_including_prefill':tokens/seconds,'warmup_requests_excluded':3,'items':output}
 bench.append(result);write_json(o/'standardized-speed.json',{'method':'single fresh process; all adapters loaded once; condition order 0,64,32,128; identical 3 representative warmups per condition; one measured 30-request sweep each; no optimizer and no persistent prompt cache','benchmarks':bench})
 print(json.dumps({k:v for k,v in result.items() if k!='items'}),flush=True)
for step in [0,64,32,128]:
 if step==0:
  with model.disable_adapter():measure(step)
 else:
  model.set_adapter(f's{step}');model.eval();measure(step)
for item in checks:item['reload_predictions_matched']=30
write_json(o/'checkpoint-verification.json',{'all_three_reloaded':True,'checks':checks,'baseline_predictions_matched':30,'benchmark_output_matches_all_saved_evaluations':True})
