# LoRA 無明顯改善的診斷

**結論：LoRA 確實有載入、參與運算，也有非零梯度。最優先的問題是先前NF4訓練／評測路徑已損失部分原模型能力；此外資料與訓練預算非常小，部分訓練案例本身也還沒學會。不能把原因簡化成沒套用LoRA，或直接認定多跑幾輪就會好。**

本輪僅診斷：兩次反向計算皆未建立或執行optimizer更新，沒有訓練新checkpoint、覆寫adapter或部署新模型。測試完成後已恢復原服務。

## 1. LoRA 是否真的套用：已確認

使用run-003原adapter，在同一份NF4底模與同一個輸入做受控切換：

| 檢查 | 結果 |
|---|---|
| 注入模組 | 全32層的q_proj、v_proj，共64個 |
| 檔案張量與記憶體權重 | 128個逐值完全相同 |
| active adapter | default，啟用、未merge、scale=2 |
| 可訓練參數 | 1,703,936，沒有意外可訓練的底模參數 |
| 開啟 vs 關閉 | 答案位置平均絕對logit差0.19734，最大15.05068 |
| 關閉後重跑 | 最大差0 |
| 啟用但暫時將B矩陣歸零 | 與關閉LoRA最大差0 |
| 還原B矩陣 | 與原本開啟結果最大差0 |
| 反向梯度 | 128/128有限且非零，底模梯度0 |

因此LoRA不只是檔案存在，確實進入前向與反向運算。這與PEFT所述的低秩更新形式一致，見 [PEFT LoRA文件](https://huggingface.co/docs/peft/v0.22.0/package_reference/lora)。權重增量的Frobenius norm約為對應底模矩陣的0.098%～0.167%，中位0.141%；這只能描述更新幅度，不能單獨斷言太小或品質一定不好。

證據：[adapter-structure.json](diagnostics-001/adapter-structure.json)、[functional-toggle.json](diagnostics-001/functional-toggle.json)、[gradient-check.json](diagnostics-001/gradient-check.json)。

**網頁的狀況不同：仍使用原本Q8 GGUF，沒有載入本次adapter。** 這是前三輪結果未證明改善而刻意未部署，並非評測漏載。原compose與models.ini均指向原模型，adapter也未merge或轉為GGUF。

## 2. 比資料量更優先的問題：NF4路徑已造成退化

先前幾輪是把同一個原始HF權重做bitsandbytes NF4 double quant，再做QLoRA與前後比較；網站則是原本Q8 GGUF。這兩條路徑不是同一個精度的底模。

本輪另外載入**同一份原始權重、同一HF架構、同一tokenizer與提示**，不量化，以FP32在GPU／CPU分配後推論，再用全GPU FP16驗證：

| 原文 | 舊NF4底模 | 原始權重FP32、FP16與線上Q8 |
|---|---|---|
| もう食べた？ | 已吃嗎？ | 已吃過了嗎？ |
| 今さら逃げろって？ | 現在才叫你跑？ | 現在才叫我跑？ |
| ナツに借りた本、返した？ | 借來的書還了嗎？ | 向夏借的書，還了嗎？ |

6個探針中，FP16與FP32 **6/6逐字一致**；FP16與Q8 **5/6逐字一致**，其餘一筆差在句尾「啦／吧」。這不是整體正確率，但至少兩個一直想靠微調修正的主要漏名／人稱錯誤，在未經NF4的原模型就不存在。

因此先前小LoRA同時在嘗試適應翻譯資料、補償NF4量化損失；不能只靠加資料或步數處理。也不能把先前NF4底模的24.11 chrF當成網站原Q8的實際分數。前三輪數字仍是該NF4分支內可重現的比較，但不能直接代表線上模型升級效果。

證據：[llama-q8.json](diagnostics-001/llama-q8.json)、[unquantized-fp32.json](diagnostics-001/unquantized-fp32.json)、[fp16-compatibility.json](diagnostics-001/fp16-compatibility.json)。這只證明本模型與這些案例有明顯差異，沒有宣稱所有NF4模型都會同樣退化，也沒有把這6句當成全面品質認證。

## 3. 資料與步數：確實是小型試訓，尚未證明學會目標行為

第三輪實際只有：

- 256列、212個不同日文原句；44列是同一句的另一種提示格式。
- 一個epoch，microbatch1、累積8，**32次optimizer更新**，不是256次更新。
- 真正譯文內容合計 **3,790 tokens**；原本4302個監督tokens還包含256個EOS與256個額外模板終止符。
- 上下文127列；單句教師44列；舊校訂回放85列。並不是256個獨立、高品質的角色推理情境。

固定同一集合重新量測，不以不同batch的loss冒充學習曲線：

| 固定集合 | 關閉LoRA loss | 開啟LoRA loss |
|---|---:|---:|
| 全256列訓練集 | 2.0943 | 1.7821 |
| 上下文訓練列 | 1.9688 | 1.7099 |
| 單句教師列 | 1.8597 | 1.6230 |
| 舊資料回放列 | 2.6501 | 2.1253 |
| 原32筆驗證 | 3.6545 | 3.0850 |

確實有學習，但提高參考答案的條件機率，不代表greedy輸出就會改成正確語意。抽查4個已訓練的角色情境、各有單句與上下文兩種版，共8個輸入，其中7個開啟LoRA後仍與底模逐字相同；「跟米歐借的傘」仍被說成「借給米歐」，另一例的引述者仍被指定錯。改變的那筆也沒有正確學到「反過來」的語意。

這支持「目前設定尚未充分學會這些目標行為」，但**尚無步數消融實驗能分開判定：增加步數、增加獨立資料、改變目標模組，哪一項有效**。不能直接宣布32步必定不足，更不能保證延長訓練會改善。固定train與validation loss都下降，也沒有證據足以把這次結果稱作已過擬合。

所有32次更新前的梯度norm都大於clip閾值1，但不能把這直接等同有效學習率縮小同樣倍數，因為使用Adam。r8、僅q/v是偏保守的容量設定；[官方指南](https://raw.githubusercontent.com/Tencent-Hunyuan/Hy-MT3/main/train/README.md)也提供q/k/v/o設定，但目前沒有證據證明rank或缺少k/o就是主要原因，先不一起改。

證據：[固定集合loss](diagnostics-001/fixed-set-loss.json)、[已訓練案例輸出](diagnostics-001/seen-training-generation.json)、[資料與歷史訓練統計](diagnostics-001/data-and-training-audit.json)。這8個輸入是針對性抽查，不是隨機估計的整體訓練正確率。

## 4. 發現的SFT細節與排除的假設

逐筆檢查256列，token化後的完整輸入前綴與單獨prompt完全一致，prompt labels也正確是-100。沒有只學到prompt、把答案全遮住或BPE邊界錯位的問題。

但是官方chat template在assistant EOS後還附 `<｜hy_place▁holder▁no▁8｜>`。原encoder將它也當成監督目標，每列多一個，合計256個。下一輪應只保留答案與EOS，EOS之後截斷或遮罩。這是需修正的訓練細節；它約佔原監督tokens的5.95%，不能單獨解釋所有語意錯誤。原前後loss皆用相同方式算，仍可比較，但不應宣稱完全只有答案與EOS。

**RoPE警告已排除為本次短序列差異的根因。** 原設定theta10000、alpha1000，看似不同於GGUF的11158840，但Hunyuan專用初始化與post-init確實把alpha套進去，得到11158839.925；實際逆頻率與GGUF對照最大差0。診斷過程曾把原始欄位差異列為懷疑，實測後撤回，沒有擅改模型RoPE。

證據：[rope-audit.json](diagnostics-001/rope-audit.json)、[GGUF metadata](diagnostics-001/gguf-metadata.json)。llama.cpp對此採相同公式，見 [固定版本轉換程式](https://raw.githubusercontent.com/ggml-org/llama.cpp/2bbde6cd1/conversion/hunyuan.py)。generic validator的警告不能直接當成模型實際沒使用alpha的證據。

## 5. 下一輪的具體決定

**先停止NF4方案，不直接加大量資料或開長訓練。下一輪先用未量化FP16、修正EOS遮罩，做小集合的學習能力檢查。**

硬體可行性已測：FP16底模、FP32 LoRA，在1070上對目前最長277-token樣本完成一次反向計算，loss有限，128/128梯度有限且非零；約1.12秒，PyTorch峰值allocated **3854.50MiB（約3.76GiB）**。這不是整張卡總用量，也還不是完整epoch與optimizer步進的穩定性測試，但有明確餘裕可作下一步驗證。正常FP16 LoRA不能直接照抄會將底模轉回FP32的k-bit準備流程，需先凍結底模再注入LoRA。

建議依序進行，而不是同時改所有參數：

1. **基準與標籤先修正**：固定同一checkpoint/tokenizer；未量化FP16底模先跑原24筆、6探針與上下文檢查，建立新的基準；答案保留EOS、遮罩後續模板符。先與線上Q8確認關鍵語意一致。
2. **小集合sanity fit**：取16個再覆核的姓名／借還／引述／否定例子，不含任何保留測試句。先維持r8、alpha16、q/v、lr2e-5、batch1／累積8；在0、16、32、64步保存固定訓練與驗證輸出。這是故意測能否學會小集合，不作正式品質結論。若訓練例句本身都不改善，就不擴大資料。
3. **通過後才測步數**：固定同一資料與設定，於32／64／128次更新保存adapter、optimizer與scheduler狀態，按獨立語意驗證選checkpoint，不能只看loss或反覆拿6個已知句調參。先不要同步增加rank、換資料、換prompt。
4. **最後才擴資料／容量**：若能學會訓練集但獨立場景不進步，再補不同名字與不同主客體組合、保留未知名字與整段未見場景；必要時才單獨比較q/k/v/o或更高rank。chrF保留作輔助，另看姓名保留、方向、否定與漏譯。

舊adapter掛到FP16上時，6個探針仍與FP16底模相同，沒有出現額外收益；不因恢復精度就宣稱舊LoRA變成有效升級。需要以新基準重新判斷。此輪沒有執行上述新訓練，所有診斷optimizer更新數皆0。

## 檔案、完整性與服務

腳本：diagnose_runtime_baseline.py、diagnose_lora.py、inspect_gguf_metadata.py、inspect_rope.py、diagnose_fp16.py。診斷JSON均在 diagnostics-001/；訓練集與原adapter將再次核對雜湊，保留原run-001～003結果，不覆蓋歷史資料。

原本網頁1.8B／7B服務已恢復；最終連線結果見 diagnostics-001/service-restoration.json。新方案沒有部署，網站目前不會偷偷套用試驗adapter。

補充界線：此處『夏』是模型對ナツ的轉寫，沒有角色表不能保證正式譯名；可確認的是名字與借入來源未被省掉。目前因果定位在NF4量化／執行分支，尚未進一步拆開4bit表示誤差與bitsandbytes內核效應。FP16只完成推論與一次反向相容性測試，未宣稱完整epoch、optimizer或長期穩定性已驗證。

後續更新：本診斷提出的FP16方案已完成。16句在64步通過核心語意檢查，固定資料32／64／128步比較見 [REPORT-004-FP16.md](REPORT-004-FP16.md)。
