import os,time,json,random,math,statistics,traceback
from pathlib import Path
os.environ['TOKENIZERS_PARALLELISM']='false'
import torch
from transformers import AutoTokenizer,AutoModelForCausalLM,BitsAndBytesConfig,set_seed
from peft import LoraConfig,get_peft_model,prepare_model_for_kbit_training
import sacrebleu
root=Path('/training');out=root/os.environ.get('HYMT_RUN_ID','run-003');out.mkdir(exist_ok=True)
if (out/'events.jsonl').exists():raise RuntimeError('Run already exists; set HYMT_RUN_ID to a fresh directory')
set_seed(20261231);torch.set_num_threads(4)
def log(**x):
 x['wall_time']=time.time();print(json.dumps(x,ensure_ascii=False),flush=True)
 with (out/'events.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(x,ensure_ascii=False)+'\n')
def load(name):return [json.loads(x) for x in (root/'data'/name).read_text(encoding='utf8').splitlines()]
tok=AutoTokenizer.from_pretrained(root/'base-model');tok.pad_token=tok.pad_token or tok.eos_token
quant=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float32)
t0=time.monotonic();log(phase='load',torch=torch.__version__,cuda=torch.version.cuda,gpu=torch.cuda.get_device_name(0))
base=AutoModelForCausalLM.from_pretrained(root/'base-model',quantization_config=quant,device_map={'':0},dtype=torch.float32,attn_implementation='eager',local_files_only=True)
base.config.use_cache=False
base=prepare_model_for_kbit_training(base,use_gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':False})
model=get_peft_model(base,LoraConfig(r=8,lora_alpha=16,lora_dropout=0.05,target_modules=['q_proj','v_proj'],task_type='CAUSAL_LM',bias='none'))
params=[p for p in model.parameters() if p.requires_grad];log(phase='loaded',seconds=time.monotonic()-t0,trainable_parameters=sum(p.numel() for p in params),memory_mib=torch.cuda.memory_allocated()/2**20)
train=[json.loads(x) for x in (root/'teacher-v3/train.jsonl').read_text(encoding='utf8').splitlines()];assert len(train)==256;validation=load('validation.jsonl')[:32];test=load('test.jsonl')[:24]
context_eval=[json.loads(x) for x in (root/'teacher-v3/context-eval.jsonl').read_text(encoding='utf8').splitlines()]
def encode(record):
 messages=record['messages'];prefix=tok.apply_chat_template(messages[:1],tokenize=False,add_generation_prompt=True);full=tok.apply_chat_template(messages,tokenize=False)
 assert full.startswith(prefix)
 ids=tok(full,add_special_tokens=False)['input_ids'];n=len(tok(prefix,add_special_tokens=False)['input_ids']);assert len(ids)<=512 and n<len(ids)
 labels=[-100]*n+ids[n:]
 return {'input_ids':torch.tensor([ids],device='cuda'),'attention_mask':torch.ones((1,len(ids)),dtype=torch.long,device='cuda'),'labels':torch.tensor([labels],device='cuda')}
train=[encode(r) for r in train];val=[encode(r) for r in validation]
# Token-weighted held-out loss; identical quantized base and tokenizer, adapter disabled/enabled.
def loss():
 model.eval();model.gradient_checkpointing_disable();total=0.;tokens=0
 with torch.no_grad():
  for batch in val:
   n=int((batch['labels'][:,1:]!=-100).sum());value=float(model(**batch).loss);assert math.isfinite(value);total+=value*n;tokens+=n
 return total/tokens
probes=['もう食べた？','今さら逃げろって？','ナツに借りた本、返した？','別に怒ってないけど。','マジで？それはさすがに無理だって。','ちょっと待って、話が違うじゃん。']
def generate(messages):
 text=tok.apply_chat_template(messages[:1],tokenize=False,add_generation_prompt=True)
 batch=tok(text,add_special_tokens=False,return_tensors='pt').to('cuda');n=batch.input_ids.shape[1]
 with torch.no_grad():result=model.generate(**batch,max_new_tokens=96,do_sample=False,use_cache=True,pad_token_id=tok.pad_token_id)
 return tok.decode(result[0,n:],skip_special_tokens=True).strip()
def evaluate(stage):
 model.eval();model.gradient_checkpointing_disable();t=time.monotonic();nll=loss();items=[]
 for i,r in enumerate(test):
  pred=generate(r['messages']);items.append({'source':r['metadata']['japanese'],'reference':r['messages'][1]['content'],'prediction':pred});log(phase=stage+'_test',i=i)
 prefix='将以下文本翻译为台灣繁體中文，注意只需要输出翻译后的结果，不要额外解释。使用自然简短的漫画对白。不猜测残缺文字，不添加剧情。\n'
 p=[{'source':s,'prediction':generate([{'role':'user','content':prefix+s}])} for s in probes]
 primary_seconds=time.monotonic()-t
 context_started=time.monotonic()
 contextual=[{'id':x['metadata']['id'],'source':x['metadata']['japanese'],'context':x['metadata']['context'],'prediction':generate(x['messages'])} for x in context_eval]
 context_seconds=time.monotonic()-context_started
 score=sacrebleu.corpus_chrf([r['prediction'] for r in items],[[r['reference'] for r in items]]).score
 result={'validation_token_weighted_loss':nll,'test_chrf':score,'test_samples':len(test),'validation_samples':len(val),'test':items,'probes':p,'seconds':primary_seconds,'context_seconds':context_seconds,'context_probes':contextual,'total_seconds':time.monotonic()-t}
 (out/(stage+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');log(phase=stage,loss=nll,chrf=score,seconds=result['seconds']);return result
with model.disable_adapter():before=evaluate('before')
old=json.loads((root/'run-001/before.json').read_text(encoding='utf8'))
assert before['test']==old['test'] and before['probes']==old['probes'],'Baseline changed; comparison would not be exact'
log(phase='baseline_verified_identical')
model.train();model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant':False});model.config.use_cache=False
optim=torch.optim.AdamW(params,lr=2e-5,weight_decay=0.0);optim.zero_grad(set_to_none=True);started=time.monotonic();losses=[]
for i,batch in enumerate(train):
 t=time.monotonic();value=model(**batch).loss
 if not torch.isfinite(value):raise RuntimeError('Non-finite training loss')
 losses.append(float(value.detach()));(value/8).backward()
 if (i+1)%8==0:
  norm=float(torch.nn.utils.clip_grad_norm_(params,1.0));assert math.isfinite(norm)
  optim.step();optim.zero_grad(set_to_none=True);step=(i+1)//8
  model.save_pretrained(out/'adapter')
  log(phase='train',step=step,micro_batches=i+1,mean_loss=statistics.mean(losses[-8:]),grad_norm=norm,elapsed=time.monotonic()-started,peak_mib=torch.cuda.max_memory_allocated()/2**20)
 elif i<3:log(phase='micro',i=i,seconds=time.monotonic()-t,loss=losses[-1])
model.save_pretrained(out/'adapter');tok.save_pretrained(out/'tokenizer');training_seconds=time.monotonic()-started
optim.zero_grad(set_to_none=True);del optim;torch.cuda.empty_cache();after=evaluate('after')
config={'data':'teacher-v3/train.jsonl','initialization':'fresh base, not earlier adapters','method':'QLoRA NF4 double quant; FP32 compute','rank':8,'alpha':16,'dropout':0.05,'target_modules':['q_proj','v_proj'],'learning_rate':2e-5,'micro_batch':1,'gradient_accumulation':8,'epochs':1,'samples':256,'optimizer_steps':32,'max_sequence_length':512,'training_seconds':training_seconds,'peak_gpu_allocated_mib':torch.cuda.max_memory_allocated()/2**20,'before_loss':before['validation_token_weighted_loss'],'after_loss':after['validation_token_weighted_loss'],'before_chrf':before['test_chrf'],'after_chrf':after['test_chrf']}
(out/'summary.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf8');log(phase='complete',**config)
