# 既有雙 EC2 更新與回復

本次只有本機驗證。若尚未確認課程限制、預算和目前實例規格，先保留 Claude。下方指令會在您執行時更新既有服務，可能造成短暫中斷。先等現有翻譯完成。只適用本專案 deploy-split-cloudshell.sh 已建好的 us-east-1 雙機、ec2-user、SSM SSH 及既有信任檔。若是單機或其他部署，請勿套用。不要重跑初始建機腳本。

## 第三輪驗收

[第三輪候選](cotrans-local/qa/r3/REPORT.md) 未通過語意與連貫門檻，未更換正式封包。下方雜湊與部署步驟仍對應已驗證的第二輪程式，無需為第三輪更新 EC2。第三輪僅在本機 Docker 模擬 AWS。

## 架構與資源

- A 保留原有 HTTPS 入口、瀏覽器登入、同源限制與 SQLite 掛載。A 用私有位址與內部 token 呼叫 B 的 5003。B 僅接受指定路由和已驗證的 token。A、B 都檢查 Hy-MT3 狀態，未就緒即停止；書名與內頁都由所選引擎處理。Claude 保留原有搜尋書名與付費 API，無自動切換。若想用 Claude，須在網頁明確選取。切換前注意先前瀏覽器設定。
- B 的 worker 連接預設網路與 internal 推論網路。hymt 只加入 internal 網路，無主機連接埠，無金鑰，模型唯讀掛載。保留既有安全群組，不要開放 5004 或模型的 8080。模型服務啟動時再次核對 SHA-256；預設不啟用。只在 B 啟用模型、只在 A 顯示選單都不足以完成整套功能。
- 專案腳本規劃 A 為 t3.medium，B 為 t3.large。這不是對實際帳號的查詢。[AWS T3 規格](https://aws.amazon.com/ec2/instance-types/t3/) 列出 B 為 2 vCPU、8 GiB、每 vCPU 基線 30%。這類突發型機器持續推論會消耗 CPU credits，Unlimited 模式可能產生額外費用。查看課程 Lab Readme、允許機型、現有餘額、CloudWatch CPUCreditBalance 和 CPUSurplusCreditsCharged。不要據此建立或擴充實例。
- 8 GiB 僅考慮低併發試用。更新腳本將 worker 上限降至 4096 MiB，模型 2800 MiB，兩者各最多 2 CPU，共享主機 CPU。只開 1 個推論槽。實際 Linux MemTotal 低於 7500000 KiB、少於 2 vCPU 或非 x86_64 會停止。高解析圖片、批次、多人操作仍有超時和 OOM 風險；若不能通過驗收則保留 Claude。B 預留至少 5 GiB 磁碟供映像與模型，檢查 /opt 和 Docker 資料所在磁碟。實際基底映像、OCR 快取必須已存在。
- [CloudShell 儲存限制](https://docs.aws.amazon.com/cloudshell/latest/userguide/limits.html) 為每區 1 GB。模型在 B 下載，切勿放入 CloudShell。B 若無外網可用既有核准傳輸管道將相同 GGUF 放入下述位置；不要變更防火牆以提供公網推論。

## 1. CloudShell 只更新程式

上傳本次產生的 [hymt-code.tar.gz](cotrans-local/release/hymt-code.tar.gz) 到 CloudShell 家目錄。包內只有 workbench.tar.gz、cotrans-update.tar.gz、SHA256SUMS 和兩支維護腳本。不包含 library-data.tar.gz。準備腳本查詢既有實例並將檔案送到兩台機器的全新目錄，不切換容器。若 SSH 驗證、前次部署狀態目錄或執行中的 Compose 服務不存在，先停止檢查，不可略過主機驗證。

~~~bash
cd ~
stage=$(mktemp -d)
echo "4bfa8ac5834ff9be530e5951ea12c4de17dcf6fe61e9e5775597582a11481a5f  hymt-code.tar.gz" | sha256sum -c - || exit 1
tar -xzf hymt-code.tar.gz -C "$stage"
cd "$stage"
sha256sum -c SHA256SUMS
bash stage-existing.sh "$PWD"
~~~

記下印出的 mt-日期時間。以下兩台主機皆以 ec2-user 進入，將 mt-日期時間換成同一個實際目錄。腳本把舊版工作路徑、映像 ID、掛載位置、公開來源與部署開關存入該主機目錄下權限受限的 previous.env，不讀出或上傳金鑰內容。勿移除舊映像或原工作目錄。只用本次建立的目錄做本次更新。

## 2. EC2 B 先驗證模型與 Worker

~~~bash
cd ~/cotrans-split/mt-日期時間
free -h
df -h /opt /var/lib/docker
nproc
uname -m
sudo install -d -m 755 /opt/cotrans/hymt
model=Hy-MT3-1.8B-Q8_0.gguf
path=/opt/cotrans/hymt/$model
hash=03e246991a57d31fe01ac203331e032eabd327ffd0098e570411b811f6119af8
if ! sudo test -f "$path"; then
  sudo curl -fL --retry 3 "https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/main/$model" -o "$path.part" &&
  echo "$hash  $path.part" | sudo sha256sum -c - &&
  sudo mv -n "$path.part" "$path"
fi
echo "$hash  $path" | sudo sha256sum -c - &&
bash update-existing.sh worker hymt "$PWD"
~~~

必須看到 Worker and model ready 再更新 A。開機過慢、模型不符或服務未就緒時檢查下列命令，必要時回復 B。日誌可能包含 OCR 原文，勿公開。

~~~bash
sudo docker ps --filter label=com.docker.compose.project=cotrans-worker
sudo docker stats --no-stream
sudo docker logs --tail 20 cotrans-worker-hymt-1
~~~

## 3. EC2 A 再更新工作台

~~~bash
cd ~/cotrans-split/mt-日期時間
bash update-existing.sh web hymt "$PWD"
curl -fsS http://127.0.0.1:8080/health
~~~

登入原網站，確認原帳號、書架、封面和頁數，檢查 /hymt/status 為 ready，/claude/status 只回設定狀態。用一張授權頁選 Hy-MT3 測試 PNG 和進度，再檢查容器記憶體與 CPU credits。勿用 Claude 實際送件做免費檢查。若 A 未啟用且 B 已啟用，A 的工作台仍只提供 Claude。

## 4. 停用與回復

先停送新工作。若只想保留新程式與 Claude，先在 A 的更新目錄執行第一行，再在 B 執行第二行。這會停止模型，不刪除模型、資料庫或帳號。

~~~bash
bash update-existing.sh web claude "$PWD"     # A
bash update-existing.sh worker claude "$PWD"  # B
~~~

若要切回更新前的程式，先在 A 執行第一行，再在 B 執行第二行。若只更新了 B，就只回復 B。不要用 down -v 或匯入 Windows 書架快照。回復後再次核對登入、書架、原入口及 Claude 設定。腳本針對原始 Claude 雙機版本；若先前已有自訂映像標籤、資源配置或其他 overlay，需按該版本的部署檔回復。

~~~bash
bash update-existing.sh web rollback "$PWD"     # A
bash update-existing.sh worker rollback "$PWD"  # B
~~~
