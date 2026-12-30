# 漫譯所｜AWS 雙 EC2 部署

EC2 A 提供工作台、登入與 SQLite 書架。EC2 B 執行文字框偵測、Manga OCR、Claude 翻譯和譯圖排版。瀏覽器只連到 A，由 A 透過 VPC 私人網路把翻譯請求送給 B，再把處理進度與譯圖串流回瀏覽器。

既有雙機系統可依 [Hy-MT3 選配更新及回復](AWS-HyMT.md) 更新，原始建置仍以 Claude 為預設。下圖為 Claude 路徑。

## 架構與請求流程

```mermaid
flowchart TD
    U["使用者瀏覽器"]
    H["工作台入口：SSM 私人驗收或公開 HTTPS"]
    C["外部 Anthropic Claude API"]

    subgraph VPC["AWS VPC"]
        subgraph A["EC2 A · FastAPI 工作台 · TCP 8080"]
            LOGIN["1. 驗證帳號密碼並建立登入工作階段"]
            DB[("SQLite 書架、帳號與登入工作階段")]
            CHECK{"2. 檢查登入、同源與上傳大小"}
            PROXY["3. 附上內部 token 並轉送圖片"]
            STREAM["8. 代理進度事件與譯圖串流"]
        end

        subgraph B["EC2 B · Cotrans Worker · 私人 TCP 5003"]
            TOKEN["4. 驗證內部 token"]
            OCR["5. 偵測文字框，使用 Manga OCR 擷取原文"]
            TR["6. 將原文送往 Claude，取得譯文"]
            IMG["7. 擦除原字、排版並產出譯圖"]
        end
    end

    U -->|"登入、上傳漫畫頁面"| H
    H -->|"登入請求"| LOGIN
    LOGIN <-->|"查詢帳號與儲存工作階段"| DB
    LOGIN -.->|"登入成功時設定 Cookie"| U
    H -->|"附登入 Cookie 的圖片翻譯請求"| CHECK
    CHECK -->|"驗證失敗，回傳錯誤"| U
    CHECK -->|"驗證通過"| PROXY
    PROXY -->|"VPC 私人 IPv4，TCP 5003"| TOKEN
    TOKEN --> OCR
    OCR --> TR
    TR <-->|"送出原文、取回譯文"| C
    TR --> IMG
    OCR -.->|"處理進度"| STREAM
    IMG -->|"完成的譯圖"| STREAM
    STREAM -->|"沿原連線回傳"| H
    H -->|"顯示進度與譯圖，可下載或另存書架"| U
```

工作台預設要求使用者登入才能讀取書架或送出翻譯。B 的安全群組僅允許 A 的安全群組連入 TCP 5003，B 另會驗證 `X-Cotrans-Token`。Claude 金鑰由 B 保管。A 不執行 OCR 或排版，會把 B 回傳的進度與譯圖沿同一個 HTTP 回應轉給瀏覽器。

## 部署順序

1. 保持本機 `manga-cotrans-local` 容器運行。使用 Windows PowerShell、Docker、Python 3 與 `tar.exe`，在根目錄執行：

   ```powershell
   .\cotrans-local\Package-CotransMigration.ps1
   ```

   打包結果預設在 `%LOCALAPPDATA%\CotransMigration`。A 使用 `workbench.tar.gz` 和 SQLite 快照 `library-data.tar.gz`，B 使用 `cotrans-update.tar.gz`。三包都透過 `SHA256SUMS` 驗證，B 沿用既有的模型快取與 Claude 金鑰。

2. 在 `us-east-1` 準備已有 Cotrans 容器且在 SSM 上線的 EC2 B。將三個壓縮檔、`SHA256SUMS` 和 [部署腳本](cotrans-local/deploy-split-cloudshell.sh) 上傳到 AWS CloudShell 家目錄，沿用原部署留在 `~/.cotrans-ec2` 的 SSM SSH 設定。執行：

   ```bash
   bash ~/deploy-split-cloudshell.sh
   ```

3. 腳本會驗證封包與 B 的環境。輸入 `DEPLOY <帳號>` 後建立或沿用 A，並準備兩台機器的安全群組。輸入 `SWITCH` 後，腳本把 B 切換成私人翻譯工作程序，再啟動 A 的工作台。

4. 透過 SSM 連接埠轉送連上 A 的 `8080`，驗收登入、讀頁、上傳、翻譯進度和譯圖下載。腳本會檢查 A 的健康端點、B 的金鑰設定狀態，以及 B 是否拒絕缺少 token 的請求。實際呼叫 Claude 的端對端翻譯需另行測試。

如需對外提供服務，另行配置 HTTPS 反向代理或 ALB，將流量導向 A 的 `8080`。依入口設定 `PUBLIC_ORIGIN`，保留原始 Host 和 Origin，並確認代理能即時轉送翻譯串流。

程式入口見 [工作台代理](cotrans-local/migration/web.py)、[A 的 Compose 設定](cotrans-local/migration/compose.web.yaml)及 [B 的 Compose 設定](cotrans-local/migration/compose.worker.yaml)。詳細搬遷步驟見 [專案 README](README.md)，本機啟動方式見 [本機 Docker 部署](README-local-docker.md)。
