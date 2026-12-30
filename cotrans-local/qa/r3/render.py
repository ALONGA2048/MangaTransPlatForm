"""Rebuild measured tables using the recorded qualitative review."""
import json,statistics
from pathlib import Path
root=Path(__file__).parent
def read(p):return json.loads((root/p).read_text(encoding='utf-8-sig'))
def data(p):return [json.loads(r) for r in (root/p).read_text(encoding='utf-8-sig').splitlines()]
ratings=read('ratings.json')
ref={r['case']:r for r in read('previous/reference.json')}
out=['# 第三輪：按氣泡指定翻譯目標','',
'**決策：不替換正式版。** 新保留題 N7 反轉交件方向。新保留題沒有 Claude 對照，不能據此主張接近 Claude。正式 Docker 和 AWS 程式包沿用第二輪，候選只留在 qa/r3。','',
'[部署回歸和重現方式](REGRESSION.md) · [上一輪原報告](previous/REPORT.md) · [鎖定檔](locked.sha256) · [保留集紀錄](unseen.jsonl) · [開發集紀錄](dev-final.jsonl)','',
'## 測試設計','',
'同一台 CPU、同一個 Hy-MT3 1.8B Q8_0 服務，temperature=0，兩版依組別交錯先後，單次計時。每組共用 OCR 與背景。時間包含本機 HTTP、推論、選擇性重試，不含 OCR、擦字或排版。兩版共用模型快取，數字受順序與主機負載影響，並非穩定吞吐量。','',
'候選對帶有授受、否定、移動或指涉線索的短頁，以整頁為共同背景，逐次只指定一個氣泡。短句缺明確主詞時限制部分人稱字，對授受提供語法提示。背景可以帶前頁摘要和人名對照，不跨使用者記憶。若生成未完成、過長、多行、帶標記或殘留假名，最多再試一次簡短翻譯，不進行整頁二次推論。其他頁沿用原本 JSON。','',
'先凍結 N1–N8 原創題、背景和評閱重點，再用舊題調整，最後鎖定候選和執行程式。每題末欄的評閱重點不送入模型。這是我基於日文原意的人工評閱，未由獨立譯者盲評。0 表示關鍵錯誤，1 表示需修改，2 表示可接受。語意看事實、施受及否定，連貫看跨框指涉、名詞與說話者，口語看人物語氣及自然度，繁中看台灣用詞和正字。各題等權重。','',
'ID 分數是交給排版前的實際位置與非空輸出，檢查每個必譯位置是否被寫入，以及保留位置是否不變。逐框模式由程式綁定索引，模型不生成 ID。JSON 模式另記錄原始回傳鍵。位置正確不代表台詞內容沒有移位。原文保留按逐字相同計，包含刻意保留的 OCR 雜訊。','',
'**預設採用條件**　'+(root/'criteria.txt').read_text(encoding='utf8').splitlines()[1],'']
details=[]
for file,title in [('unseen.jsonl','新保留集'),('dev-final.jsonl','開發集（含上一輪保留題）')]:
    rows=data(file)
    grouped={}
    for r in rows:
        assert r['version'] not in grouped.setdefault(r['name'],{})
        grouped[r['name']][r['version']]=r
    expected={n:s for n,c,s,_ in read('holdout.json')} if file.startswith('unseen') else {x['name']:x['src'] for x in read('dev.json')}
    assert set(grouped)==set(expected)
    out+=['## '+title,'','各欄順序為上一版 → 候選。ID 欄為合格框數／總框數，保留欄為框數。','','|組別|語意|連貫|口語|繁中|秒|ID|保留|評閱|','|---|---|---|---|---|---|---|---|---|']
    for n,g in grouped.items():
        a,b=g['old'],g['new']
        assert a['src']==b['src']==expected[n] and a['context']==b['context']
        size=len(a['src'])
        x,y,note=ratings[n]
        def ids(r):
            assert len(r['out'])==size and all(r['out']) and all(0<=i<size for i in r['writes'])
            return str(len(set(r['writes'])|set(r['kept'])))+'/'+str(size)
        out.append('|'+n+'|'+'|'.join(u+'→'+v for u,v in zip(x,y))+f"|{a['seconds']:.2f}→{b['seconds']:.2f}|{ids(a)}→{ids(b)}|{len(a['kept'])}→{len(b['kept'])}|{note}|")
        c=ref.get(n)
        if c:assert c['src']==a['src']
        details+=['','### '+n,'',a['context'] or '無額外背景。','','|位置|日文|上一版|候選|既有 Claude|','|---|---|---|---|---|']
        for i,s in enumerate(a['src']):
            details.append('|'+str(i)+'|'+'|'.join([s,a['out'][i],b['out'][i],c['out'][i] if c else '—'])+'|')
    out+=['','|版本|語意|連貫|口語|繁中|總秒數|中位秒數|原文保留|請求數|JSON 鍵集合吻合|','|---|---|---|---|---|---|---|---|---|---|']
    for j,v in enumerate(('old','new')):
        values=[g[v] for g in grouped.values()]
        times=[r['seconds'] for r in values]
        calls=[c for r in values for c in r['calls']]
        keys=[c for c in calls if 'returned' in c]
        kept=sum(len(r['kept']) for r in values)
        count=sum(len(r['src']) for r in values)
        scores=[sum(int(ratings[n][j][k]) for n in grouped) for k in range(4)]
        out.append('|'+('上一版' if j==0 else '候選')+'|'+'|'.join(f'{s}/{2*len(values)}' for s in scores)+f'|{sum(times):.2f}|{statistics.median(times):.2f}|{kept}/{count} ({kept/count:.1%})|{len(calls)}|'+(str(sum(set(c['returned'] or [])==set(c['required']) for c in keys))+'/'+str(len(keys)) if keys else '不適用')+'|')
    if file=='unseen.jsonl':
        totals=lambda j:[sum(int(ratings[n][j][k]) for n in grouped) for k in range(4)]
        diffs=[y-x for x,y in zip(totals(0),totals(1))]
        regress=[n for n in grouped if any(ratings[n][0][k]!='0' and ratings[n][1][k]=='0' for k in (0,1))]
        old,new=([r for r in rows if r['version']==v] for v in ('old','new'))
        ratio=sum(r['seconds'] for r in new)/sum(r['seconds'] for r in old)
        assert regress and 'N7' in regress
        out+=['',f'候選分差（語意、連貫、口語、繁中）為 {diffs}。新增關鍵錯誤的組別為 {", ".join(regress)}。耗時比 {ratio:.2f}。即使這次速度較快，也不符合預先鎖定的採用條件。','',
              '保留題 N1 釐清出借人，但改變了問句焦點。N4 修理動作比上一版易懂。N5 套用指定譯名，卻削弱了否認。N7 說明逐框翻譯即使每個位置都回傳，也可能破壞整段對話。']
    out.append('')
out+=['## 前一輪的三道難題','','依同一量表重算舊 A–C（現為開發題），語意 1/6 → 1/6，連貫 1/6 → 1/6。A 減少代詞，但 B 把反問改成肯定句，C 仍無法準確交代借入方向。對錯誤方向優先採用日文施受關係和下一框是否相容作為評分依據。','',
'## 逐框對照','','只有 request 與 class 共 12 框有來源完全相符的 Claude 歷史日誌。沒有 Claude 計時，其餘破折號表示無參考。sample 沿用原頁首框 0.4831 低信心資訊。']+details
(root/'REPORT.md').write_text('\n'.join(out)+'\n',encoding='utf8')
