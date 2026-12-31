"""Shared FP16 LoRA lab: frozen original base, FP32 adapters, EOS-bounded SFT."""
import json,time,math,random,hashlib,os
from pathlib import Path
os.environ['TOKENIZERS_PARALLELISM']='false'
import torch
from transformers import AutoTokenizer,AutoModelForCausalLM,set_seed
from peft import LoraConfig,get_peft_model,PeftModel
import sacrebleu
ROOT=Path('/training');SEED=20261231

def read_rows(path):return [json.loads(s) for s in path.read_text(encoding='utf8').splitlines() if s.strip()]
def write_json(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
def log(out,**x):
 x['wall_time']=time.time();print(json.dumps(x,ensure_ascii=False),flush=True)
 with (out/'events.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(x,ensure_ascii=False)+'\n')

def encode(tok,record,device='cuda'):
 messages=record['messages'];prefix=tok.apply_chat_template(messages[:1],tokenize=False,add_generation_prompt=True);full=tok.apply_chat_template(messages,tokenize=False)
 p=tok(prefix,add_special_tokens=False)['input_ids'];ids=tok(full,add_special_tokens=False)['input_ids'];assert ids[:len(p)]==p
 end=next(i for i in range(len(p),len(ids)) if ids[i]==tok.eos_token_id);removed=len(ids)-end-1;ids=ids[:end+1]
 labels=[-100]*len(p)+ids[len(p):];assert 0<len(p)<len(ids)<=512 and ids[-1]==tok.eos_token_id
 assert all(x==-100 for x in labels[:len(p)]) and labels[-1]==tok.eos_token_id
 return {'input_ids':torch.tensor([ids],device=device),'attention_mask':torch.ones((1,len(ids)),dtype=torch.long,device=device),'labels':torch.tensor([labels],device=device)}, {'full_tokens':len(ids),'answer_tokens':len(ids)-len(p)-1,'supervised_tokens':len(ids)-len(p),'removed_after_eos':removed}

def load_model(out,adapter=None):
 torch.set_num_threads(4);set_seed(SEED);t=time.monotonic();tok=AutoTokenizer.from_pretrained(ROOT/'base-model');tok.pad_token=tok.pad_token or tok.eos_token
 base=AutoModelForCausalLM.from_pretrained(ROOT/'base-model',dtype=torch.float16,device_map={'':0},attn_implementation='eager',local_files_only=True)
 base.requires_grad_(False)
 if adapter:model=PeftModel.from_pretrained(base,adapter,is_trainable=True)
 else:model=get_peft_model(base,LoraConfig(r=8,lora_alpha=16,lora_dropout=0.05,target_modules=['q_proj','v_proj'],task_type='CAUSAL_LM',bias='none'))
 params=[p for p in model.parameters() if p.requires_grad]
 assert params and all(p.dtype==torch.float32 for p in params)
 assert not getattr(base,'is_loaded_in_4bit',False)
 assert all(not p.requires_grad for n,p in model.named_parameters() if '.lora_' not in n)
 if not adapter:assert all(bool((p==0).all()) for n,p in model.named_parameters() if 'lora_B' in n)
 model.enable_input_require_grads();model.config.use_cache=False
 log(out,phase='loaded',seconds=time.monotonic()-t,base_dtype=str(base.model.embed_tokens.weight.dtype),adapter_dtype=str(params[0].dtype),trainable_parameters=sum(p.numel() for p in params),quantization=None)
 return model,tok,params

def fixed_loss(model,tok,records):
 model.eval();model.gradient_checkpointing_disable();total=0.;n=0
 with torch.inference_mode():
  for record in records:
   b,stats=encode(tok,record);value=float(model(**b,use_cache=False).loss);assert math.isfinite(value);total+=value*stats['supervised_tokens'];n+=stats['supervised_tokens']
 return total/n

def generate(model,tok,messages):
 torch.cuda.synchronize();t=time.monotonic();prompt=tok.apply_chat_template(messages[:1],tokenize=False,add_generation_prompt=True);batch=tok(prompt,add_special_tokens=False,return_tensors='pt').to('cuda')
 with torch.inference_mode():ids=model.generate(**batch,max_new_tokens=96,do_sample=False,repetition_penalty=1.05,use_cache=True,pad_token_id=tok.pad_token_id)
 new=ids[0,batch.input_ids.shape[1]:];text=tok.decode(new,skip_special_tokens=True).strip();torch.cuda.synchronize();elapsed=time.monotonic()-t
 return {'prediction':text,'seconds':elapsed,'prompt_tokens':batch.input_ids.shape[1],'generated_tokens_including_eos':len(new),'terminated_with_eos':bool(len(new) and int(new[-1])==tok.eos_token_id)}

def evaluate(model,tok,out,step,kind,train_records):
 model.eval();model.gradient_checkpointing_disable();started=time.monotonic()
 if kind=='sanity':
  nll=fixed_loss(model,tok,train_records);items=[]
  for i,rec in enumerate(train_records):
   pred=generate(model,tok,rec['messages']);meta=rec['metadata'];items.append(dict(id=meta['id'],source=meta['japanese'],target=rec['messages'][1]['content'],expected_facts=meta['sanity_expected_facts'],required_name_map={jp:zh for jp,zh in meta['name_glossary'].items() if jp in meta['japanese']},**pred))
   if (i+1)%4==0:log(out,phase='sanity_eval',step=step,completed=i+1,total=len(train_records))
  result={'step':step,'fixed_train_loss':nll,'items':items,'seconds':time.monotonic()-started}
 else:
  validation=read_rows(ROOT/'data/validation.jsonl')[:32];test=read_rows(ROOT/'data/test.jsonl')[:24];context=read_rows(ROOT/'teacher-v3/context-eval.jsonl');nll=fixed_loss(model,tok,validation)
  # Equal warm-up for every checkpoint, excluded from reported primary generation speed.
  generate(model,tok,[{'role':'user','content':'将以下文本翻译为台灣繁體中文，只輸出譯文。\nこんにちは。'}])
  items=[]
  for i,rec in enumerate(test):
   items.append(dict(source=rec['metadata']['japanese'],reference=rec['messages'][1]['content'],**generate(model,tok,rec['messages'])))
   if (i+1)%6==0:log(out,phase='test_eval',step=step,completed=i+1,total=len(test))
  prefix=read_rows(ROOT/'data/train.jsonl')[0]['messages'][0]['content'].rsplit('\n',1)[0]+'\n';old=json.loads((ROOT/'run-001/before.json').read_text(encoding='utf8'))['probes'];probes=[]
  for rec in old:probes.append(dict(source=rec['source'],**generate(model,tok,[{'role':'user','content':prefix+rec['source']}])))
  ctx=[]
  for i,rec in enumerate(context):
   ctx.append(dict(id=rec['metadata']['id'],source=rec['metadata']['japanese'],context=rec['metadata']['context'],**generate(model,tok,rec['messages'])))
   if (i+1)%5==0:log(out,phase='context_eval',step=step,completed=i+1,total=len(context))
  primary=items+probes;seconds=sum(x['seconds'] for x in primary);tokens=sum(x['generated_tokens_including_eos'] for x in primary)
  result={'step':step,'validation_token_weighted_loss_corrected_labels':nll,'test_chrf':sacrebleu.corpus_chrf([x['prediction'] for x in items],[[x['reference'] for x in items]]).score,'test':items,'probes':probes,'context_probes':ctx,'speed':{'primary_requests':len(primary),'generation_seconds_including_prefill':seconds,'generated_tokens_including_eos':tokens,'tokens_per_second_including_prefill':tokens/seconds,'mean_request_seconds':seconds/len(primary),'context_generation_seconds':sum(x['seconds'] for x in ctx),'warmup_excluded':True},'all_generation_terminated':all(x['terminated_with_eos'] for x in primary+ctx),'total_eval_seconds':time.monotonic()-started}
  if step==0:
   expected=json.loads((ROOT/'diagnostics-001/fp16-compatibility.json').read_text(encoding='utf8'))['probes']
   assert [x['prediction'] for x in probes]==[x['base'] for x in expected],'FP16 baseline drift'
 path=out/f'eval-step-{step:04}.json';write_json(path,result);log(out,phase='evaluated',step=step,loss=nll,chrf=result.get('test_chrf'),seconds=time.monotonic()-started)
 return result

def save_checkpoint(model,out,step,optim,scheduler,scaler,training_seconds):
 folder=out/'checkpoints'/f'step-{step:04}';folder.mkdir(parents=True,exist_ok=True);model.save_pretrained(folder/'adapter')
 state={'step':step,'optimizer':optim.state_dict(),'scheduler':scheduler.state_dict(),'scaler':scaler.state_dict(),'torch_rng':torch.get_rng_state(),'cuda_rng':torch.cuda.get_rng_state_all(),'python_rng':random.getstate(),'training_seconds':training_seconds}
 torch.save(state,folder/'training-state.pt');write_json(folder/'metadata.json',{'step':step,'training_seconds':training_seconds,'adapter_sha256':hashlib.sha256((folder/'adapter/adapter_model.safetensors').read_bytes()).hexdigest(),'optimizer_state_saved':True,'constant_lr':2e-5})
 return folder

def train(out,kind,max_steps,resume_step=0):
 out.mkdir(parents=True,exist_ok=True)
 if not resume_step and (out/'events.jsonl').exists():raise RuntimeError('Run exists; choose a fresh directory')
 records=read_rows(ROOT/('fp16-v4/sanity16.jsonl' if kind=='sanity' else 'fp16-v4/fixed-train256.jsonl'))
 adapter=out/'checkpoints'/f'step-{resume_step:04}'/'adapter' if resume_step else None
 model,tok,params=load_model(out,adapter);audit=[]
 for rec in records:_,a=encode(tok,rec,'cpu');audit.append(a)
 write_json(out/'label-audit.json',{'rows':len(records),'answer_tokens':sum(x['answer_tokens'] for x in audit),'supervised_tokens_with_eos':sum(x['supervised_tokens'] for x in audit),'removed_post_eos_tokens':sum(x['removed_after_eos'] for x in audit),'max_full_tokens':max(x['full_tokens'] for x in audit),'post_eos_supervised':0,'prompt_mask_correct':True,'truncation':False})
 optim=torch.optim.AdamW(params,lr=2e-5,weight_decay=0.0);scheduler=torch.optim.lr_scheduler.LambdaLR(optim,lambda _:1.0);scaler=torch.amp.GradScaler('cuda',init_scale=256.0,growth_interval=2000);cumulative=0.
 if resume_step:
  state=torch.load(out/'checkpoints'/f'step-{resume_step:04}'/'training-state.pt',map_location='cuda',weights_only=False);assert state['step']==resume_step
  optim.load_state_dict(state['optimizer']);scheduler.load_state_dict(state['scheduler']);scaler.load_state_dict(state['scaler']);torch.set_rng_state(state['torch_rng'].cpu());torch.cuda.set_rng_state_all([x.cpu() for x in state['cuda_rng']]);random.setstate(state['python_rng']);cumulative=state['training_seconds'];del state
 else:
  with model.disable_adapter():evaluate(model,tok,out,0,kind,records)
 checkpoints={16,32,64} if kind=='sanity' else {32,64,128};skipped=0
 for step in range(resume_step+1,max_steps+1):
  # Fixed data and deterministic epoch shuffles; step means a successful optimizer update.
  indices=[]
  for micro in range((step-1)*8,step*8):
   epoch,pos=divmod(micro,len(records));order=list(range(len(records)));random.Random(SEED+epoch).shuffle(order);indices.append(order[pos])
  retries=0;t=time.monotonic()
  while True:
   model.train();model.config.use_cache=False;model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant':False});optim.zero_grad(set_to_none=True);losses=[]
   for index in indices:
    b,_=encode(tok,records[index]);value=model(**b,use_cache=False).loss
    if not torch.isfinite(value):raise RuntimeError('Non-finite loss')
    losses.append(float(value.detach()));scaler.scale(value/8).backward()
   scaler.unscale_(optim)
   norm=torch.nn.utils.clip_grad_norm_(params,1.0,error_if_nonfinite=False)
   if not torch.isfinite(norm):
    scaler.step(optim);scaler.update();skipped+=1;retries+=1;log(out,phase='overflow_retry',step=step,scale=scaler.get_scale(),retries=retries)
    if retries>4:raise RuntimeError('Repeated gradient overflow')
    continue
   scaler.step(optim);scaler.update();scheduler.step();optim.zero_grad(set_to_none=True)
   assert int(optim.state[params[0]]['step'])==step,'Optimizer update count mismatch'
   break
  torch.cuda.synchronize();elapsed=time.monotonic()-t;cumulative+=elapsed
  log(out,phase='train',step=step,micro_batches=step*8,mean_loss=sum(losses)/len(losses),grad_norm=float(norm),seconds=elapsed,training_seconds=cumulative,scale=scaler.get_scale(),skipped_updates=skipped,peak_gpu_allocated_mib=torch.cuda.max_memory_allocated()/2**20)
  if step in checkpoints:
   save_checkpoint(model,out,step,optim,scheduler,scaler,cumulative);evaluate(model,tok,out,step,kind,records)
 log(out,phase='complete',step=max_steps,training_seconds=cumulative,skipped_updates=skipped)
 write_json(out/'summary.json',{'kind':kind,'actual_optimizer_steps':max_steps,'training_seconds':cumulative,'skipped_updates_this_process':skipped,'base_dtype':'FP16','adapter_dtype':'FP32','quantization':None,'learning_rate':2e-5,'rank':8,'alpha':16,'targets':['q_proj','v_proj'],'gradient_accumulation':8,'peak_gpu_allocated_mib':torch.cuda.max_memory_allocated()/2**20})
