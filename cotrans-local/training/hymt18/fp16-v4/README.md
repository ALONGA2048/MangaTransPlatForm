# FP16 第四輪實驗

本輪固定原始1.8B checkpoint、未量化FP16底模與FP32 LoRA，r8、alpha16、q/v、dropout0.05、lr2e-5、microbatch1、累積8。使用GradScaler（初始scale256），記錄實際成功的optimizer更新數，溢位跳過不計入32／64／128步。

資料與通過條件已在執行前保存於 preregistered-plan.json；不因看到結果而放寬。小集合16句包含名字、借入／借出、轉交、否定、引述及誰對誰採取行動的情境，都是先前已篩選的合成對話，非原測試句。使用同一固定集合的loss與逐句語意檢查，要求全部核心事實、人名及方向正確，loss較基準至少下降20%，才能進入正式步數比較。這是小集合擬合檢查，不是泛化品質分數。

小集合與正式實驗各自從乾淨底模及全新LoRA開始，不共用訓練好的adapter。正式資料固定256列、212個不同原文，和前輪相同文字內容；不在32／64／128步之間更換資料、rank、學習率或prompt。256列一個epoch是32次更新，因此32／64／128步分別相當於1／2／4個epoch。

修正SFT標籤：驗證token化prompt為完整序列前綴，prompt labels全部-100；僅答案與第一個assistant EOS參與loss，EOS之後的模板標記直接截斷。原始JSONL與舊checkpoint沒有覆寫。程式會逐列輸出label-audit.json。

主要評測保留原24筆測試、6個探針、32筆驗證，另列原10筆上下文檢查。驗證loss使用修正標籤後的定義，不能直接和舊版含額外模板符的絕對loss比較。chrF使用原本參考答案；它是字元重合，非正確率。原測試已在前輪看過，是已知問題回歸，沒有宣稱盲測。

速度用相同HF FP16程式、batch1、greedy、repeat penalty1.05、最多96個新tokens，固定暖機排除。統計主要30次請求的本地生成耗時（含token化、prefill、解碼，含EOS token），不混入驗證loss或10筆上下文生成時間。正式step0會停用LoRA；後續步數是未合併的啟用LoRA。不是網頁OCR／排版端到端測速。小集合初始baseline使用全零B的adapter，與停用數學結果相同；它的耗時不作正式速度結論。

每個checkpoint保留adapter、optimizer、constant-LR scheduler、GradScaler及RNG狀態，便於恢復與核對實際更新步數。資料與checkpoint均在本機，不會自動替換網頁模型。

腳本：prepare_fp16_v4.py、fp16_lab.py、train_fp16_v4.py、review_fp16_sanity.py。小集合輸出在 ../sanity-fp16-001/，正式輸出在 ../run-004-fp16/（僅通過gate後建立）。

執行結果：小集合64步通過，已完成正式32／64／128步與重新載入核對，見 [完整報告](../REPORT-004-FP16.md)。統一重新載入測速另用相同3個代表性暖機請求，取代原評估過程的暫定速度作正式比較；原測速資料仍保留。
