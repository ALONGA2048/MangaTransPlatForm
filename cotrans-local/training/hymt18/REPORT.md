# LoRA 試訓結果：Hy-MT3 1.8B／GTX 1070

本次已完成網路資料下載、JSONL 整理、GPU QLoRA 訓練、前後比較與權重重新載入驗證。**硬體可行，但這組 adapter 未證明翻譯品質提升，因此未部署到網頁。**

## 資料來源與產物

使用 [OPUS 的 Tatoeba 日中平行語料](https://opus.nlpl.eu/datasets/Tatoeba)，版本 v2026-07-08，原始 5,913 對。不是抓漫畫網站，也沒有用另一個模型大量生成答案；目標譯文採社群既有中文，再經 OpenCC `s2twp` 轉換。授權為 [CC BY 2.0 FR](https://creativecommons.org/licenses/by/2.0/fr/)，來源與變更記錄見 [ATTRIBUTION.md](ATTRIBUTION.md)，原始授權保留在 raw/。這是一般句子，沒有漫畫連續劇情，沒有捏造前後對話。

過濾後 5,823 對，確定性分成訓練 1,024 筆、驗證 128 筆、測試 128 筆；其餘未使用。依相同日文或中文的連通群組分配，避免相同原文／譯文跨集合。每筆包含 messages 及 metadata，保留日文、原始中文、轉換後中文、來源、版本、原始檔行號、授權與 token 數。完整序列最多 192 tokens，訓練集中位數 64 tokens。檔案雜湊見 data/manifest.json。

- [訓練 JSONL](data/train.jsonl)
- [驗證 JSONL](data/validation.jsonl)
- [測試 JSONL](data/test.jsonl)

繁簡轉換不等同台灣漫畫編輯；社群參考譯文有品質差異。正式漫畫 LoRA 應以網站累積的逐框人工訂正資料為主。

## 實際訓練

底模：[tencent/Hy-MT3-1.8B](https://huggingface.co/tencent/Hy-MT3-1.8B)，revision `3e6f986e50bc409f31168973183bf653b236174d`。下載原始權重，沒有拿 GGUF 直接訓練。模型原始授權保留於 base-model/LICENSE.txt，資料授權與模型授權需分別遵守。

| 項目 | 本次設定／結果 |
|---|---|
| 硬體 | i7-7700、GTX 1070 8GB |
| CUDA／PyTorch | CUDA 12.6／torch 2.14.1+cu126 |
| 方法 | QLoRA，NF4 + double quant，FP32 compute |
| LoRA | r=8、alpha=16、dropout=0.05，q_proj/v_proj |
| 可訓練參數 | 1,703,936 |
| 實際用量 | 訓練集前 256 筆，一個 epoch；其餘 768 筆未訓練 |
| 更新 | microbatch 1、累積 8、32 次 optimizer update |
| 學習率／長度 | 1e-4／完整序列上限 192 tokens |
| 訓練耗時 | 198.64 秒，包含定期存檔；不含下載、載入和評估 |
| PyTorch 峰值 allocated | 約 2,049 MiB；不是整張顯卡總用量 |
| 權重產物 | adapter_model.safetensors 6,832,568 bytes，約 6.52 MiB |

沒有 OOM 或非有限 loss。存檔中 128 個 tensor 均有限，LoRA B 權重非零。另開程序重新載入 adapter 後，首筆測試再次得到「我每晚都洗澡。」，與訓練後輸出一致，見 run-001/verification.json。

## 品質比較與限制

使用同一份 NF4 底模、同一 tokenizer、相同提示及 greedy decoding，停用／啟用 adapter 比較。驗證 loss 使用保留驗證集前 32 筆；生成比較使用保留測試集前 24 筆及 6 筆固定對話探針。24 筆測試中有同一原文的多個參考版本，只有 22 個不同原文，證據量很小。

| 指標 | 微調前 | 微調後 |
|---|---:|---:|
| 驗證 token-weighted loss，越低越好 | 3.6545 | 2.1159 |
| 測試 chrF，越高越好 | 24.1068 | 21.1426 |
| 完整評估時間（含 loss、24 筆測試、6 筆探針） | 49.42 秒 | 53.96 秒 |

chrF 是與單一社群參考譯文的字元重合指標，**不是翻譯正確率**。loss 下降表示更貼近該資料的目標文字，不能直接推論語意更準確。測試量小，亦無法排除底模預訓練曾看過公開語料。以上時間不等同網頁整頁漫畫耗時；此次沒有驗證 OCR、整頁 JSON、漫畫上下文或 GGUF 部署後速度。底模載入有動態 RoPE 設定欄位警告，前後使用相同載入方式與短序列，不能據此宣稱和 llama.cpp 生產環境完全等價。

| 日文 | 微調前 | 微調後 | 觀察 |
|---|---|---|---|
| 私って太ってると思う？ | 覺得你胖了吧？ | 你覺得我胖了嗎？ | 人稱與問句改善 |
| きりがない。 | 沒有盡頭。 | 沒完沒了。 | 較自然 |
| 今さら逃げろって？ | 現在才叫你跑？ | 快跑啊？ | 漏掉「事到如今才叫我」的語意 |
| ナツに借りた本、返した？ | 借來的書還了嗎？ | 借來的書還給你啦？ | 人物仍遺漏，且新增錯誤對象 |
| 夜中にメッセージしないで。 | 半夜別傳訊息。 | 別在半夜發訊息。 | 台灣用語沒有穩定改善 |

整體結論：目前不值得部署，不能宣稱更口語或更準確。少量一般語料已造成部分語意退步；繼續增加相同資料的步數未必改善。下一輪應先審核目標譯文、使用人工訂正與上下文、擴大獨立漫畫評測，再比較較低學習率與不同 checkpoint。

原始前後輸出見 run-001/before.json、after.json，訓練事件與摘要見 events.jsonl、summary.json。

## 重現與服務狀態

腳本：prepare_data.py、train_lora.py、verify_adapter.py。完整套件版本在 environment-freeze.txt；新增套件固定版本在 requirements-lora.txt。訓練容器 hymt18-lora-train 使用與 worker 相同的 pinned image，/training 掛載本目錄。已停止訓練容器以釋放 GPU，原 hymt 推論服務已重新啟動。未合併 adapter、未變更 1.8B／7B 網頁預設權重。

下一次試驗需使用新的 HYMT_RUN_ID，避免覆寫 run-001。執行時先停止 hymt，完成後必須恢復；推論與訓練不可假設能同時容納於 8GB：

```powershell
docker compose -f cotrans-local/compose.ip.yaml stop hymt
docker start hymt18-lora-train
docker exec -e HYMT_RUN_ID=run-002 hymt18-lora-train python -u /training/train_lora.py
docker stop hymt18-lora-train
docker compose -f cotrans-local/compose.ip.yaml up -d --no-build hymt
```

這會按現有腳本重跑同樣 256 筆設定；1024 筆是已備妥資料量，不代表本次全部訓練。adapter 必須搭配相同底模與 PEFT 使用，不能將 safetensors 直接當成目前網頁的 GGUF 模型。

服務恢復實測：hymt healthy、網頁 HTTP 200、hymt18 翻譯 HTTP 200；『もう食べた？』→『已吃過了嗎？』，log 確認 33/33 層載入 GPU（CUDA 模型 buffer 1815.26 MiB）。結果記錄於 run-001/service-restoration.json。
