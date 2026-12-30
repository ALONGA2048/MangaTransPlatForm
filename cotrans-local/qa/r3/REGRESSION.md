# 第三輪驗收紀錄

## 可回復版本

- [程式與文件快照](previous/) 保存原始翻譯器、上一版報告、逐框資料、Claude 歷史參考、README 和 AWS 部署文件。[第二輪更新包](previous/hymt-code.tar.gz) 與正式 release 一致。AWS 未部署，無須線上回復。
- 正式翻譯器和 Docker 內掛載檔 SHA-256 均為 7714929c977d0066ede359bc34677c70b203f189fa0adb15d3239444c9bd8c4e。正式更新包 SHA-256 為 4bfa8ac5834ff9be530e5951ea12c4de17dcf6fe61e9e5775597582a11481a5f。verify.py 核對凍結檔案、封包內雜湊、Worker 實際程式與 AWS-HyMT.md。未執行新版打包。
- [凍結題目](holdout.json) 的 SHA-256 為 9a146af71763374c4900bbeb7c3c94111bf969eced2c70ec3d50edba5661b01c。前兩次開發試驗的輸出為 pilot.jsonl、extra.jsonl，不計入正式比較。正式結果只取 locked.sha256 鎖定後的兩份紀錄。保留題先執行，開發集重跑時 AWS 模擬也在使用同一台主機的資源，因此速度僅供觀察。
- 原始評分存於 ratings.json，四位數依序為語意、連貫、口語、繁中。若需由另一人複評，請複製檔案另存；重建報告只須 python qa/r3/render.py。候選沒有自動讀取書架前頁，背景為事先提供的摘要，包含對話場景與指定人名。人稱字限制作用於短句，仍有誤傷其他字詞的風險，因此不直接上線。

## 重跑已公開題目

從 cotrans-local 在 PowerShell 執行。以下不呼叫 Claude。相同題目後續應當作開發題，不再作未知題。測試以隔離模組載入翻譯器，替代宿主框架的基底類別和輸出陣列以記錄寫入。真正的 Docker 流程另驗證保留的正式版。

~~~powershell
python qa/r3/verify.py
docker exec manga-cotrans-local mkdir -p /tmp/r3/previous
docker cp qa/r3/previous/hymt_local.py manga-cotrans-local:/tmp/r3/previous/
foreach ($name in 'holdout.json','dev.json','criteria.txt','locked.sha256','candidate.py','run.py') {
    docker cp "qa/r3/$name" manga-cotrans-local:/tmp/r3/
}
docker exec manga-cotrans-local python /tmp/r3/run.py holdout | Set-Content -Encoding utf8 qa/r3/recheck-holdout.jsonl
docker exec manga-cotrans-local python /tmp/r3/run.py dev | Set-Content -Encoding utf8 qa/r3/recheck-dev.jsonl
~~~

## 功能驗證

- AWS 雙機模擬使用已封存更新包解出的 Web 與 Worker 程式、原有依賴映像、隔離書架與空金鑰。模型使用同一份唯讀 GGUF。原有 Compose 預設只啟動 worker，啟用 profile 後另含內部模型。這輪以本機測試埠代替 EC2 位址，無任何 AWS 部署。
- [AWS 測試紀錄](aws-smoke.log) 驗證選單、登入、未授權拒絕、書名、缺引擎拒絕、真實圖像串流。測試頁 1070 × 1600，從送圖到 PNG 用時 132.03 秒，與開發集重跑有重疊，不代表 EC2 效能。輸出 [aws-sim.png](aws-sim.png) 的 SHA-256 為 064605fbc246794954068cd031dbcd6662af41b82794487920bdde6aebfc43ad，與第二輪模擬結果完全相符。[離線測試](offline.log) 驗證模型中斷後狀態為 false，書名與內頁都回傳 503。
- [封包校驗](verified.log) 顯示正式更新包、內層兩個程式包及維護腳本通過雜湊驗證。第二輪通過的程式留在正式環境。候選未套用至工作台、書架或 AWS，沒有執行付費 Claude 推論。
- [本機瀏覽器測試](local-smoke.log) 使用 Chrome 選 Hy-MT3、填寫前情、上傳 Test_01.jpg、等待 OCR、排版和 [PNG 下載](local.png)，最後重用原圖切換 Claude。共 59.24 秒，輸出 1070 × 1600，2,255,810 bytes，只有一次本地翻譯請求。未送出 Claude 請求。另通過 guards.py 的錯誤 ID、缺字、隔離與重試測試。測試後移除 AWS 模擬容器，原本兩個 Docker 服務持續運行。
