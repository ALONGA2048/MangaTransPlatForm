import json,re,random,unicodedata,hashlib
from pathlib import Path
r=Path(__file__).resolve().parent;o=r/'teacher-v3';p=o/'source'
def canon(s):return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if c.isalnum())
held=[json.loads(x) for n in ['validation','test'] for x in (r/'data'/f'{n}.jsonl').read_text(encoding='utf8').splitlines()]
ban={canon(x['metadata']['japanese']) for x in held};ban.update(canon(x['source']) for x in json.loads((r/'run-001/before.json').read_text(encoding='utf8'))['probes'])
names={'Alice':'艾莉絲','Betty':'貝蒂','Catherine':'凱瑟琳','Daisy':'黛西','モブ太':'莫布太','モブ衛門':'莫布衛門'}
rows=[];evals=[];seen=set()
for f in sorted(p.glob('*.jsonl')):
 raw=[json.loads(s) for s in f.read_text(encoding='utf-8-sig').splitlines() if s.strip()]
 segments=[];segment=[]
 for line,x in enumerate(raw,1):
  if x['name']=='narration':
   if segment:segments.append(segment);segment=[]
  else:segment.append(dict(line=line,speaker=x['name'],source=x['text'].replace('\n',' ').strip()))
 if segment:segments.append(segment)
 for si,seg in enumerate(segments):
  if len(seg)<3:continue
  for ti,x in enumerate(seg):
   # Both a real previous and next utterance, without crossing a narration/scene boundary.
   if ti==0 or ti==len(seg)-1:continue
   s=x['source'];window=seg[ti-1:ti+2]
   if not 6<=len(s)<=58 or sum(len(a['source']) for a in window)>210:continue
   if canon(s) in ban or canon(s) in seen:continue
   if any(canon(a['source']) in ban for a in window):continue
   if re.search('歌詞|歌词|[♪♫]|セックス|エッチ|勃起|乳首|犯す|レイプ|http|[�□]',str(window)):continue
   # Exclude stage directions, UI options and unintelligible sound-only fragments.
   if not re.search('[ぁ-んァ-ヶ]',s) or re.fullmatch('[あいうえおっぁぃぅぇぉー～…。、！？?！]+',s):continue
   context={'previous_dialogue':[window[0]],'current_speaker':x['speaker'],'next_dialogue':[window[2]]}
   item={'id':f.stem+':'+str(x['line']),'file':f.name,'segment':si,'line':x['line'],'source':s,'speaker':x['speaker'],'context':context,'name_glossary':{k:v for k,v in names.items() if k in s or any(k in a['source'] for a in window)},'explicit_names':[k for k in names if k in s]}
   seen.add(canon(s));(evals if f.stem=='common' else rows).append(item)
random.Random(20261231).shuffle(rows)
# Prioritize explicit names, borrowing/giving direction, negation and temporal cues, without using test labels.
rows.sort(key=lambda x:(-bool(x['explicit_names']),-bool(re.search('借|貸|返|くれ|あげ|もら|私|俺|君|先輩|昨日|明日|まだ|もう|ない|なかった',x['source']))))
selected=rows[:128];assert len(selected)==128,len(rows)
(o/'candidates.json').write_text(json.dumps(selected,ensure_ascii=False,indent=2),encoding='utf8')
(o/'context-probes.json').write_text(json.dumps(evals[:12],ensure_ascii=False,indent=2),encoding='utf8')
(o/'selection.json').write_text(json.dumps({'eligible_train':len(rows),'candidate_count':len(selected),'explicit_name_candidates':sum(bool(x['explicit_names']) for x in selected),'supplemental_context_probes':len(evals[:12]),'split':'common.jsonl reserved; other four routes train; exact original holdout/probe sources excluded anywhere in context','context':'real adjacent dialogue in same contiguous non-narration segment; no splicing','source_sha256':{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in p.iterdir() if f.is_file()}},ensure_ascii=False,indent=2),encoding='utf8')
print((o/'selection.json').read_text(encoding='utf8'))
for x in selected[:6]:print(json.dumps(x,ensure_ascii=False))
