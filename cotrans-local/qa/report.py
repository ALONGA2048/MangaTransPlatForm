"""Render the manually reviewed scores alongside frozen measured output."""
import json, statistics
from pathlib import Path
root=Path(__file__).parent
def read(name):
    return [json.loads(x) for x in (root/name).read_text(encoding='utf-8-sig').splitlines()]
old=read('base-final.jsonl')
new=read('opt-final.jsonl')
ref={x['case']:x for x in json.loads((root/'reference.json').read_text(encoding='utf8'))}
reviews=[
('請求','2122','2222','第二句減少重複，Claude 的「要活下去」更像懇求。'),
('教室','0112','1112','雞不再譯成鴨。兩版仍照字面處理錯字「代望」「同盟生」，角色語尾與 Claude 有落差，Claude 的補字也未必可信。'),
('省略主詞','2222','2222','鑰匙留在桌上的資訊正確，未擅自指定所有者。'),
('反問','1112','0112','新版增添「你」，可能反轉被要求逃走的人。兩版的反問都拗口。'),
('敬語','2112','2222','從生硬的「馬上帶來」變成「我馬上拿來」，保留請求與敬稱。'),
('指涉','1112','1112','由依譯名一致，但過去已還傘的語意不夠明確。'),
('擬聲','1112','2222','直接以聲音呈現，前兩框來自明確規則，非模型泛化。'),
('OCR 雜訊','0111','2222','評估是否保留破損片段、正確翻譯可讀話數。原文保留算安全處理，不算已翻譯。'),
('Test_01','1112','1112','修復章名及假日期，但「大口喝上上等的酒」和家庭段落仍生硬。低信心小字保留。'),
('分享食物','2122','2122','理解平分，「已吃啦」不符合一般台灣對話。'),
('敬語與反問','1112','1112','請坐及反問可辨。「先生」可能指老師，需人物設定。'),
('信與音效','1112','2112','人物一致，首句不自然。殘缺的最後一句改成保留。'),
('保留 A','0102','0102','兩版都補出「我」「你」，迎接對象與留在圖書室的人不連貫。'),
('保留 B','1112','1112','客人稱呼生硬，反問變成詢問現場還有誰。'),
('保留 C','0102','0102','兩版都把向夏借書譯成借給夏，與下一框矛盾。新版保留殘缺字。')]
assert len(old)==len(new)==len(reviews)
lines=['# Hy-MT3 Q8_0 漫畫翻譯驗收','',
'## 方法與限制','',
'同一份 OCR 按原順序分頁，在本機 CPU 以同一個 llama.cpp 服務依序執行基準、優化各一次。計時從呼叫翻譯器到回傳，含驗證與等待，不含 OCR、修補、排版。快取、啟動與其他程序負載未控制，尤其擬聲規則會減少送給模型的文字，不能推論穩定加速。兩版未訓練權重。','',
'前兩組由既有 ClaudeTranslator 日誌核對每個來源字串與編號，記錄沒有可分離的 Claude 推論時間。其餘不冒充 Claude。Test_01 用已存的 11 框日文，同時為新版重播日誌中的首框低信心標記（0.4831）。其餘為原創。前 12 組在開發階段看過，包括加入詞彙與規則的案例。最後 A–C 共 10 框在凍結版本後才執行，未用於下一輪調整。','',
'我按每組的完整輸出人工評閱，沒有第二位盲評者。每項 0 表示關鍵錯誤，1 表示可理解但需修改，2 表示本項可接受。語意看施受、事實與否定，口語看台詞自然度與語氣，連貫看跨框指涉和專名，繁中看正字及台灣慣用寫法。OCR 明顯破損時保留原文視為克制，排除於正字要求。分數均為基準→優化，秒數同順序。ID 指介面回傳位置與個數，包含刻意保留的原文，不是語意正確率。','',
'|情境|語意|口語|連貫|繁中|ID 兩版皆通過|秒|評語|','|---|---|---|---|---|---|---|---|']
details=[]
for a,b,(label,x,y,note) in zip(old,new,reviews):
    assert a['case']==b['case'] and a['src']==b['src']
    c=ref.get(a['case'])
    if c: assert c['src']==a['src']
    n=len(a['src'])
    assert len(a['out'])==len(b['out'])==n and all(a['out']+b['out'])
    lines.append('|'+label+'|'+'|'.join(u+'→'+v for u,v in zip(x,y))+f"|{n}/{n}|{a['seconds']:.2f}→{b['seconds']:.2f}|{note}|")
    details+=['','### '+label,'','|位置|OCR|基準|優化|既有 Claude|','|---|---|---|---|---|']
    for i,s in enumerate(a['src']):
        details.append('|'+str(i)+'|'+'|'.join([s,a['out'][i],b['out'][i],c['out'][i] if c else '—'])+'|')
for group,rows in [('全部',reviews),('新保留題',reviews[-3:])]:
    lines+=['',group+'各項總分依序為 '+ '、'.join('→'.join(str(sum(int(r[j][i]) for r in rows)) for j in (1,2)) for i in range(4))+'，每項滿分 '+str(len(rows)*2)+'。']
for name,data in [('基準',old),('優化',new)]:
    times=[r['seconds'] for r in data]
    count=sum(len(r['src']) for r in data)
    kept=sum(s==t for r in data for s,t in zip(r['src'],r['out']))
    lines+=['',f'{name}共 {count} 框，保留同字串 {kept} 框。總時間 {sum(times):.2f} 秒，中位數 {statistics.median(times):.2f} 秒。']
lines+=['','## 端到端測試和重現方式','',
'基準資料為 base-final.jsonl，優化資料為 opt-final.jsonl。其他 jsonl 是調整中的版本，不納入統計。最後另加了混合漢字及平假名的單框重試。上述 15 組沒有輸出會觸發這條規則，未把重試後的端到端時間混進基準。加入前情的整頁實測則曾讓模型照抄章名，重試後 AWS 模擬輸出「127話終末之夜」，低信心小字保留。這也是提示詞有時會降低品質的例子。','',
'Chrome 隔離書架測試以空金鑰確認切回 Claude 時會要求設定，未執行付費推論。驗證原頁和翻譯頁共用新建系列 ID，各一頁，讀回譯圖為 2,249,554 bytes。這次瀏覽器測試在新增混合假名重試之前。最終版本另以實際 Docker 呼叫測試相同前情，並跑完整雙機模擬。','',
'雙機模擬在同一台 Windows Docker Desktop 內，使用產生的服務程式、既有相依套件映像與測試埠，隔離帳號，未使用真實 Claude 金鑰。worker 限 2 CPU 和 4 GiB，模型限 2 CPU 和 2800 MiB。兩者 CPU 上限並非整台主機共用 2 vCPU。模型雜湊驗證、internal 網路、無發布埠、停用時隱藏選項、登入前 401、缺 token 401、未知書名引擎 400、缺引擎 422、實際書名翻譯、OCR、LaMa、排版、串流 PNG 皆通過。單頁耗時 87.12 秒，1070×1600，2,256,225 bytes。停止模型後健康狀態為 false，書名和內頁皆回 503。沒有 EC2 實測，也沒執行真實更新與回復。','',
'在 cotrans-local 執行以下 PowerShell 可重跑同一組來源。僅使用本機推論。保留原始評分記錄，新輸出另存；不同執行的措辭與時間可能變動。','',
'~~~powershell','docker cp qa/bench.py manga-cotrans-local:/tmp/bench.py','docker cp qa/baseline.py manga-cotrans-local:/tmp/baseline.py','docker cp Test_01.HyMT.json manga-cotrans-local:/tmp/Test_01.HyMT.json','docker exec manga-cotrans-local python /tmp/bench.py baseline | Set-Content -Encoding utf8 qa/recheck-base.jsonl','docker exec manga-cotrans-local python /tmp/bench.py optimized | Set-Content -Encoding utf8 qa/recheck-opt.jsonl','Get-Content -Raw -Encoding utf8 qa/guards.py | docker exec -i manga-cotrans-local python -','~~~',
'','## 逐框記錄']+details
(root/'REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
