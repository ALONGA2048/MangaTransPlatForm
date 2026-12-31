import json,torch,time
from pathlib import Path
from transformers import AutoTokenizer,AutoModelForCausalLM,BitsAndBytesConfig
from peft import PeftModel
from safetensors.torch import load_file
r=Path('/training'); a=r/'run-002/adapter'
w=load_file(a/'adapter_model.safetensors')
assert all(torch.isfinite(t).all() for t in w.values())
bnorm=sum(float(t.abs().sum()) for k,t in w.items() if 'lora_B' in k)
assert bnorm>0
torch.set_num_threads(4)
tok=AutoTokenizer.from_pretrained(r/'base-model')
q=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float32)
base=AutoModelForCausalLM.from_pretrained(r/'base-model',quantization_config=q,device_map={'':0},dtype=torch.float32,attn_implementation='eager',local_files_only=True)
model=PeftModel.from_pretrained(base,a).eval()
record=json.loads((r/'data/test.jsonl').read_text(encoding='utf8').splitlines()[0])
prompt=tok.apply_chat_template(record['messages'][:1],tokenize=False,add_generation_prompt=True)
batch=tok(prompt,add_special_tokens=False,return_tensors='pt').to('cuda')
with torch.no_grad(): ids=model.generate(**batch,max_new_tokens=96,do_sample=False,use_cache=True,pad_token_id=tok.eos_token_id)
pred=tok.decode(ids[0,batch.input_ids.shape[1]:],skip_special_tokens=True).strip()
expected=json.loads((r/'run-002/after.json').read_text(encoding='utf8'))['test'][0]['prediction']
result={'all_adapter_tensors_finite':True,'lora_B_l1':bnorm,'tensor_count':len(w),'reload_prediction':pred,'saved_prediction':expected,'matches':pred==expected,'gpu':torch.cuda.get_device_name(0)}
(r/'run-002/verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(result,ensure_ascii=False))

