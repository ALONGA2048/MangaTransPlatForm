# Hy-MT3 1.8B 本地微調實驗

最新結果：[第四輪 FP16、正確標籤與32／64／128步比較](REPORT-004-FP16.md)。

- 16句小集合在64步通過全部預先列定的核心人物與方向檢查；這是已見資料擬合，不是泛化正確率。
- 固定256列資料另從乾淨底模訓練，32／64／128步chrF為24.10／23.97／24.08，FP16基準22.75；32與128幾乎並列。
- 仍有上下文串句／詞義錯誤，沒有自動替換網站模型。

## 最新產物

- [16句完整比較](sanity-fp16-001/COMPARISON.md)
- [正式40句四版本比較](run-004-fp16/COMPARISON.md)
- [機器可讀結果與統一測速](run-004-fp16/RESULTS.json)
- [32步adapter](run-004-fp16/checkpoints/step-0032/adapter/adapter_model.safetensors)
- [64步adapter](run-004-fp16/checkpoints/step-0064/adapter/adapter_model.safetensors)
- [128步adapter](run-004-fp16/checkpoints/step-0128/adapter/adapter_model.safetensors)
- [資料與執行方法](fp16-v4/README.md)

這些是PEFT adapter，需原始底模，尚未合併為GGUF。

## 歷史與診斷

- [第一輪一般語料NF4試訓](REPORT.md)
- [第二輪校訂口語NF4試訓](REPORT-002.md)
- [第三輪本地7B教師資料](REPORT-003.md)
- [LoRA套用、梯度、量化與標籤診斷](DIAGNOSIS.md)

舊NF4比較屬另一精度分支，不和本輪FP16基準混用。來源、版本與原始授權保留於各資料目錄。
