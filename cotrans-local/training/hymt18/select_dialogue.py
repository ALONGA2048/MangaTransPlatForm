import json,re,random,unicodedata,hashlib
from pathlib import Path
from opencc import OpenCC
r=Path('/training'); o=r/'dialogue-v2';o.mkdir(exist_ok=True);cc=OpenCC('s2twp')
def canon(s):return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if c.isalnum())
held=[json.loads(x) for n in ['validation','test'] for x in (r/'data'/f'{n}.jsonl').read_text(encoding='utf8').splitlines()]
bannedja={canon(x['metadata']['japanese']) for x in held};bannedzh={canon(x['messages'][1]['content']) for x in held}
bannedja.update(canon(x['source']) for x in json.loads((r/'run-001/before.json').read_text(encoding='utf8'))['probes'])
sources=(r/'raw/Tatoeba.cmn-ja.ja').read_text(encoding='utf8').splitlines();targets=(r/'raw/Tatoeba.cmn-ja.cmn').read_text(encoding='utf8').splitlines()
rows=[];seenja=set();seenzh=set()
for line,(ja,zh) in enumerate(zip(sources,targets),1):
 ja=ja.strip();zh=zh.strip();target=cc.convert(zh)
 if not 5<=len(ja)<=55 or not 3<=len(target)<=65:continue
 if not re.search('[ぁ-んァ-ヶ]',ja) or not re.search('[一-鿿]',target):continue
 if re.search('https?://|[<>�□]|歌詞|歌词|歌う|歌って|君が代',ja+target):continue
 a=canon(ja);b=canon(target)
 if a in bannedja or b in bannedzh or a in seenja or b in seenzh:continue
 # Casual conversational markers, requests, direct questions and speaker/listener references.
 markers=re.findall(r'君|お前|あんた|あなた|僕|俺|わたし|私|ちょっと|ねえ|どうして|なぜ|なんで|どうした|だろ|じゃん|だよ|だね|だな|のか|なの|かな|だって|くれ|ちゃ[うっ]|てよ|なよ|ないで|ですか|ますか|[？?！!]',ja)
 if not markers:continue
 if len(re.findall('トム|メアリー|ジョン',ja))>0:continue
 seenja.add(a);seenzh.add(b)
 rows.append({'archive_line':line,'ja':ja,'original_zh':zh,'normalized_zh':target,'markers':markers})
random.Random(20261231).shuffle(rows)
selected=rows[:280]
(o/'candidates.json').write_text(json.dumps(selected,ensure_ascii=False,indent=2),encoding='utf8')
(o/'selection.json').write_text(json.dumps({'eligible_candidates':len(rows),'review_candidates':len(selected),'exclusion':'all original validation/test sources and targets; six fixed probes; exact normalized duplicates; no lyric markers','seed':20261231},ensure_ascii=False,indent=2),encoding='utf8')
for i,x in enumerate(selected):print(f"{i}\t{x['ja']}\t{x['normalized_zh']}")
