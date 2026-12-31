import json,hashlib,unicodedata,re
from pathlib import Path
from transformers import AutoTokenizer
r=Path('/training');o=r/'dialogue-v2';tok=AutoTokenizer.from_pretrained(r/'base-model')
def canon(s):return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if c.isalnum())
candidates=json.loads((o/'candidates.json').read_text(encoding='utf8'))
targets={int(line.split('\t',1)[0]):line.split('\t',1)[1] for line in (o/'reviewed-targets.tsv').read_text(encoding='utf-8-sig').splitlines() if line.strip()}
held=[json.loads(x) for n in ['validation','test'] for x in (r/'data'/f'{n}.jsonl').read_text(encoding='utf8').splitlines()]
banja={canon(x['metadata']['japanese']) for x in held};banzh={canon(x['messages'][1]['content']) for x in held}
banja.update(canon(x['source']) for x in json.loads((r/'run-001/before.json').read_text(encoding='utf8'))['probes'])
instruction=json.loads((r/'data/train.jsonl').read_text(encoding='utf8').splitlines()[0])['messages'][0]['content'].rsplit('\n',1)[0]+'\n'
rows=[];audit=[]
reasons={3:'narrative register',13:'geography question outside target register',18:'narration about a song, not dialogue',21:'routine textbook statement',35:'formal prose',39:'scriptural formula',40:'source malformed or ambiguous',42:'sports statistic question',50:'historical textbook register',65:'formal textbook register',67:'academic self-description',73:'narrative exposition',75:'occupational textbook statement',77:'abstract discussion topic',84:'technical medical vocabulary',87:'source typo',94:'public sign rather than dialogue',117:'biographical textbook statement',118:'slogan rather than dialogue',137:'source/reference timing ambiguity',154:'unnatural source collocation',173:'abstract music discussion',181:'long product description',190:'sexual topic outside this pilot scope'}
for i,c in enumerate(candidates):
 if i not in targets:
  assert i in reasons,i
  audit.append(dict(candidate_id=i,source=c['ja'],original_target=c['normalized_zh'],decision='reject',reason=reasons[i]));continue
 t=targets[i];assert canon(c['ja']) not in banja and canon(t) not in banzh,(i,c['ja'],t)
 messages=[{'role':'user','content':instruction+c['ja']},{'role':'assistant','content':t}]
 n=len(tok(tok.apply_chat_template(messages,tokenize=False),add_special_tokens=False)['input_ids']);assert n<=192,(i,n)
 metadata={'source':'OPUS/Tatoeba','release':'v2026-07-08','archive_line':c['archive_line'],'candidate_id':i,'source_url':'https://object.pouta.csc.fi/OPUS-Tatoeba/v2026-07-08/moses/cmn-ja.txt.zip','license':'CC-BY-2.0-FR','japanese':c['ja'],'chinese_original':c['original_zh'],'chinese_traditional':t,'normalized_before_review':c['normalized_zh'],'reviewer':'Codex AI bilingual review; not independent human verification','review_criteria':['source and target meaning','negation','tense and aspect','explicit roles and referents','proper nouns and quantities','Taiwan colloquial wording; preserve ambiguity without invented context'],'context_available':False,'token_count':n}
 rows.append({'messages':messages,'metadata':metadata})
 audit.append(dict(candidate_id=i,source=c['ja'],original_target=c['normalized_zh'],final_target=t,decision='accept' if t==c['normalized_zh'] else 'revise',reason='AI bilingual semantic and Taiwan-register review; no human certification'))
assert len(rows)==256,len(rows)
for name,records in [('train.jsonl',rows),('audit.jsonl',audit)]:
 (o/name).write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in records),encoding='utf8')
summary={'source_candidates':len(candidates),'accepted':len(rows),'rejected':len(candidates)-len(rows),'revised_targets':sum(x['decision']=='revise' for x in audit),'exact_preserved_targets':sum(x['decision']=='accept' for x in audit),'direct_question_or_command_count':sum(bool(re.search(r'[？?！!]|くれ|ないで|しろ|なさい',x['metadata']['japanese'])) for x in rows),'max_tokens':max(x['metadata']['token_count'] for x in rows),'same_original_train_source_overlap':len({canon(x['metadata']['japanese']) for x in rows}&{canon(json.loads(x)['metadata']['japanese']) for x in (r/'data/train.jsonl').read_text(encoding='utf8').splitlines()}),'heldout_exact_source_target_overlap':0,'test_reuse':'same previously inspected regression set; not a new blind test','files_sha256':{str(p.relative_to(r)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [o/'train.jsonl',o/'audit.jsonl',r/'data/test.jsonl',r/'data/validation.jsonl']}}
(o/'manifest.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(summary,ensure_ascii=False,indent=2))
