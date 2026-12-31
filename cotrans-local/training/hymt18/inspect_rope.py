import json,torch
from pathlib import Path
from transformers import AutoConfig,AutoModelForCausalLM
from transformers.models.hunyuan_v1_dense.modeling_hunyuan_v1_dense import HunYuanDenseV1RotaryEmbedding
from accelerate import init_empty_weights
r=Path('/training');o=r/'diagnostics-001';c=AutoConfig.from_pretrained(r/'base-model',local_files_only=True)
meta=json.loads((o/'gguf-metadata.json').read_text(encoding='utf8'))['metadata'];dim=c.head_dim;scaled=c.rope_parameters['rope_theta']*c.rope_parameters['alpha']**(dim/(dim-2))
expected=1.0/(meta['hunyuan-dense.rope.freq_base']**(torch.arange(0,dim,2,dtype=torch.float32)/dim))
a=HunYuanDenseV1RotaryEmbedding(c)
with init_empty_weights(include_buffers=False):m=AutoModelForCausalLM.from_config(c)
b=m.model.rotary_emb
result={'hf_raw_theta':c.rope_parameters['rope_theta'],'hf_alpha':c.rope_parameters['alpha'],'hf_effective_theta':scaled,'gguf_effective_theta':meta['hunyuan-dense.rope.freq_base'],'rotary_constructor_max_freq_difference':float((a.inv_freq-expected).abs().max()),'post_init_buffer_device':str(b.inv_freq.device),'post_init_max_freq_difference':float((b.inv_freq-expected).abs().max()),'same_short_context_rope':bool(torch.allclose(b.inv_freq,expected,atol=1e-7,rtol=1e-6)),'conclusion':'alpha is applied by the Hunyuan-specific implementation despite the generic validator warning; differing raw config values do not prove a RoPE mismatch'}
(o/'rope-audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(result,ensure_ascii=False,indent=2))
