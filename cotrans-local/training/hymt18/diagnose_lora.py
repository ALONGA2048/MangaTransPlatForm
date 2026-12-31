import os,json,time,math,random,gc,statistics,hashlib,collections,inspect
from pathlib import Path
os.environ['TOKENIZERS_PARALLELISM']='false'
import torch
import torch.nn.functional as F
from transformers import AutoTokenizer,AutoModelForCausalLM,BitsAndBytesConfig,set_seed
from peft import PeftModel,prepare_model_for_kbit_training
from peft.tuners.lora.layer import LoraLayer
from safetensors.torch import load_file
import bitsandbytes as bnb
r=Path('/training');o=r/'diagnostics-001';o.mkdir(exist_ok=True);torch.set_num_threads(4);set_seed(20261231)
def save(name,x):(o/name).write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf8')
def event(**x):
 print(json.dumps(x,ensure_ascii=False),flush=True)
 with (o/'events.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(x,ensure_ascii=False)+'\n')
def rows(p):return [json.loads(s) for s in p.read_text(encoding='utf8').splitlines()]
tok=AutoTokenizer.from_pretrained(r/'base-model');tok.pad_token=tok.pad_token or tok.eos_token
train=rows(r/'teacher-v3/train.jsonl');val=rows(r/'data/validation.jsonl')[:32]
old=json.loads((r/'run-001/before.json').read_text(encoding='utf8'));legacy=train[0]['messages'][0]['content']
legacy=rows(r/'data/train.jsonl')[0]['messages'][0]['content'].rsplit('\n',1)[0]+'\n'
probes=[{'source':x['source'],'messages':[{'role':'user','content':legacy+x['source']}]} for x in old['probes']]

def encode(record,device='cuda'):
 messages=record['messages'];prefix=tok.apply_chat_template(messages[:1],tokenize=False,add_generation_prompt=True);full=tok.apply_chat_template(messages,tokenize=False)
 ids=tok(full,add_special_tokens=False)['input_ids'];pi=tok(prefix,add_special_tokens=False)['input_ids'];n=len(pi)
 assert full.startswith(prefix) and ids[:n]==pi and n<len(ids)
 labels=[-100]*n+ids[n:]
 return {'input_ids':torch.tensor([ids],device=device),'attention_mask':torch.ones((1,len(ids)),dtype=torch.long,device=device),'labels':torch.tensor([labels],device=device)}

# Audit every record, without a model forward pass or optimizer update.
stats=[];byvariant=collections.defaultdict(list)
for record in train:
 b=encode(record,'cpu');ids=b['input_ids'][0].tolist();label=b['labels'][0].tolist();target=[x for x in label if x!=-100];first_eos=target.index(tok.eos_token_id) if tok.eos_token_id in target else None
 s={'id':record['metadata'].get('id',record['metadata'].get('candidate_id')),'variant':record['metadata']['variant'],'full_tokens':len(ids),'supervised_tokens':len(target),'answer_text_tokens':first_eos if first_eos is not None else sum(x not in tok.all_special_ids for x in target),'tokens_after_first_eos':0 if first_eos is None else len(target)-first_eos-1,'post_eos_token_ids':[] if first_eos is None else target[first_eos+1:]};stats.append(s);byvariant[s['variant']].append(s)
trace={}
for name in ['run-001','run-002','run-003']:
 events=rows(r/name/'events.jsonl');t=[x for x in events if x['phase']=='train']
 trace[name]={'optimizer_steps':len(t),'micro_batches':t[-1]['micro_batches'],'grad_norm_min':min(x['grad_norm'] for x in t),'grad_norm_max':max(x['grad_norm'] for x in t),'clip_threshold_exceeded':sum(x['grad_norm']>1 for x in t),'last_mean_loss':t[-1]['mean_loss'],'first_mean_loss':t[0]['mean_loss'],'note':'different batches; not a fixed-set learning curve'}
audit={'all_tokenized_prefixes_match':True,'all_prompt_tokens_masked':True,'assistant_tokens_present':True,'total_rows':len(train),'supervised_tokens':sum(x['supervised_tokens'] for x in stats),'answer_text_tokens':sum(x['answer_text_tokens'] for x in stats),'full_tokens':sum(x['full_tokens'] for x in stats),'after_eos_tokens':sum(x['tokens_after_first_eos'] for x in stats),'after_eos_token_ids':sorted({v for x in stats for v in x['post_eos_token_ids']}),'after_eos_token_text':[tok.decode([v],skip_special_tokens=False) for v in sorted({v for x in stats for v in x['post_eos_token_ids']})],'eos_token':tok.eos_token,'eos_id':tok.eos_token_id,'variant_stats':{k:{'rows':len(v),'supervised_tokens':sum(x['supervised_tokens'] for x in v),'answer_text_tokens':sum(x['answer_text_tokens'] for x in v)} for k,v in byvariant.items()},'training_traces':trace,'all_rows':stats}
save('data-and-training-audit.json',audit);event(phase='data_audit',supervised_tokens=audit['supervised_tokens'],answer_text_tokens=audit['answer_text_tokens'],post_eos=audit['after_eos_tokens'])

def generate(model,messages):
 text=tok.apply_chat_template(messages[:1],tokenize=False,add_generation_prompt=True);b=tok(text,add_special_tokens=False,return_tensors='pt').to('cuda')
 with torch.inference_mode():out=model.generate(**b,max_new_tokens=96,do_sample=False,use_cache=True,pad_token_id=tok.pad_token_id)
 return tok.decode(out[0,b.input_ids.shape[1]:],skip_special_tokens=True).strip()

def run_nf4():
 q=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float32)
 base=AutoModelForCausalLM.from_pretrained(r/'base-model',quantization_config=q,device_map={'':0},dtype=torch.float32,attn_implementation='eager',local_files_only=True)
 base=prepare_model_for_kbit_training(base,use_gradient_checkpointing=False)
 model=PeftModel.from_pretrained(base,r/'run-003/adapter',is_trainable=True).eval();model.gradient_checkpointing_disable();model.config.use_cache=False
 layers=[(name,m) for name,m in model.named_modules() if isinstance(m,LoraLayer)]
 weights=load_file(r/'run-003/adapter/adapter_model.safetensors')
 matched=0
 for name,p in model.named_parameters():
  if '.lora_' not in name:continue
  key=name.replace('.default.','.')
  assert key in weights,(name,key)
  assert torch.equal(p.detach().cpu(),weights[key]),name
  matched+=1
 layer_info=[]
 for name,m in layers:
  a=m.lora_A['default'].weight.detach().float();b=m.lora_B['default'].weight.detach().float();delta=m.scaling['default']*(b@a)
  w=m.get_base_layer().weight;deq=bnb.functional.dequantize_4bit(w.data,w.quant_state).float()
  layer_info.append({'name':name,'active_adapters':m.active_adapters,'disabled':m.disable_adapters,'merged':m.merged,'scale':float(m.scaling['default']),'A_shape':list(a.shape),'B_shape':list(b.shape),'A_norm':float(a.norm()),'B_norm':float(b.norm()),'delta_frobenius_norm':float(delta.norm()),'base_frobenius_norm':float(deq.norm()),'delta_base_ratio':float(delta.norm()/deq.norm())})
 del a,b,delta,deq,w
 structure={'adapter_layers':len(layers),'checkpoint_tensors_matched_exactly':matched,'active_adapters':model.active_adapters,'trainable_parameters':sum(p.numel() for p in model.parameters() if p.requires_grad),'unexpected_trainable_base_parameters':[name for name,p in model.named_parameters() if p.requires_grad and '.lora_' not in name],'layers':layer_info}
 assert len(layers)==64 and matched==128 and not structure['unexpected_trainable_base_parameters']
 save('adapter-structure.json',structure);event(phase='adapter_structure',layers=len(layers),matched_tensors=matched)
 # Same input, toggle adapter, and then zero only B in memory. Never save the modified model.
 sample=next(x for x in train if x['metadata'].get('id')=='synthetic-roles:001' and x['metadata']['variant']=='standalone-explicit-name');batch=encode(sample)
 with torch.inference_mode():
  with model.disable_adapter():off=model(**batch,use_cache=False).logits.detach()
  on=model(**batch,use_cache=False).logits.detach()
  with model.disable_adapter():off2=model(**batch,use_cache=False).logits.detach()
  off_repeat=float((off-off2).abs().max());del off2
  backups=[]
  for _,m in layers:
   backups.append(m.lora_B['default'].weight.detach().clone());m.lora_B['default'].weight.zero_()
  zero=model(**batch,use_cache=False).logits.detach();zero_match=float((off-zero).abs().max());del zero
  for (_,m),backup in zip(layers,backups):m.lora_B['default'].weight.copy_(backup)
  backups.clear()
  restored=model(**batch,use_cache=False).logits.detach();restore_match=float((on-restored).abs().max());del restored
  mask=batch['labels'][:,1:]!=-100;u=off[:,:-1][mask].float();v=on[:,:-1][mask].float()
  la=F.log_softmax(u,dim=-1);lb=F.log_softmax(v,dim=-1)
  effect={'source':sample['metadata']['japanese'],'target':sample['messages'][1]['content'],'disabled_repeat_max_abs':off_repeat,'enabled_vs_disabled_max_abs_logit':float((u-v).abs().max()),'enabled_vs_disabled_mean_abs_logit':float((u-v).abs().mean()),'zero_B_vs_disabled_max_abs':zero_match,'restored_B_vs_enabled_max_abs':restore_match,'mean_KL_disabled_to_enabled':float((la.exp()*(la-lb)).sum(-1).mean()),'teacher_forced_token_argmax_changed':int((u.argmax(-1)!=v.argmax(-1)).sum()),'scored_target_tokens':u.shape[0]}
 del off,on,u,v,la,lb,batch
 assert effect['enabled_vs_disabled_max_abs_logit']>0 and zero_match<1e-5 and restore_match<1e-5
 save('functional-toggle.json',effect);event(phase='functional_toggle',**effect)
 # Full fixed training set and the original 32 validation records: same sequences, adapter off/on.
 per=[]
 for group,items in [('train',train),('validation',val)]:
  for i,rec in enumerate(items):
   b=encode(rec);n=int((b['labels'][:,1:]!=-100).sum())
   with torch.inference_mode():
    with model.disable_adapter():before=float(model(**b,use_cache=False).loss)
    after=float(model(**b,use_cache=False).loss)
   assert math.isfinite(before) and math.isfinite(after)
   per.append({'group':group,'index':i,'id':rec['metadata'].get('id',rec['metadata'].get('candidate_id')),'variant':rec['metadata'].get('variant','old-validation'),'tokens':n,'base_loss':before,'adapter_loss':after})
   if (i+1)%32==0:event(phase='fixed_set_loss',group=group,completed=i+1,total=len(items))
 groups=collections.defaultdict(list)
 for x in per:groups[x['group']].append(x);groups[x['group']+'/'+x['variant']].append(x)
 totals={k:{'rows':len(v),'tokens':sum(x['tokens'] for x in v),'base_loss':sum(x['base_loss']*x['tokens'] for x in v)/sum(x['tokens'] for x in v),'adapter_loss':sum(x['adapter_loss']*x['tokens'] for x in v)/sum(x['tokens'] for x in v)} for k,v in groups.items()}
 save('fixed-set-loss.json',{'summary':totals,'rows':per});event(phase='loss_totals',summary=totals)
 # Evaluate seen targeted records, so failure to fit training examples is visible separately from generalization.
 seen_ids=['synthetic-roles:001','synthetic-roles:003','synthetic-roles:016','synthetic-roles:023']
 seen=[x for x in train if x['metadata'].get('id') in seen_ids]
 generated=[]
 for i,rec in enumerate(seen):
  with model.disable_adapter():before=generate(model,rec['messages'])
  after=generate(model,rec['messages']);x={'id':rec['metadata']['id'],'variant':rec['metadata']['variant'],'source':rec['metadata']['japanese'],'target':rec['messages'][1]['content'],'base':before,'adapter':after};generated.append(x);event(phase='seen_generation',completed=i+1,total=len(seen))
 save('seen-training-generation.json',generated)
 # Backward-only gradient check. No optimizer is constructed or stepped.
 model.train();model.config.use_cache=False;model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant':False});model.zero_grad(set_to_none=True)
 b=encode(sample);loss=model(**b).loss;loss.backward()
 grads=[{'name':name,'norm':float(p.grad.norm()) if p.grad is not None else None,'finite':bool(torch.isfinite(p.grad).all()) if p.grad is not None else None} for name,p in model.named_parameters() if p.requires_grad]
 gradient={'loss':float(loss.detach()),'optimizer_steps_performed':0,'adapter_parameter_tensors':len(grads),'nonzero_gradient_tensors':sum(x['norm'] is not None and x['norm']>0 for x in grads),'finite_gradient_tensors':sum(x['finite'] is True for x in grads),'base_gradient_tensors':sum(p.grad is not None for name,p in model.named_parameters() if '.lora_' not in name),'parameters':grads}
 save('gradient-check.json',gradient);event(phase='gradient_check',nonzero=gradient['nonzero_gradient_tensors'],finite=gradient['finite_gradient_tensors'],base_grads=gradient['base_gradient_tensors'])
 model.zero_grad(set_to_none=True)
 return {'functional':effect,'fixed_loss':totals,'gradient':{k:v for k,v in gradient.items() if k!='parameters'}}

def run_full_precision():
 # Exact BF16 checkpoint values represented in FP32, no bitsandbytes quantization.
 model=AutoModelForCausalLM.from_pretrained(r/'base-model',device_map='auto',max_memory={0:5*2**30,'cpu':3*2**30},dtype=torch.float32,attn_implementation='eager',local_files_only=True).eval()
 devices={str(k):str(v) for k,v in model.hf_device_map.items()};event(phase='fp32_loaded',device_map=devices)
 items=[]
 for i,rec in enumerate(probes):
  t=time.monotonic();pred=generate(model,rec['messages']);x={'source':rec['source'],'prediction':pred,'seconds':time.monotonic()-t};items.append(x);event(phase='fp32_generation',i=i,**x)
 save('unquantized-fp32.json',{'dtype':'FP32','quantization':None,'device_map':devices,'items':items})
 return {'items':items,'device_map':devices}

try:
 event(phase='nf4_start');result=run_nf4();gc.collect();torch.cuda.empty_cache();event(phase='nf4_finished',allocated_mib=torch.cuda.memory_allocated()/2**20)
 save('diagnostic-summary.json',{'nf4':result,'full_precision':'pending'})
 result_fp=run_full_precision();save('diagnostic-summary.json',{'nf4':result,'full_precision':result_fp,'checkpoint_unmodified':True,'optimizer_steps_performed':0})
 event(phase='complete')
except Exception as e:
 import traceback
 save('failure.json',{'error':str(e),'traceback':traceback.format_exc()});raise
