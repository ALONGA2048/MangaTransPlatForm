# 漫譯所｜本機 Docker 部署

本機版由 Cotrans 和 Hy-MT3 兩個 Docker 服務組成。Windows 瀏覽器透過 `http://localhost:5003/` 存取。容器負責文字框偵測、Manga OCR、擦字和排版，選用 Claude 翻譯時會把辨識出的文字送往 Claude API。

## 切換模型與比較譯圖

開啟 [辨識翻譯](http://localhost:5003/#translate)，在「翻譯模型」選擇 Hy-MT3 1.8B 本機 Q8_0 或 Claude API。沿用 Claude 預設，瀏覽器會記住選擇。切換本身不會送出翻譯。書架管理員在匯入時也能選擇模型，書名和內頁使用同一個引擎。

1. 選取圖片，選好語言和模型，按「開始辨識與翻譯」。
2. 完成後按「換模型重用上批原圖」，確認模型、費用和設定，再按開始。重跑會重新辨識和排版，請保持設定一致。
3. 第二份結果旁按「並排比較」。兩份 PNG 可分別下載。請在同一分頁操作，重新整理會清除暫存，重新從磁碟選取不會配對。切換目標語言並產生新結果會清除舊語言的結果。「加入書架」取結果中與最後一張同模型的頁面。

## 本機架構

```mermaid
flowchart LR
  UI[工作台 localhost:5003] --> API[Cotrans FastAPI]
  API --> Worker[內部 5004 工作程序]
  Worker --> OCR[偵測與 Manga OCR]
  OCR --> Select{translator}
  Select -->|hymt| Local[HyMTTranslator]
  Local -->|Docker DNS hymt:8080| Llama[llama.cpp CPU]
  Select -->|claude| Cloud[ClaudeTranslator]
  Cloud --> Anthropic[Anthropic API]
  Llama --> Check[依 ID 對回氣泡]
  Anthropic --> Check
  Check --> Render[遮罩、修補、排版]
  Render -->|進度與 PNG| UI
```

- 前端 `local-app/server/desk/translator.js` 將圖片和設定送到 `POST /translate/with-form/image/stream`。一批依序執行，開始時固定引擎。書架匯入由 `app.js` 另送書名請求。一般辨識工具使用 Manga OCR，書架非日文來源沿用 48px OCR。
- `manga_translator/config.py` 接受 `claude` 和 `hymt`，由 `translators/__init__.py` 註冊、分派。兩條路徑共用原有偵測、OCR、遮罩、背景修補與繁中排版。單獨的命令列章節腳本維持原設定。
- `translators/hymt_local.py` 將同頁有效文字組成以索引為鍵的 JSON，提示模型使用自然短句，繁中目標明確指定台灣繁體。透過 `POST http://hymt:8080/v1/chat/completions` 呼叫模型，temperature 為 0。多框要求 JSON，核對 ID 集合、重複鍵、空字串和完成狀態。超過估算 1800 字元或格式不合就對半拆分，單框用純文字。拆分會減少上下文。連線、HTTP 或單框失敗時回報錯誤，不會改送 Claude。格式通過不代表譯意正確。
- Hy-MT3 容器只掛載唯讀 models 目錄，沒有 Claude 金鑰，沒有發布主機連接埠。使用 CPU 4 執行緒、單一推論槽、8192 token 上下文、3500 MiB 記憶體上限。Cotrans 上限為 6 GiB，兩者共用 Docker Desktop 資源。工作程序日誌可能含原文和譯文。
- Claude 沿用原有金鑰、JSON Schema、重試和正式書名搜尋。Hy-MT3 只翻譯書名，不上網查出版名稱。此版本未微調，沒有跨頁記憶。AWS 預設 Claude，另有 [私有 Hy-MT3 選配](AWS-HyMT.md)。

## 翻譯品質與限制

[第三輪驗收](cotrans-local/qa/r3/REPORT.md) 發現逐框候選仍會顛倒授受方向，因此 Docker 仍採用下述第二輪版本。

[分項報告與逐框資料](cotrans-local/qa/REPORT.md) 分開記錄 Claude 日誌、開發題、保留題與速度。模型仍可能把借出和借入顛倒。使用者輸入的前情與譯名只對該次批次生效，不自動讀前章或其他使用者資料。選擇 Hy-MT3 後可填寫「前情與譯名」，例如「小葵是店員，ユイ＝小唯」。書架批次可另填內頁說明。提示詞不保證遵從，勿將密碼或個資放入欄位。

翻譯器以整頁為單位，對不完整的多框 JSON 會拆分，後半可參考上一句。明確缺字符號、低信心短框（機率低於 0.55 且至多 10 字）及疑似猜測日期的假名片段可能保留原文。原文未變時 Cotrans 會跳過擦字。部分單獨擬聲詞直接查表，日文混入繁中且同時有漢字及平假名時，對該框再嘗試一次純文字翻譯。工作台以單一任務的設定提供參考語境，不會把先前使用者的頁面存入全域翻譯器。

## 模型安裝與檢查

這台電腦已下載 [官方 Q8_0](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/tree/main)。在新電腦或權重遺失時執行 `.\cotrans-local\Install-HyMT.ps1`，會下載約 1.91 GB 並檢查 SHA-256。已有檔案時只驗證。缺少權重時啟動腳本仍可啟動 Cotrans。

```powershell
Invoke-RestMethod http://localhost:5003/hymt/status
docker compose -f .\cotrans-local\compose.yaml --env-file .\cotrans-local\.env.example logs --tail 20 hymt
.\cotrans-local\Test-Page.ps1 -Translator hymt -Image "$env:USERPROFILE\Downloads\Test_01.jpg"
```

冷啟動需載入權重，本機第一次約 68 秒。`ready` 為 true 後再開始。測試腳本省略 `-Translator` 會使用 Claude 並可能計費。模型的 [官方說明](https://huggingface.co/tencent/Hy-MT3-1.8B) 包含提示詞與微調指南。

## 環境需求

- Windows PowerShell、已啟動的 Docker Desktop，以及 Docker Compose。
- Docker 外部磁碟區 `cotrans-model-cache`。其中需已有偵測模型、OCR 模型及 Manga OCR 快取，包括 `detection/`、`ocr/` 和 `models--kha-white--manga-ocr-base/`。新環境需先還原模型快取。可用 `docker volume inspect cotrans-model-cache` 確認磁碟區是否存在。
- 使用 Claude 翻譯時需提供 Anthropic API 金鑰。

## 啟動工作台

從專案根目錄執行：

```powershell
.\cotrans-local\Start-Cotrans.ps1
```

腳本首次啟動會用 `.env.example` 建立本機 `.env`。如要使用 Claude，執行以下指令開啟設定檔，填寫 `ANTHROPIC_API_KEY` 並儲存，再執行一次啟動腳本。

```powershell
.\cotrans-local\Set-ClaudeKey.ps1
```

開啟 [本機工作台](http://localhost:5003/)。可用下列指令檢查容器及 Claude 設定狀態：

```powershell
docker ps --filter name=manga-cotrans-local
Invoke-RestMethod http://localhost:5003/claude/status
```

`configured: true` 表示服務已讀到金鑰。接著在工作台選取一頁漫畫、設定目標語言並開始翻譯。畫面會顯示處理進度，完成後可下載譯圖。

## 停止與保留資料

```powershell
docker compose -f .\cotrans-local\compose.yaml --env-file .\cotrans-local\.env.example stop
```

書架與翻譯結果分別存於 Compose 的 `library`、`results` 磁碟區，停止容器後仍可在下次啟動使用。完整掛載與連接埠設定見 [compose.yaml](cotrans-local/compose.yaml)。如需將工作台與書架搬到 AWS，參考 [AWS 雙 EC2 部署](README-aws.md)。
