import json,zipfile,re,hashlib,random,unicodedata,statistics
from pathlib import Path
from collections import defaultdict,Counter
from opencc import OpenCC
from transformers import AutoTokenizer
root=Path('/training');out=root/'data';out.mkdir(exist_ok=True);raw=root/'raw';raw.mkdir(exist_ok=True)
z=zipfile.ZipFile(root/'tatoeba-cmn-ja.zip')
for name in z.namelist():(raw/name).write_bytes(z.read(name))
ja=z.read('Tatoeba.cmn-ja.ja').decode('utf8').splitlines();zh=z.read('Tatoeba.cmn-ja.cmn').decode('utf8').splitlines();assert len(ja)==len(zh)
cc=OpenCC('s2twp');tok=AutoTokenizer.from_pretrained(root/'base-model')
# Preserve the deployment's prompt style. These are independently translated sentence pairs, without invented dialogue context.
instruction='将以下文本翻译为台灣繁體中文，注意只需要输出翻译后的结果，不要额外解释。使用自然简短的漫画对白。不猜测残缺文字，不添加剧情。\n'
ban={'もう食べた？','ううん、まだ。','じゃ、半分こしよう。','今さら逃げろって？','仲間を置いて行けるかよ！','ナツに借りた本、返した？','あれなら昨日ナツに返したよ。','マジで？それはさすがに無理だって。','別に怒ってないけど。','ちょっと待って、話が違うじゃん。','今日はいい天気ですね。','この本を私に貸してください。','私は彼に本を貸しました。'}
def canonical(s):return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if c.isalnum())
banned={canonical(s) for s in ban};seen=set();records=[];reasons=Counter()
for line,(s,t) in enumerate(zip(ja,zh),1):
 s=s.strip();t=t.strip();target=cc.convert(t)
 if not re.search('[ぁ-んァ-ヶ]',s) or not re.search('[一-鿿]',target):reasons['script']+=1;continue
 if not (4<=len(s)<=100 and 3<=len(target)<=140) or len(s)+len(target)>150:reasons['length']+=1;continue
 if re.search(r'https?://|www\.|[�□<>]|歌詞|歌词',s+target):reasons['noise']+=1;continue
 if canonical(s) in banned:reasons['existing_probe']+=1;continue
 if (canonical(s),canonical(target)) in seen:reasons['duplicate']+=1;continue
 messages=[{'role':'user','content':instruction+s},{'role':'assistant','content':target}]
 length=len(tok(tok.apply_chat_template(messages,tokenize=False),add_special_tokens=False)['input_ids'])
 if length>192:reasons['token_length']+=1;continue
 seen.add((canonical(s),canonical(target)))
 records.append({'messages':messages,'metadata':{'source':'OPUS/Tatoeba','release':'v2026-07-08','archive_line':line,'license':'CC-BY-2.0-FR','source_url':'https://object.pouta.csc.fi/OPUS-Tatoeba/v2026-07-08/moses/cmn-ja.txt.zip','japanese':s,'chinese_original':t,'chinese_traditional':target,'normalization':'OpenCC s2twp; not manual Taiwan dialogue editing','token_count':length}})
# Connected components prevent sharing the same normalized source OR target across splits.
parent=list(range(len(records)));first={}
def find(i):
 while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
 return i
def union(a,b):parent[find(a)]=find(b)
for i,r in enumerate(records):
 for key in [('ja',canonical(r['metadata']['japanese'])),('zh',canonical(r['metadata']['chinese_traditional']))]:
  if key in first:union(i,first[key])
  else:first[key]=i
groups=defaultdict(list)
for i,r in enumerate(records):groups[find(i)].append(r)
groups=list(groups.values());random.Random(20261231).shuffle(groups);cursor=0;splits={}
for name,n in [('test',128),('validation',128),('train',1024)]:
 selected=[]
 while len(selected)<n and cursor<len(groups):
  g=groups[cursor];cursor+=1;selected.extend(g[:n-len(selected)])
 assert len(selected)==n,(name,len(selected),len(records));splits[name]=selected
 with (out/(name+'.jsonl')).open('w',encoding='utf8') as f:
  for r in selected:f.write(json.dumps(r,ensure_ascii=False)+'\n')
for a,b in [('train','test'),('train','validation'),('test','validation')]:
 for field in ['japanese','chinese_traditional']:
  assert not {canonical(x['metadata'][field]) for x in splits[a]} & {canonical(x['metadata'][field]) for x in splits[b]}
summary={'raw_pairs':len(ja),'filtered_pairs':len(records),'filters':dict(reasons),'split_counts':{k:len(v) for k,v in splits.items()},'seed':20261231,'tokenizer_max_full_sequence':192,'train_tokens_median':statistics.median(r['metadata']['token_count'] for r in splits['train']),'archive_sha256':hashlib.sha256((root/'tatoeba-cmn-ja.zip').read_bytes()).hexdigest(),'files_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.glob('*.jsonl')}}
(out/'manifest.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
