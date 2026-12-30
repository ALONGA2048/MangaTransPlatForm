"""Export disclosed original cases for review only."""
import json,csv
from pathlib import Path
q=Path(__file__).parent
cases=json.loads((q/'holdout.json').read_text(encoding='utf-8-sig'))
rows=[json.loads(s) for s in (q/'test.jsonl').read_text(encoding='utf-8-sig').splitlines()]
data={(r['name'],r['version']):r for r in rows}
tags=['時序與反轉','交通工具與讓步','雙重否定與人稱','視角與省略','人名與付款方向','假設與數量']
with (q/'review-18.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f)
    w.writerow(['題號','框 ID','資料用途','背景與譯名','原文','第二輪','相鄰語境','核對類型','全段核對重點','說話者','對象','人工定稿','複核者','狀態'])
    for (name,bg,src,rubric),tag in zip(cases,tags,strict=True):
        for i,s in enumerate(src):
            w.writerow([name,i,'公開開發題',bg,s,data[name,'second']['out'][i],data[name,'adjacent']['out'][i],tag,rubric,'','','','','待校訂'])
with (q/'review-18.csv').open(encoding='utf-8-sig') as f:
    items=list(csv.DictReader(f))
    assert len(items)==len({(i['題號'],i['框 ID']) for i in items})==18
    assert all(not i['人工定稿'] and not i['複核者'] for i in items)
