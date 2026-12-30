# 漫譯所｜Cotrans 工作台與 AWS 搬遷

- [本機 Docker 部署](README-local-docker.md)
- [AWS 雙 EC2 部署與架構流程圖](README-aws.md)
- [既有雙機選配 Hy-MT3 與回復](AWS-HyMT.md)
- [第二輪翻譯品質實測](cotrans-local/qa/REPORT.md)
- [第三輪保留題與回歸驗收](cotrans-local/qa/r3/REPORT.md)（正式版沿用第二輪）

目前版的工作台在本機 [localhost:5003](http://localhost:5003/) 運行。目標架構把展示網站與付費翻譯拆成兩台 EC2。原本的 S3、API Gateway、Lambda 與 Cognito 專案仍可參考本文件下半部。

## 目標架構

| 位置 | 責任 | 資料 |
| --- | --- | --- |
| EC2 A：工作台 | 接收 HTTPS 流量、顯示書架、登入、管理章節、連續捲動閱讀；同源轉送翻譯串流 | 工作台檔案、SQLite 書架、帳號及封面 |
| EC2 B：Cotrans | 文字框偵測、Manga OCR、Claude 翻譯、擦字及排版 | 已部署的 Docker 基底映像、模型快取、暫存譯圖、Claude 金鑰 |
| 私人 VPC 連線 | A 向 B 的私人 IPv4 發送 TCP 5003 請求，用獨立共用 token 驗證 | token 放在兩台機器的唯讀設定檔，與 Claude 金鑰分開 |

瀏覽器只連 A。A 轉送辨識串流，因此畫面可繼續顯示各階段。B 的安全群組只開放來自 A 安全群組的 TCP 5003，5004 留在容器內。A 的 8080 預設綁在 loopback，可由同一台主機上的 HTTPS 代理轉送。若採用 ALB，使用 A 的私人 IP 綁定 8080，安全群組只接受 ALB 到 8080；入口處理 TLS，並保留工作台的 Host 和 Origin。這版預設書架需登入、關閉公開註冊，翻譯需登入，書架修改及書名翻譯須為管理員。[AWS 安全群組](https://docs.aws.amazon.com/vpc/latest/userguide/security-group-rules.html) · [AWS ALB HTTPS](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/create-https-listener.html)

## 第一步｜Windows 本機打包與驗證

保持本機 `manga-cotrans-local` 容器運行。在專案根目錄執行：

```powershell
.\cotrans-local\Package-CotransMigration.ps1
```

需要 Docker Desktop、Windows `tar.exe`、Python 3 和 PowerShell 5.1 或以上。預設輸出在 `%LOCALAPPDATA%\CotransMigration\cotrans-日期時間`。包裝程式不需要 AWS 憑證。

| 產物 | 內容 |
| --- | --- |
| `workbench.tar.gz` | 工作台 HTML／CSS／JS、圖片介面素材、書架 API、驗證登入的翻譯代理、Dockerfile、前端 Compose。解壓根目錄是 `workbench/`。 |
| `library-data.tar.gz` | 含四種語言、封面、書名、話數、排序關係、內頁與帳號雜湊的 SQLite 快照，另附含每頁與封面 SHA-256 的 `catalog.json`。解壓根目錄是 `library-data/`。 |
| `cotrans-update.tar.gz` | 翻譯機 Compose、指向既有固定 digest 的映像、OCR／排版／Claude 自訂程式及繁中字型。解壓根目錄是 `cotrans-update/`。 |

SQLite 使用線上備份 API 建立一致性快照。內建的檔案型章節按現行書架的資料來源順序匯入，連續閱讀時仍是一話接一話、頁面按原順序。重新登入即可使用搬入的帳號。快照清除有效登入工作階段；瀏覽器的收藏、偏好及只有 IndexedDB 存有的私人匯入，需由瀏覽器另行遷移。可從 `library-summary.json` 查看此次快照的語言、版本、頁數與封面數。

三包都沒有 Claude 金鑰、`.env`、AWS 憑證或模型權重。書架包含帳號雜湊與漫畫原始資料，`.tar.gz` 是壓縮而非加密，因此輸出目錄只授權目前 Windows 使用者。應透過受保護的傳輸管道送往有加密磁碟的主機。公開書架只放有權公開提供的內容。

腳本會驗證封包路徑、SQLite 完整性、章節連續頁碼、內頁與封面雜湊，並產生 `SHA256SUMS`。本機打包與測試都不建立 AWS 資源或上傳檔案。

首次打包驗證涵蓋 17 個語言／章節版本、203 頁、5 張自訂封面和 2 個帳號。解開三包後，在隔離的 Docker 網路測試工作台和翻譯服務，確認登入後能讀取所有內頁與封面、下載 41 頁的繁中 ZIP，並拒絕未登入或內部 token 無效的請求。實際的 AWS 網路、HTTPS 與付費翻譯仍需部署後驗收。

## 第二步｜AWS 搬遷時的上傳與還原順序

可將 `cotrans-local/deploy-split-cloudshell.sh`、三個 `.tar.gz` 與 `SHA256SUMS` 上傳到之前部署 Cotrans 的 **us-east-1 CloudShell** 家目錄，執行 `bash ~/deploy-split-cloudshell.sh`。這支腳本會使用原部署留在 `~/.cotrans-ec2` 的 SSM SSH 設定。輸入 `DEPLOY <帳號>` 後才會建立前端資源，工作台使用 `t3.medium` 與 20 GiB 加密 gp3；輸入 `SWITCH` 後才會切換既有翻譯機的容器與安全群組。已建立的 A ID 記在 `~/.cotrans-split/<帳號>-<翻譯EC2 ID>/front-id`，中止後請先查這個檔案，避免手動再開一台。此腳本驗收的是 SSM 私人入口，公開 HTTPS 請在部署成功後另行接上。

以下是未來在 AWS 核准部署後的操作。先在**當前** Academy 帳號與 `us-east-1` 驗證 EC2、`iam:PassRole`、Security Group 和 SSM 權限。現有翻譯機可沿用曾通過 DryRun 的 `t3.large`、`LabInstanceProfile` 和 40 GiB 加密 gp3；以前 Lab 的 VPC、子網路和安全群組 ID 不可沿用。權限被拒絕時，停在該步並記錄 AWS 回傳的動作與理由。[AWS 透過 SSM 建立 SSH 連線](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-getting-started-enable-ssh-connections.html)

1. 用 CloudShell 上傳檔案後，沿用先前的 **SSM SSH 通道**，將工作台包、書架包及 `SHA256SUMS` 傳給 A，將 Cotrans 更新包及 `SHA256SUMS` 傳給 B。只傳指定的檔案，避開本機 `.env` 和暫存目錄。
2. 在 B 檢查並解開更新包。保留原本 Docker 容器、模型目錄與機器上既有的 Claude Key 檔。
3. 在 A 檢查並解開工作台及書架包。SQLite 需要持久可寫、權限受限的目錄。將書架放在站台靜態檔案目錄以外。
4. 在其中一台生成獨立的內部 token，例如 `umask 077; openssl rand -hex 32 > worker-token`，經 SSM 傳給另一台。兩邊將 token 檔設為 `0600`。這個 token 只作為 A → B 的認證。
5. 從 B 更新翻譯服務，再從 A 啟動工作台。先用 SSM 測試私有連線、登入、書架、讀頁與下載。確認權限隔離後才接 HTTPS 公開入口。

### 翻譯 EC2 B

在上傳檔案所在目錄執行：

```bash
set -euo pipefail
umask 077
sed 's/\r$//' SHA256SUMS | grep '  cotrans-update\.tar\.gz$' | sha256sum -c - &&
  tar --keep-old-files -xzf cotrans-update.tar.gz
cd cotrans-update
```

在 EC2 上設定以下變數。使用目前主機的實際路徑及 IP。

```bash
export WORKER_PRIVATE_IP='填翻譯EC2私人IPv4'
export WORKER_MODELS_DIR='/填既有部署/ec2/models'
export WORKER_TOKEN_FILE='/填私人目錄/worker-token'
export CLAUDE_ENV_FILE='/填翻譯EC2既有部署/.env'
test -s "$CLAUDE_ENV_FILE" &&
  test -f "$WORKER_MODELS_DIR/detection/comictextdetector.pt.onnx" &&
  test -f "$WORKER_MODELS_DIR/ocr/ocr_ar_48px.ckpt" &&
  test -d "$WORKER_MODELS_DIR/models--kha-white--manga-ocr-base" &&
  docker compose --env-file /dev/null config -q
```

先確認安全群組已限制 5003，記錄並停止舊的 monolith 容器，保留它作回復用途。接著執行 `docker compose --env-file /dev/null up -d`。新版工作程序只接受帶內部 token 的狀態、圖片串流及書名翻譯；它不提供對外書架。若需要換回舊版，先停止新版，再啟動原容器。

### 工作台 EC2 A

在上傳檔案所在目錄執行：

```bash
set -euo pipefail
umask 077
sed 's/\r$//' SHA256SUMS | grep -E '  (workbench|library-data)\.tar\.gz$' | sha256sum -c - &&
  tar --keep-old-files -xzf workbench.tar.gz &&
  tar --keep-old-files -xzf library-data.tar.gz
export COTRANS_LIBRARY_DIR="$PWD/library-data"
cd workbench
export WORKER_TOKEN_FILE='/填私人目錄/worker-token'
export COTRANS_WORKER_URL='http://翻譯EC2私人IPv4:5003'
export PUBLIC_ORIGIN='https://你的HTTPS網域'
docker compose --env-file /dev/null config -q &&
  docker compose --env-file /dev/null up -d --build
```

若先透過本機通道測試，將 `PUBLIC_ORIGIN` 設為實際瀏覽器網址，例如 `http://127.0.0.1:8080`。用了反向代理時，請關閉翻譯串流的回應緩衝，讀取逾時可先設 900 秒。全話匯入依內頁總量設定上傳容量，讓代理轉送原始 Host；外站來源無法呼叫寫入路由。對外啟用付費翻譯前，也要設置合理的使用者／代理限流和 API 預算。HTTP API Gateway 的短逾時不適合直接轉送現有翻譯串流。[AWS HTTP API 限制](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-quotas.html)

### 驗收順序

- 對照 `library-summary.json` 登入並確認各語言的作品、話數、封面及頁數。測試《推しの子》第 1 話各語言的第 1 頁和第 41 頁，可整話捲動。
- 確認未登入無法讀取私人書架或送出翻譯。確認 A 沒有 Claude Key，對 B 直接發送缺少內部 token 的請求會被拒絕。
- 在取得授權後用一頁圖片實跑「上傳、辨識進度、Claude 譯文、下載／存入書架」。本機封包驗證使用隔離容器，不會呼叫付費 API。

---

## 舊版｜S3、Lambda 與 API Gateway 部署

這組腳本部署私人 S3、DynamoDB、Cognito、Lambda 和 API Gateway HTTP API。網站透過 API Gateway 的 HTTPS 網址提供，Lambda 從私人前端 Bucket 讀取四個固定檔案。AWS Academy 預設使用既有的 `LabRole`。

## 部署前準備

1. 在 Linux、WSL 或 CloudShell 執行，先透過 `aws configure`、環境變數或 Academy 的臨時憑證完成 AWS CLI 登入。
2. 後端入口是 `backend/app.py` 的 `app.lambda_handler`，使用 Lambda Python 執行環境的 boto3。前端入口是 `frontend/index.html`，部署腳本 09 會產生存放公開資源 ID 的 `frontend/config.js`。
3. 設定區域與專案名。

   ```bash
   export AWS_REGION=us-east-1
   export PROJECT_NAME=manga-translator
   ```

若要使用既有資源，可在第一次執行對應腳本前提供 `EXECUTION_ROLE_ARN`、`USER_POOL_ID`、`USER_POOL_CLIENT_ID`、`IMAGE_BUCKET`、`FRONTEND_BUCKET`、`TABLE_NAME` 或 `API_ID`。既有 Cognito App Client 必須是不含 client secret 的網頁 client。資源 ID 會保存在 `.deploy/state.env`。

## 操作順序

```bash
chmod +x ./*.sh
./00_install_tools.sh
./01_check_environment.sh
./02_create_storage.sh
./03_create_database.sh
./04_create_auth.sh
./06_deploy_lambda.sh
./07_create_api.sh
./09_deploy_frontend.sh
./10_configure_access.sh
./11_configure_monitoring.sh
./12_manage_demo_user.sh       # 互動建立／重設展示帳號
./13_verify_deployment.sh
```

也可執行 `bash deploy_all.sh`，成功後再執行 `bash 12_manage_demo_user.sh` 建立展示帳號。若已完成 01 至 04，可執行 `bash deploy_06_to_13.sh`，從 Lambda 接續至網站驗證。它會顯示每個步驟，遇到錯誤立即停止。已有展示帳號時可用 `SKIP_DEMO_USER=1 bash deploy_06_to_13.sh`，保留既有密碼。首次為圖片 Bucket 啟用版本控制後，請待版本設定生效再上傳。

腳本 06 會每次執行 05 重新封裝目前的後端原始碼，並核對 AWS 回傳的程式碼雜湊。更新時請同步整份專案，包含 `backend/app.py`。

## 網站操作

用展示帳號登入，先在側欄選擇原文語言，再上傳一頁 JPEG 或 PNG。開啟未框選的頁面時，工作台預設使用已載入的 Mokuro 檔配對。在沒有 Mokuro 檔時，可手動拖曳框選，或按「快速框選（Tesseract）」最多建立 12 格。每頁可儲存最多 30 格，可用 ↑ ↓ 調整順序。

### 匯入 Mokuro

用 [Mokuro](https://github.com/kha-white/mokuro) 在本機處理漫畫，取得該卷的 `.mokuro` 檔。在側欄按「載入 .mokuro 檔」後，上傳或開啟同一張原尺寸圖片。檔案會在本次登入期間保留，供同卷多頁配對。若目前頁面已有舊框選，按「用 Mokuro 框選」並確認取代。

工作台會用檔名和圖片尺寸找對應頁。只有一個吻合時會自動匯入，檔名無法唯一配對時可從同尺寸頁面核對頁碼與路徑後手選。若圖片已裁切或縮放，請使用原尺寸圖片。現有框選或譯文會先要求確認才取代。匯入沿用檔案中的框選順序，之後仍可調整順序、校對日文並用 Chrome 翻譯。

`.mokuro` 檔只在瀏覽器讀取。工作台使用既有的漫畫編輯 API 儲存所選頁面的框選與文字。

### 選配：日文上傳後自動跑 Mokuro Lambda

先完成原本的工作台部署，再把原尺寸的 `Test_01.jpg` 帶到有 Linux Docker、AWS CLI、jq、Python 3 和同一組 Lab 憑證的環境。保留同一個專案的 `.deploy/state.env`。AWS CloudShell 可使用 Docker，較大的映像仍需足夠的磁碟空間。

```bash
bash deploy_mokuro_lambda.sh /你的實際路徑/Test_01.jpg
```

腳本先在無網路的本機容器辨識測試頁。通過後才推送 AWS ECR、建立或更新獨立的容器 Lambda、發佈固定版本，並在 AWS 辨識同一張圖。AWS 測試通過後才部署工作台的設定。部署者需要存取與推送專案 ECR、部署及呼叫 Lambda 的權限。既有工作台執行角色需要能呼叫 OCR Lambda，OCR Lambda 使用既有課程角色讀取私人漫畫圖片版本、讀寫漫畫紀錄。任何權限拒絕都會顯示動作並停止，不會替角色加政策。

功能啟用後，選日文再上傳就會排入背景 OCR。框選與日文原文會自動帶入。若勾選用 Chrome 翻譯，瀏覽器會在上傳時準備語言包，並在辨識完成後翻譯和儲存。若 Chrome 語言包不可用，可用原本的手動翻譯流程。離開頁面後，已排入的雲端 OCR 仍可完成，Chrome 自動翻譯需保持工作台開啟。既有的手動編輯與 `.mokuro` 匯入仍可使用。

自動框選用 [Tesseract.js](https://github.com/naptha/tesseract.js) 在瀏覽器處理圖片。日文、中文及韓文會分別掃描橫排與直排，首次需連網下載語言包。可手動框住單一對話，再按「辨識文字」提高這些語言的辨識機會。其他語言的手動框選仍使用 Rekognition。漫畫的注音、網點和特殊字體可能影響辨識，請校對結果。

校對各格原文，選擇譯文語言，再按「用 Chrome 依序翻譯」。Chrome 在裝置上翻譯，網站將譯文儲存到 DynamoDB。首次使用可能需下載語言包，請先在展示電腦試跑。建議使用桌面版 Chrome 138 以上。[Chrome Translator API](https://developer.chrome.com/docs/ai/translator-api)

如果辨識或翻譯不可用，可在各格手動輸入或校對原文與譯文，再按「儲存框選與譯文」。

上傳走有效期五分鐘的 S3 簽名表單，瀏覽走有效期五分鐘的 S3 簽名網址。重新開啟漫畫會取得新網址。刪除漫畫會移除工作台紀錄並建立 S3 刪除標記，舊版本依 Bucket 保存規則清理。

## AWS Academy 權限限制

`bash 01_check_environment.sh` 可獨立執行唯讀預檢。新版對 Cognito 和 API Gateway 執行檢查，任何失敗都會停止部署。`08_create_cloudfront.sh` 僅供舊架構使用。若從舊版升級且曾建立 CloudFront 資源，清理前請確認 `.deploy/state.env` 中的資源歸屬。

`iam:PassRole` 會在 `06_deploy_lambda.sh` 使用既有角色部署 Lambda 時驗證。唯讀預檢通過只代表列出或讀取動作可用，建立權限仍由各部署腳本在執行時確認。

腳本 06 使用部署者的 `lambda:InvokeFunction` 呼叫剛部署的 Lambda，再由既有角色對合成圖片執行 `rekognition:DetectText`。任一呼叫遭拒會停止部署並指出權限。翻譯依賴瀏覽器，部署只會檢查 AWS 後端所需動作。

正常使用還需執行角色對漫畫 Bucket 具備 `s3:PutObject`、`s3:GetObject`、`s3:GetObjectVersion`、`s3:DeleteObject`，以及對資料表具備 `dynamodb:GetItem`、`dynamodb:PutItem`、`dynamodb:Query`、`dynamodb:DeleteItem`。用網站上傳和畫框做一次端對端驗證。API 遇到 AWS 權限拒絕會中止當次操作並回報所需動作。

部署者需要 `s3:PutObject` 上傳前端，Lambda 角色需要 `s3:GetObject` 讀取前端 Bucket。腳本 13 會逐一讀取網站資源，讀取遭拒會顯示所需權限並停止。

## 驗證與清理

`13_verify_deployment.sh` 會確認網站為 HTTP 200，且未登入的 API 請求為 401/403。若提供 `TEST_ID_TOKEN`，也會測試登入後的 `GET /comics`；完整上傳、辨識、翻譯及雙帳號資料隔離仍需依腳本輸出的清單操作。

執行 `./99_cleanup.sh` 時必須完整輸入專案名稱。它只刪除 `.deploy/state.env` 標記為本組腳本建立的資源，保留 `LabRole` 及所有外部帶入資源。
