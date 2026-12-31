import json
from pathlib import Path
r=Path(__file__).resolve().parent;o=r/'run-004-fp16'
steps=[s for s in [0,32,64,128] if (o/f'eval-step-{s:04}.json').exists()]
ev={s:json.loads((o/f'eval-step-{s:04}.json').read_text(encoding='utf8')) for s in steps}
# Fixed regression cases; do not turn exact string matching into semantic correctness.
cases=[('name-borrow','probes',2,'保留ナツ這個人物、向其借書、是否已歸還；譯名漢字仍需角色表'),('quoted-timing','probes',1,'現在才的時間語氣，以及被叫去跑的說話者'),('speaker-body','test',17,'詢問聽者是否覺得說話者胖'),('work-perspective','test',10,'我認為你喜歡工作／對方否認並說討厭'),('takashi-idiom','test',23,'保留タカシ、平時耍帥與在女友面前迷戀的語意'),('bedhead','context_probes',0,'睡醒頭髮翹亂，不是打結或睡相'),('context-contamination','context_probes',1,'說話者去教室前先去洗手間；不得混入前句考生勸告'),('care-direction','context_probes',3,'說話者照顧貓，不是貓照顧說話者')]
rows=[]
for id,group,i,meaning in cases:
 x=ev[0][group][i];rows.append({'check_id':id,'source':x['source'],'expected_meaning':meaning,'predictions':{str(s):ev[s][group][i]['prediction'] for s in steps}})
(o/'semantic-regression-cases.json').write_text(json.dumps({'review_type':'fixed known regression cases for AI qualitative review; no human accuracy score','cases':rows},ensure_ascii=False,indent=2),encoding='utf8')
print('Prepared',len(rows),'semantic regression cases; steps',steps)
