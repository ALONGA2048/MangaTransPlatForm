# GTX 1070 本機部署

入口：http://210.240.160.152:5003 （本機亦可用 http://localhost:5003）。
帳號 admin；初始密碼見 runtime/initial-admin.txt，請勿提交或分享該檔。

啟動：`./cotrans-local/Start-IP.ps1`
狀態：`docker compose -f cotrans-local/compose.ip.yaml ps`
日誌：`docker compose -f cotrans-local/compose.ip.yaml logs --tail 60`
停止：`docker compose -f cotrans-local/compose.ip.yaml stop`

採用官方 Hy-MT3 1.8B Q8_0（已驗證 SHA256），4096 token 上下文，單一推論工作。
模型：https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF
GTX 1070 為 Pascal，8GB VRAM，主機驅動 560.94。
目前使用自建 CUDA 12.6.2 / llama.cpp 2bbde6cd1 / sm_61 GPU 映像，-ngl 99。
GPU 已實測成功，三句生成速度約 41–51 tokens/s，完整合成圖流程 20.67 秒。
建置明確指定 CMAKE_CUDA_ARCHITECTURES=61-real、GGML_CUDA_FORCE_MMQ=ON、GGML_CUDA_NO_VMM=ON。
停用 FlashAttention 與 CUDA graphs，保留 Pascal 相容配置。
不需要升級 Windows 驅動，也不需要在 Windows 安裝 CUDA Toolkit。
建置首次約需二十多分鐘；後續啟動使用既有映像。
GPU 報告與重建方式見 gpu/REPORT.md。
OCR / 偵測 / 修補沿用原始 Cotrans CPU 流程；首次使用會下載缺少的權重。
Docker 可用 RAM 約 16GB，worker 上限 7GB，翻譯服務上限 4GB。
只有網頁發布 TCP 5003；worker 與模型服務限 Docker 網路內存取。

Windows 防火牆需以管理員 PowerShell 執行：
`./cotrans-local/Open-WebFirewall.ps1`
本次嘗試被 Windows 拒絕，尚未自動完成防火牆放行。
校園／上游防火牆亦可能阻擋，主機自測成功不代表網際網路端到端已驗證。
目前為 HTTP，若開放網際網路長期使用，應加上 HTTPS 代理。

restored/ 由 release/hymt-code.tar.gz 還原，包含原專案網頁與後端程式。
本次修改 restored/workbench/server/web.py 允許固定主機 IP、本機及 Tailscale Origin；
restored/workbench/server/desk/home.html 預設選用 hymt。
模型、token、密碼、還原內容及資料均未加入版本管理。

首次 CPU 驗收：登入 HTTP 200；合成圖完整流程 29.4 秒。後續 GPU 驗收 20.67 秒，33/33 層載入 GPU，詳見 gpu/REPORT.md。
合成圖 OCR 有辨識錯字，因此此測試僅確認流程可用，不代表翻譯品質驗收通過。
測試輸出 runtime/deployment-smoke.png。


## 網頁切換 1.8B／7B

重新整理「辨識翻譯」，於翻譯模型選擇 1.8B 或 7B，再開始翻譯。
「換模型重用上批原圖」會在兩個本地模型之間切換，同一分頁的結果可按「並排比較」。
結果標示實際模型與每頁總耗時，包含排隊、模型載入、OCR、翻譯、修補及排版；不是純模型生成速度。
首次使用或切換模型需等待載入，同模型連續翻譯可重用已載入的權重。
兩模型共用 2048 tokens；llama.cpp router models-max=1，依請求的固定模型名稱載入及卸載。
服務端序列化圖片工作與書名翻譯，避免不同使用者切換中途影響目前工作。
書架匯入也可選 7B，書名與內頁沿用同一選擇。

目前可編輯來源在 patches/web 與 patches/worker，Compose 以唯讀掛載使用；restored 是基底封包。
gpu/models.ini 是允許載入的兩個模型清單。請使用 compose.ip.yaml 的正常啟動方式，不再使用舊 compose.compare.yaml 單模型覆寫進行網頁比較。
7B 譯文字串若含原文沒有的結構符號或不配對結束引號，會保留前情與指定模型重試單框；仍不合格則報錯，不盲目刪除台詞標點。
修正測試與雙模型 PNG 驗收見 qa/hymt7b/SWITCH.md。


## 逐框訂正與訓練資料

新翻譯結果可按「逐框訂正」，並從「訂正紀錄與 JSONL 匯出」重新開啟。
保存原始 OCR／原譯、校正後日文、修正版、同頁前後對話及模型；僅匯出已核對的日文→繁中框。
以登入帳號分開保存於既有 library volume；不用設定額外資料庫。
日文原圖預覽僅本分頁可用；新翻譯的原始譯圖、文字訂正與各次修正譯圖均持久保存。保存後按「產生修正譯圖」即可下載或比較，不會重新呼叫翻譯模型或訓練權重。
詳細流程與 JSONL 欄位見 qa/reviews/README.md。
