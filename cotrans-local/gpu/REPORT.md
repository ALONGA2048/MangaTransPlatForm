# GTX 1070 GPU 驗收

Windows NVIDIA 驅動 560.94，GTX 1070 8GB，Docker Desktop Linux / WSL2。
選用 CUDA 12.6.2：NVIDIA 對應 Windows 驅動 560.94。
來源：https://docs.nvidia.com/cuda/archive/12.6.3/cuda-toolkit-release-notes/#cuda-driver

Dockerfile 固定 CUDA 基底 digest，原始碼為 llama.cpp 2bbde6cd1。
明確編譯 sm_61 機器碼，避免 CUDA 12.8 PTX 不相容。
GGML_CUDA_NO_VMM=ON 避免建置時 libcuda.so.1 stub 的連結依賴。
使用主機驅動庫；無需 NVIDIA_DISABLE_REQUIRE。

重建（專案根目錄）：
```powershell
docker build -t manga-hymt:cuda12.6-sm61 cotrans-local/gpu
docker compose -f cotrans-local/compose.ip.yaml up -d --no-build hymt
```

驗收結果：
- CUDA0 辨識為 NVIDIA GeForce GTX 1070。
- nvidia-smi 顯示 llama-server 計算程序，總 VRAM 使用約 3.1GB。
- 三句翻譯成功，生成速度 41.1、47.9、50.6 tokens/s。
- 「今日はいい天気ですね。」→「今天天氣真好呢。」
- 「この本を私に貸してください。」→「請把這本書借給我。」
- 「私は彼に本を貸しました。」→「我借了書給他。」
- 網頁登入 HTTP 200、模型 ready=true，書名「明日の空」→「明天的天空」。
- 合成圖經網頁入口完成偵測、OCR、GPU 翻譯、修補與排版，PNG 900×600、29057 bytes，20.67 秒。
- OCR 與修補保持 CPU 模式；合成圖仍有 OCR 錯字，此項確認流程成功，並非漫畫品質驗收。
- CPU 基準在編譯負載期間取得，不作嚴格速度倍率比較。

原始測試資料：verification.json；腳本 verify.py。
腳本使用容器內現有管理員憑證登入，輸出不含密碼或 token。
圖片產物 runtime/gpu-output.png；建置日誌 runtime/gpu-build.log。

重啟驗收：health=ok，容器 healthy，再次翻譯「ありがとうございます。」→「謝謝您。」。
啟動日誌確認 offloaded 33/33 layers to GPU；CUDA0 模型 1815.26 MiB、KV 256 MiB、計算緩衝 154.02 MiB。詳見 gpu-evidence.log。
