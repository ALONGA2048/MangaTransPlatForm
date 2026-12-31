import json,time,math,hashlib
from pathlib import Path
import torch
from transformers import AutoModelForCausalLM,AutoTokenizer
from peft import PeftModel
r=Path('/training');o=r/'diagnostics-001';torch.set_num_threads(4);tok=AutoTokenizer.from_pretrained(r/'base-model')
records=[json.loads(s) for s in (r/'teacher-v3/train.jsonl').read_text(encoding='utf8').splitlines()]
legacy=json.loads((r/'data/train.jsonl').read_text(encoding='utf8').splitlines()[0])['messages'][0]['content'].rsplit('\n',1)[0]+'\n'
probes=json.loads((r/'run-001/before.json').read_text(encoding='utf8'))['probes']
def log(**x):print(json.dumps(x,ensure_ascii=False),flush=True)
def generate(model,source):
 p=tok.apply_chat_template([{'role':'user','content':legacy+source}],tokenize=False,add_generation_prompt=True);b=tok(p,add_special_tokens=False,return_tensors='pt').to('cuda')
 t=time.monotonic()
 with torch.inference_mode():ids=model.generate(**b,max_new_tokens=96,do_sample=False,use_cache=True,pad_token_id=tok.pad_token_id)
 return tok.decode(ids[0,b.input_ids.shape[1]:],skip_special_tokens=True).strip(),time.monotonic()-t
try:
 base=AutoModelForCausalLM.from_pretrained(r/'base-model',dtype=torch.float16,device_map={'':0},attn_implementation='eager',local_files_only=True)
 base.requires_grad_(False)
 model=PeftModel.from_pretrained(base,r/'run-003/adapter',is_trainable=True).eval()
 assert all(not p.requires_grad for name,p in model.named_parameters() if '.lora_' not in name)
 items=[]
 for i,x in enumerate(probes):
  with model.disable_adapter():off,toff=generate(model,x['source'])
  on,ton=generate(model,x['source']);item={'source':x['source'],'base':off,'adapter':on,'base_seconds':toff,'adapter_seconds':ton};items.append(item);log(phase='fp16_probe',i=i,**item)
 result={'dtype':'FP16 base, FP32 LoRA','quantization':None,'gpu':torch.cuda.get_device_name(0),'probes':items}
 (o/'fp16-compatibility.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
 # Longest current training example, backward only. Check existing adapter with original weights.
 rec=max(records,key=lambda x:x['metadata']['token_count']);msgs=rec['messages'];pre=tok.apply_chat_template(msgs[:1],tokenize=False,add_generation_prompt=True);full=tok.apply_chat_template(msgs,tokenize=False);prefix=tok(pre,add_special_tokens=False)['input_ids'];ids=tok(full,add_special_tokens=False)['input_ids'];assert ids[:len(prefix)]==prefix
 labels=[-100]*len(prefix)+ids[len(prefix):]
 # Correct the confirmed SFT issue: retain assistant EOS, mask later template terminator.
 eos_index=next(i for i in range(len(prefix),len(ids)) if ids[i]==tok.eos_token_id)
 labels[eos_index+1:]=[-100]*(len(labels)-eos_index-1)
 b={'input_ids':torch.tensor([ids],device='cuda'),'attention_mask':torch.ones((1,len(ids)),dtype=torch.long,device='cuda'),'labels':torch.tensor([labels],device='cuda')}
 model.train();model.config.use_cache=False;model.enable_input_require_grads();model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant':False});model.zero_grad(set_to_none=True);torch.cuda.reset_peak_memory_stats();t=time.monotonic();loss=model(**b).loss;loss.backward();torch.cuda.synchronize();seconds=time.monotonic()-t
 grads=[p.grad for p in model.parameters() if p.requires_grad]
 result.update({'backward_probe':{'tokens':len(ids),'source_id':rec['metadata'].get('id',rec['metadata'].get('candidate_id')),'loss':float(loss.detach()),'loss_finite':bool(torch.isfinite(loss)),'gradient_tensors':len(grads),'finite_gradient_tensors':sum(g is not None and bool(torch.isfinite(g).all()) for g in grads),'nonzero_gradient_tensors':sum(g is not None and bool((g!=0).any()) for g in grads),'seconds':seconds,'peak_gpu_allocated_mib':torch.cuda.max_memory_allocated()/2**20,'optimizer_steps_performed':0,'post_eos_labels_masked':True}})
 model.zero_grad(set_to_none=True)
 (o/'fp16-compatibility.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');log(phase='fp16_complete',backward_probe=result['backward_probe'])
except Exception as e:
 import traceback
 (o/'fp16-failure.json').write_text(json.dumps({'error':str(e),'traceback':traceback.format_exc()},ensure_ascii=False,indent=2),encoding='utf8');raise
