import json,hashlib
from pathlib import Path
q=Path(__file__).parent
def read(n): return (q/n).read_text(encoding='utf-8-sig')
for f in ['frozen.sha256','code.sha256','selection.sha256']:
    for line in read(f).splitlines():
        h,n=line.split('  ')
        assert hashlib.sha256((q/n).read_bytes()).hexdigest()==h
selected=read('selected.txt').strip()
labels={'second':'第二輪 JSON','native':'原生短提示','adjacent':'相鄰語境'}
details=[]
ref=json.loads((q.parent/'reference.json').read_text(encoding='utf8'))[0]
out=['# 第四輪短提示驗收','','**保留第二輪，停止提示詞迭代。** 開發集的銜接提升沒有延續到新題。單次 1.26 秒的時間差不足以抵銷語意錯誤。未替換正式程式、重打 AWS 包或部署。','','[18 框校訂表](review-18.csv) · [程式](short.py) · [保留題](holdout.json) · [評分條件](criteria.txt)','',
'[後續選項與成本估算](NEXT.md) · [開發集逐次紀錄](development.jsonl) · [保留集逐次紀錄](test.jsonl) · [凍結條件](criteria.txt) · [正式包驗證](unchanged.log)', '','[官方 Hy-MT3 1.8B 模型卡](https://huggingface.co/tencent/Hy-MT3-1.8B) 的 Default Translation、Terminology 與 Structured Data 2 是本輪兩個候選的提示來源。原生版只給待譯句和可選術語；相鄰版另給上、下各一框的日文及可選背景。兩版都逐句處理，程式保留原索引，沒有追加自檢推論。第二輪基準保留原有整頁 JSON 與規則。','','三組均使用同一個 CPU 上的 Hy-MT3 1.8B Q8_0，固定 temperature=0，未採用模型卡的隨機取樣建議。計時含本地 HTTP 和翻譯器處理，不含 OCR、修補與排版。各題輪換先後，只執行一次，快取與機器負載可能影響延遲。','',read('criteria.txt').strip(),'','評分是我依日文原意逐組評閱，沒有獨立盲評。分數順序為語意、連貫、口語、繁中。ID 以記錄的寫入位置及未動的雜訊框檢查，非空且完整才計入。保留率依原文完全相同計算。逐句模式並不由模型產生 ID。只有開發題 request 有完全相符的既有 Claude 紀錄，沒有計時或新題 Claude 對照。']
for dev in (True,False):
    variants=['second','native','adjacent'] if dev else ['second',selected]
    scores=json.loads(read('dev-ratings.json' if dev else 'test-ratings.json'))
    rows=[json.loads(s) for s in read('development.jsonl' if dev else 'test.jsonl').splitlines()]
    cases=json.loads(read('dev.json' if dev else 'holdout.json'))
    assert len(rows)==len(variants)*len(cases)
    out+=['','## '+('開發集' if dev else '新保留集'),'','表格各組依序為 '+ ' → '.join(labels[v] for v in variants)+'。','','|題目|語意|連貫|口語|繁中|秒|ID 完整|保留框|評閱|','|---|---|---|---|---|---|---|---|---|']
    for name,notes,src,*key in cases:
        g={r['version']:r for r in rows if r['name']==name}
        assert all(g[v]['src']==src and g[v]['context']==notes and len(g[v]['out'])==len(src) and set(g[v]['writes']+g[v]['kept'])==set(range(len(src))) for v in variants)
        *marks,note=scores[name]
        assert len(marks)==len(variants)
        fields=['→'.join(t) for t in zip(*marks)]+['→'.join(f"{g[v]['seconds']:.2f}" for v in variants),f'均 {len(src)}/{len(src)}','→'.join(str(len(g[v]['kept'])) for v in variants)]
        out.append('|'+name+'|'+'|'.join(fields)+'|'+note+'|')
        show=name=='request'
        if show: assert src==ref['src']
        details+=['','### '+name,'',notes+' '.join(key),'','|位置|原文|'+'|'.join(labels[v] for v in variants)+('|Claude 歷史參考' if show else '')+'|','|'+'---|'*(2+len(variants)+show)]
        for i,s in enumerate(src):
            details.append(f'|{i}|{s}|'+'|'.join(g[v]['out'][i].replace('\n',' / ') for v in variants)+('|'+ref['out'][i] if show else '')+'|')
    out+=['','|版本|語意|連貫|口語|繁中|ID|原文保留|請求|總秒數|','|---|---|---|---|---|---|---|---|---|']
    totals=[]
    for j,v in enumerate(variants):
        data=[r for r in rows if r['version']==v]
        score=[sum(int(m[j][k]) for m in scores.values()) for k in range(4)]
        n=sum(len(r['src']) for r in data)
        kept=sum(len(r['kept']) for r in data)
        seconds=sum(r['seconds'] for r in data)
        totals.append(score+[kept,seconds])
        out.append('|'+labels[v]+'|'+'|'.join(f'{s}/{len(cases)*2}' for s in score)+f"|{n}/{n}|{kept}/{n} ({kept/n:.1%})|{sum(len(r['calls']) for r in data)}|{seconds:.2f}|")
    if dev:
        best=max([1,2],key=lambda j:(sum(totals[j][:2]),totals[j][2],-totals[j][-1]))
        assert variants[best]==selected
        out+=['','進入一次性保留測試的版本為「'+labels[selected]+'」。']
    else:
        a,b=totals
        errors=[name for name,(x,y,_) in scores.items() if any(x[i]!='0' and y[i]=='0' for i in (0,1))]
        passed=all(b[i]>=a[i]+(2 if i<2 else 0) for i in range(4)) and not errors and b[4]<=a[4] and b[5]<=a[5]*1.5
        out+=['',f'採用門檻：{"通過" if passed else "未通過"}。新增關鍵錯誤：{", ".join(errors) or "無"}。候選耗時為基準的 {b[-1]/a[-1]:.2f} 倍。']
(q/'REPORT.md').write_text('\n'.join(out+['','## 逐框對照']+details)+'\n',encoding='utf8')
