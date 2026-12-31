import json,hashlib
from pathlib import Path
r=Path(__file__).resolve().parent;o=r/'fp16-v4'
rows=[json.loads(s) for s in (r/'teacher-v3/train.jsonl').read_text(encoding='utf8').splitlines()]
facts={
'001':['傘是向米歐借入，不是借給米歐','傘不是雷恩的'],
'002':['已交給優衣','尚未交給凱伊'],
'003':['說話者把筆記本借出給亞紀','保留反過來的糾正語氣'],
'004':['鑰匙由雷恩交給說話者暫管','說話者正要送交米歐'],
'006':['哈魯尚未回去','哈魯正在等亞紀'],
'007':['已回覆米歐','尚未收到雷恩的聯絡'],
'008':['道歉者是優衣','凱伊沒有說任何話'],
'009':['說話者支付哈魯那份','亞紀那份由亞紀本人支付'],
'012':['哈魯叫的是說話者','哈魯叫的不是亞紀'],
'014':['撿到的人是優衣','交付的人是哈魯','收件人是凱伊'],
'015':['提出邀請的是哈魯','拒絕的是亞紀'],
'016':['已給雷恩看','有人要求不要給米歐看','不得把米歐自行指定為下令者'],
'019':['禮物由米歐送給雷恩','不是說話者送的'],
'020':['生氣的是優衣，不是凱伊','保留詢問是否沒聽到'],
'021':['說話者去接哈魯','亞紀在這裡等'],
'023':['先打電話的是凱伊，受話者優衣','優衣只回電']}
san=[]
for key,meanings in facts.items():
 id='synthetic-roles:'+key;rec=next(x for x in rows if x['metadata'].get('id')==id and x['metadata']['variant']=='contextual');rec=json.loads(json.dumps(rec));rec['metadata']['sanity_expected_facts']=meanings;san.append(rec)
assert len(san)==16 and len(rows)==256
for name,items in [('sanity16.jsonl',san),('fixed-train256.jsonl',rows)]:
 (o/name).write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in items),encoding='utf8')
plan={'sanity_unique_sources':16,'sanity_data':'fp16-v4/sanity16.jsonl','main_data':'fp16-v4/fixed-train256.jsonl','sanity_checks_at_steps':[0,16,32,64],'gate_requirements':{'all_16_core_semantic_fact_sets_pass_AI_review':True,'all_explicit_names_preserved':True,'zero_borrow_lend_or_sender_recipient_inversions':True,'fixed_set_loss_reduction_at_least':0.20,'all_gradients_and_updates_finite':True},'gate_note':'Preregistered small-set fit check, not independent translation accuracy. Do not relax the gate after viewing results. If unmet by step64, stop without main training.','initialization':'sanity and main each start from fresh original FP16 base + fresh r8 LoRA; no warm-start across stages','fixed_hyperparameters':{'rank':8,'alpha':16,'dropout':0.05,'targets':['q_proj','v_proj'],'learning_rate':0.00002,'micro_batch':1,'gradient_accumulation':8,'clip_norm':1,'constant_lr':True,'max_full_tokens':512,'loss_scaling':'GradScaler init256; count actual optimizer updates'},'main_checkpoints':[0,32,64,128],'primary_eval':'unchanged original 24 test +6 probes; corrected-mask NLL on unchanged 32 validation; supplemental original10 context cases','files_sha256':{p.relative_to(r).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in [o/'sanity16.jsonl',o/'fixed-train256.jsonl',r/'data/test.jsonl',r/'data/validation.jsonl',r/'teacher-v3/context-eval.jsonl']}}
(o/'preregistered-plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(plan,ensure_ascii=False,indent=2))
