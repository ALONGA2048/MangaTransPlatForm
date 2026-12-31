import json,random,hashlib,unicodedata,re,statistics
from pathlib import Path
from transformers import AutoTokenizer
from opencc import OpenCC
r=Path('/training');o=r/'teacher-v3';cc=OpenCC('s2twp');tok=AutoTokenizer.from_pretrained(r/'base-model')
def canon(s):return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if c.isalnum())
def readjsonl(p):return [json.loads(s) for s in p.read_text(encoding='utf8').splitlines()]
raw=readjsonl(o/'teacher-raw.jsonl');assert len(raw)==152
repairs={v:{x['id']:x for x in readjsonl(o/f'teacher-repair{suffix}.jsonl')} for v,suffix in [(1,''),(2,'2')]}
reject={
'synthetic-roles:013':'reported-speech marker remains insufficiently preserved after feedback',
'synthetic-roles:005':'generic shipped item narrowed to luggage without sufficient grounding',
'catherine:61':'shape/personality comparison still mistranslated after feedback',
'betty:33':'Japanese address term still untranslated; one repair also loses localized name',
'catherine:117':'who wants to become whose disciple remains insufficiently clear',
'alice:27':'repaired actor error but final wording still outside desired Taiwan register',
'betty:196':'self-description as difficult is still changed into complaining about a situation',
'catherine:107':'adds an unsupported specific second-person beneficiary',
'betty:161':'weird becomes pervert in one repair; later wording remains unnatural',
'daisy:61':'rhetorical reminder remains changed into confirmation of not having said it',
'daisy:14':'chanting/interjection nuance remains unreliable and wording unnatural',
'daisy:12':'not having a part-time job remains changed into not having thoughts about one',
'betty:129':'temporal visibility cue and astronomy term still unreliable across drafts',
'catherine:106':'cats as beneficiaries still become subjects who wish for happiness',
'daisy:104':'roof inference still rendered awkwardly and incompletely',
'betty:32':'address/manufacturer wordplay remains unnatural and inconsistent',
'catherine:60':'Taiwan terminology remains unnatural after feedback',
'alice:154':'fandom misunderstanding context outside this focused pilot',
'alice:155':'fandom commentary outside this focused pilot',
'alice:156':'romantic fandom discussion outside this focused pilot',
'alice:120':'accidental kiss joke outside this focused role-transfer pilot',
'daisy:45':'song-performance wordplay outside this pilot; unreliable rendering',
'betty:229':'source typo makes the intended wording insufficiently reliable',
'daisy:5':'ambiguous abbreviated store name, not enough grounding to localize',
'betty:88':'unexplained coined greeting mistranslated as a normal phrase'}
# Explicitly select the stronger first revision rather than automatically choosing the latest draft.
prefer={id:1 for id in ['alice:74','betty:130','betty:73','catherine:87']}
held=[*readjsonl(r/'data/validation.jsonl'),*readjsonl(r/'data/test.jsonl')]
banja={canon(x['metadata']['japanese']) for x in held};banzh={canon(x['messages'][1]['content']) for x in held}
banja.update(canon(x['source']) for x in json.loads((r/'run-001/before.json').read_text(encoding='utf8'))['probes'])
context_eval=json.loads((o/'context-probes.json').read_text(encoding='utf8'));contextban={canon(x['source']) for x in context_eval}
legacy=readjsonl(r/'data/train.jsonl')[0]['messages'][0]['content'].rsplit('\n',1)[0]+'\n'

def context_prompt(c):
 ctx={'background':'固定譯名：'+'、'.join(k+'＝'+v for k,v in c['name_glossary'].items()),'previous_dialogue':c['context']['previous_dialogue'],'next_dialogue':c['context']['next_dialogue'],'current_speaker':c['speaker']}
 return '將日文翻成自然、忠實的台灣繁體中文漫畫對白。只輸出本框譯文，不添加劇情。\n參考情境：'+json.dumps(ctx,ensure_ascii=False)+'\n本框日文：'+c['source']

def tokens(messages):return len(tok(tok.apply_chat_template(messages,tokenize=False),add_special_tokens=False)['input_ids'])
accepted=[];audit=[]
for x in raw:
 c=x['source_record'];id=x['id'];version=prefer.get(id,2 if id in repairs[2] else 0)
 chosen=x if version==0 else repairs[version][id];t=cc.convert(chosen['candidate_target']).strip();reason=reject.get(id)
 texts=[c['source']]+[a['source'] for k in ['previous_dialogue','next_dialogue'] for a in c['context'][k]]
 if not reason and any(canon(s) in banja|contextban for s in texts):reason='held-out source appears in input/context'
 if not reason and canon(t) in banzh:reason='held-out exact target collision'
 if not reason and (re.search('[ぁ-んァ-ヶ]|```|[{}]|先輩|駄目',t) or chosen.get('finish_reason','stop')!='stop'):reason='final form or completion check failed'
 if not reason and any(c['name_glossary'][name] not in t for name in c['explicit_names']):reason='explicit required name missing in chosen final draft'
 record={'id':id,'source':c['source'],'context':c['context'],'raw_target':x['candidate_target'],'revision_1':repairs[1].get(id,{}).get('candidate_target'),'revision_2':repairs[2].get(id,{}).get('candidate_target'),'chosen_revision':version,'final_target':None if reason else t,'decision':'reject' if reason else 'accept','reason':reason or 'AI semantic review: explicit names, roles/direction, temporal cues, negation, completeness and Taiwan wording checked; no human certification','reviewer':'Codex AI, distinct from 7B generation; not blind and not independent human judgment'}
 audit.append(record)
 if reason:continue
 meta={'id':id,'source':'matsuvr/characterconversationdataset' if not id.startswith('synthetic-') else 'Codex-authored coherent synthetic role-transfer scene','license':'Apache-2.0' if not id.startswith('synthetic-') else 'assistant-authored synthetic text','source_revision':json.loads((o/'source-revision.json').read_text(encoding='utf-8-sig'))['revision'] if not id.startswith('synthetic-') else None,'file':c['file'],'line':c['line'],'japanese':c['source'],'context':c['context'],'name_glossary':c['name_glossary'],'teacher_model':'Hy-MT3-7B-Q4_K_M.gguf','teacher_revision_round':version,'teacher_raw_target':chosen['candidate_target'],'translation_corrected':t,'normalization':'OpenCC s2twp only; semantic revisions were regenerated by local 7B after explicit AI feedback','quality_review':'Codex AI bilingual review, no human certification'}
 accepted.append((c,t,meta))
rows=[];plain_count=0
for c,t,m in accepted:
 messages=[{'role':'user','content':context_prompt(c)},{'role':'assistant','content':t}]
 n=tokens(messages);assert n<=512,(m['id'],n)
 rows.append({'messages':messages,'metadata':dict(m,variant='contextual',token_count=n)})
 # Only self-contained explicit-name utterances, including synthetic role cases, get a single-sentence version.
 if c['explicit_names']:
  messages=[{'role':'user','content':legacy+c['source']},{'role':'assistant','content':t}]
  n=tokens(messages);assert n<=512
  rows.append({'messages':messages,'metadata':dict(m,variant='standalone-explicit-name',token_count=n)});plain_count+=1
assert len(rows)<256,len(rows)
replay=readjsonl(r/'dialogue-v2/train.jsonl');random.Random(20261231).shuffle(replay);replayed=0
new_sources={canon(c['source']) for c,_,_ in accepted}
for x in replay:
 if len(rows)>=256:break
 if canon(x['metadata']['japanese']) in new_sources|contextban:continue
 x['metadata']=dict(x['metadata'],variant='reviewed-v2-replay');rows.append(x);replayed+=1
assert len(rows)==256
random.Random(20261231).shuffle(rows)
context_rows=[]
for c in context_eval:
 context_rows.append({'messages':[{'role':'user','content':context_prompt(c)}],'metadata':{'id':c['id'],'japanese':c['source'],'context':c['context'],'name_glossary':c['name_glossary'],'purpose':'supplemental qualitative context regression; no human reference/accuracy score'}})
for name,items in [('train.jsonl',rows),('quality-audit.jsonl',audit),('context-eval.jsonl',context_rows)]:
 (o/name).write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in items),encoding='utf8')
summary={'teacher_candidates':len(raw),'corpus_candidates':128,'synthetic_candidates':24,'accepted_unique_teacher_sentences':len(accepted),'rejected_teacher_sentences':len(raw)-len(accepted),'accepted_corpus_sentences':sum(not c['id'].startswith('synthetic-') for c,_,_ in accepted),'accepted_synthetic_sentences':sum(c['id'].startswith('synthetic-') for c,_,_ in accepted),'contextual_training_rows':len(accepted),'standalone_explicit_name_rows':plain_count,'v2_replay_rows':replayed,'total_training_rows':len(rows),'distinct_training_sources':len({canon(x['metadata']['japanese']) for x in rows}),'supplemental_context_eval':len(context_rows),'max_full_tokens':max(x['metadata']['token_count'] for x in rows),'median_full_tokens':statistics.median(x['metadata']['token_count'] for x in rows),'original_heldout_exact_collisions':0,'selected_teacher_revision_counts':{str(v):sum(m['teacher_revision_round']==v for _,_,m in accepted) for v in [0,1,2]},'files_sha256':{str(p.relative_to(r)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [o/'train.jsonl',o/'quality-audit.jsonl',o/'context-eval.jsonl',r/'data/test.jsonl',r/'data/validation.jsonl']}}
(o/'manifest.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(summary,ensure_ascii=False,indent=2))
