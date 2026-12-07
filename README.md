# Nova Avatar (Jetson Orin 版本)

Nova Avatar 是即時對話數位人系統。瀏覽器透過 WebRTC 傳送麥克風音訊，後端依序完成語音端點偵測、語音轉文字、模型回答、語音合成與數位人渲染，再把影音、字幕與看板送回瀏覽器。**Web 控制台**（`/`）負責管理設定、額度與對話驗證，`/stage.html` 是專注互動的**數位人演播舞台**。

本分支專為 **NVIDIA Jetson AGX Orin**（ARM64、JetPack 7／L4T R39.2.1、CUDA 13.2、cuDNN 9、Python 3.11）移植與優化，支援將 Orin 作為**常駐數位人助理 Server**（`:8010` HTTPS 單一入口），供同一區網或 Tailscale VPN 內的電腦、平板與手機使用。

> 本專案由 Kedreamix/Linly-Talker-Stream 衍生，現由 HongXian0903 獨立維護。
> 上游與第三方來源見 [NOTICE](NOTICE) 和 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## 目錄

- [最近更新紀錄](#最近更新紀錄)
- [專案說明](#專案說明)
  - [目前版本功能](#目前版本功能)
  - [系統架構](#系統架構)
  - [Jetson 優化與已知限制](#jetson-優化與已知限制)
  - [使用的模型與授權邊界](#使用的模型與授權邊界)
- [系統安裝與環境建置](#系統安裝與環境建置)
  - [系統需求](#系統需求)
  - [步驟 1：建置 Python／CUDA 環境與前端](#步驟-1建置-pythoncuda-環境與前端)
  - [步驟 2：編譯 llama.cpp](#步驟-2編譯-llamacpp)
  - [步驟 3：準備模型、素材與本機金鑰（不入 Git）](#步驟-3準備模型素材與本機金鑰不入-git)
  - [步驟 4：產生多 SAN HTTPS 憑證](#步驟-4產生多-san-https-憑證)
- [使用與維運流程](#使用與維運流程)
  - [對話與額度保護執行流程](#對話與額度保護執行流程)
  - [從啟動服務到跨裝置使用](#從啟動服務到跨裝置使用)
  - [啟動模式對照與日常維運](#啟動模式對照與日常維運)
  - [進階能力與日常操作](#進階能力與日常操作)
  - [驗證與防漏檢查流程](#驗證與防漏檢查流程)
- [資料夾結構](#資料夾結構)
- [文件與授權標註](#文件與授權標註)

---

## 最近更新紀錄

- **2026-12-07**：完成主線同步與多項安全、穩定與延遲優化：強化 MuseTalk UNet 與數位人資產 `weights_only=True` 安全載入並將臉部座標轉為 JSON；導入每日日誌輪替、共用原子寫入與 `scripts/prune-trash.py` 回收清理；知識庫支援動態切塊大小與逐庫忙碌狀態，並為 Vite 前端拆分 vendor chunks；統一為純串流回覆模式（移除 `legacy` 模式），搭配前處理並行、計時語意等待與首句精簡規則降低首音延遲；移除未維護／非商用歷史引擎（`Wav2Lip`、`ER-NeRF`、`TalkingGaussian`、`UltraLight`、`FunASR`）與未使用的 `zh-CN` 語系檔，僅保留 **MuseTalk（含預錄呈現）**、**faster-whisper**、**Edge TTS** 與 **Google Cloud TTS**。
- **2026-12-02**：新增具備**伺服器端憑證隔離**的 opt-in **雲端 LLM API（OpenAI 相容）** 支援（見 [ADR-0023](docs/adr/0023-allow-credentialed-cloud-llm-via-openai-api.md)）：於 `src/llm/cloud_presets.py` 與控制台提供 8 組預設（Google Gemini AI Studio、Groq、OpenRouter、Cerebras、Mistral、DeepSeek、OpenAI 及自訂 Base URL），透過受保護的 `config/llm.env`（範本 [llm.env.example](config/llm.env.example)）或環境變數讀取金鑰而不暴露於瀏覽器與 `runtime_overrides.yaml`；強化切換探測驗證、Ollama 專用請求欄位淨化、`stream_options` 自動降級與對話輪次 `429/401/404` 錯誤隔離，並同步更新 [API 申請與匯入教學](docs/api-setup-guide.md)。
- **2026-12-02**：重構控制台「**知識庫與工作台**」同頁分頁工作區（以分頁隔開 `KnowledgeSettings.vue`「知識庫檢索」與 `KnowledgeWorkbench.vue`「知識庫工作台」，保留 `@catalog-updated` 自動同步）並將「**即時氣象查詢**」移入「**系統偏好與自訂**」；完成 **Google Cloud TTS** 本機即時預扣搭配 BigQuery Cloud Billing Export 向上自動對齊（移除人工校正表單及未使用的 `Instant Custom Voice`／`其他未分類階級`），全面移除 **Matcha-TTS** 引擎與「語音蒸餾與微調工作台」，並新增 [API 申請與匯入教學](docs/api-setup-guide.md)。
- **2026-12-01**：完成 Haystack + Qdrant 知識庫審查修復：解除 `KnowledgeService` 冷啟動鎖定競爭、於工作台開啟（`?ensure=1`）、啟用角色檢索與 `VoiceTurnSession.prepare()` 觸發非阻塞嵌入預熱、修復 `KnowledgeSettings.vue` 按需待命期間隱藏知識庫與封鎖測試的問題，並抽離共用設定／封存／驗證工具與同步文件。
- **2026-12-01**：將知識庫檢索由獨立 Docker Compose 外部服務全面替換為後端內嵌 **Haystack + Qdrant** 本機磁碟向量儲存（`data/knowledge/`）搭配按需啟動的純 CPU `Owned llama-server --embedding`（`-ngl 0`、`models/knowledge/`），於控制台新增「**知識庫工作台**」（`KnowledgeWorkbench.vue`，支援 `.txt`/`.md`/`.pdf`/`.docx` 上傳、線上筆記編輯、Chunks 預覽、檢索測試與 GGUF 嵌入模型管理）並保留逐角色 `strict_grounding` 確定性拒答、`2.0 秒`檢索預算與舊版知識庫拒答設定一次遷移（見 [ADR-0022](docs/adr/0022-use-embedded-haystack-qdrant-knowledge.md) 與 [knowledge.md](docs/knowledge.md)）。
- **2026-12-01**：新增 opt-in **Google Cloud TTS** 雲端雙語語音合成引擎（伺服器端 Service Account 憑證隔離、`cmn-TW`／`en-US` 動態聲線自選與語速調整，並內建本地每月免費額度護欄：剩餘 ≤ 20% 控制台預警、≤ 5% 依階級硬性停用、可選超額開關與 US Pacific 跨月自動重置，見 [ADR-0021](docs/adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)）；同步補強 `.gitignore`（全面排除憑證與 `.scratch/`）、移除遠端追蹤的 `.scratch/` 暫存檔、強化 `scripts/check-integration.py` 防漏檢查，並重構 `README.md` 與架構／模型說明文件。
- **2026-11-25**：根治 **Matcha-TTS** `zh-tw-hsiaochen-edge` 疊音與短句異常（移除訓練句首尾靜音填充、改採分桶無零填充裁切、凍結 `proj_w` 與 `decoder.down_blocks[0][0]`、加入非 CJK `mu_x` 與雙向 L2-SP 錨定並以 3 步 ODE + WiSE-FT `α=0.65` 匯出），同步更新 `tools/tts-distill/`、訓練工作台預設配方與 `eval_stability.py` 評測工具。
- **2026-11-24**：修復離線 **Matcha-TTS** 台灣語音疊音與跳字問題，並將穩定訓練與匯出配方同步至控制台訓練工作台預設值與 ONNX 匯出工具；補齊 Matcha-TTS MIT 授權標註與文字正規化對齊。
- **2026-11-23**：整合離線 **Matcha-TTS CPU 語音合成引擎**、中英雙語蒸餾微調流程（`tools/tts-distill/`）與控制台「**Matcha-TTS 語音蒸餾與微調工作台**」，並移除舊版高顯存本機 TTS 後端。

---

## 專案說明

### 目前版本功能

#### 核心對話與語音互動
- **全鏈路即時對話**：支援**免按對話模式**、按住說話與**插話**；數位人發話期間會**收音暫停**（由伺服器推送的**發話狀態事件**控制），使用者按下麥克風即可打斷。
- **伺服器端端點與輪次編排**：Silero VAD 判定發話邊界（說完靜音 300 ms 送出），由伺服器單獨擁有**輪次編排**，取消或斷線後以**輪次隔離**丟棄舊內容。
- **回答分成口語與看板**：單一 LLM（預設本機 `llama-server`／Ollama，亦支援透過 `config/llm.env` 憑證隔離切換至 Gemini、Groq、OpenRouter、Cerebras、Mistral、DeepSeek、OpenAI 等雲端 OpenAI 相容端點，見 [ADR-0023](docs/adr/0023-allow-credentialed-cloud-llm-via-openai-api.md)）依可編輯的**回覆規則**決定直接口述，或分流為「**口語摘要**＋**看板回覆**」條列，並以實際播放進度進行**輪次提交**。
- **回覆語音串流**：系統統一採用**回覆語音串流**模式，邊生成邊於**完整語意邊界**切分合成語音（可於控制台即時調整語意等待秒數），並透過前處理並行與首句精簡規則縮短首音延遲。

#### 語音合成（TTS）與雲端額度護欄
- **雙引擎可選架構**：
  1. **Edge TTS**（`edgetts`）：免憑證雲端語音（透過 `EdgeConnectionPool` 連線重用，支援 `zh-TW`／`en-US` 聲線，僅供內部 POC）。
  2. **Google Cloud TTS**（`googletts`，opt-in）：透過伺服器端 Service Account JSON（`NOVA_GOOGLE_TTS_CREDENTIALS`／`config/google_tts.env`）與零新增依賴 REST v1 呼叫 Google Cloud TTS，支援動態拉取 `/v1/voices` 雙語自選聲線（`cmn-TW-*`／`en-US-*`）與語速（`speakingRate`）。
- **雲端語音額度護欄**：依 6 種活躍模型階級（`Standard`／`WaveNet` 400 萬字/月；`Neural2`／`Polyglot`／`Chirp 3: HD`／`Studio` 100 萬字/月）於每次請求前原子性即時預扣字元至 `data/tts_quota/google_tts_usage.json`，並以 BigQuery Cloud Billing Export 自動向上對齊雲端帳單，以 **US Pacific（`America/Los_Angeles`）每月 1 日**重置：
  - **剩餘 ≤ 20%**：後端記警告並僅在控制台與設定頁顯示持續性黃色警戒橫幅（不暴露於訪客舞台）。
  - **剩餘 ≤ 5%**：未開啟超額選項前依模型階級個別硬性停用；可於控制台手動開啟「允許超過免費額度」（跨月重置自動復歸關閉）或手動鎖定特定階級。

#### 數位人呈現、演播場景與多語系
- **數位人呈現方式**：支援 **預錄呈現**（Phase A 商用基線預設以預錄的待機與說話影片呈現動作，對話語音即時合成）與 **MuseTalk 即時嘴型**（FP16 TensorRT UNet + TAESD，可隨時於控制台切換）。
- **綠幕去背與演播場景**：綠幕數位人在後端即時去背合成至共用**舞台背景**（圖片、GIF、循環影片），講話中亦可切換背景。
- **舞台語系**：每場舞台對話可獨立切換「繁體中文」或「English」，同步涵蓋舞台介面、語音辨識、回覆文字與語音，不影響控制台或其他場次。
- **舞台歡迎詞、推薦提問與兩階段閒置重置**：支援客製舞台歡迎詞、`welcome_speak` 開嗓語音與 0–4 題訪客推薦提問；回答結束閒置達設定秒數（預設 10 秒，可調 3–300 秒）清除字幕／看板並保留記憶，閒置達 120 秒後執行**場次完整清空**。

#### 知識庫、附件、天氣、安全與維運
- **對話附件與舞台文字輸入**：支援上傳 PDF 或圖片進行多輪追問，逐輪勾選**本輪參考附件**；舞台可開啟文字與附件輸入框。
- **中央氣象署天氣查詢（內建工具）**：兩階段輕量天氣閘門（一般對話 0 ms 額外延遲），於控制台「**設定 → 系統偏好與自訂**」設定場域預設地點並測試查詢，亦支援對話臨時地點查詢（需於 `config/cwa.env` 設定 `NOVA_CWA_API_KEY`）。
- **本機知識庫檢索與嚴格依據拒答模式（Haystack + Qdrant）**：後端內嵌 **Haystack + Qdrant** 本機磁碟向量儲存（`data/knowledge/`）與按需啟動之純 CPU `Owned llama-server --embedding`（`-ngl 0`、`models/knowledge/`），整合於控制台「**設定 → 知識庫與工作台**」同頁操作：上半部「**知識庫檢索**」（`KnowledgeSettings.vue`）設定逐角色知識範圍、**嚴格依據拒答模式**（`strict_grounding`）與自訂拒答訊息，下半部「**知識庫工作台**」（`KnowledgeWorkbench.vue`）管理知識庫、`.txt`/`.md`/`.pdf`/`.docx` 文件、Chunks 與嵌入模型（`2.0 秒`檢索預算，見 [ADR-0022](docs/adr/0022-use-embedded-haystack-qdrant-knowledge.md) 與 [knowledge.md](docs/knowledge.md)）。
- **`:8010` 單一入口、單一活躍舞台與管理者邊界**：正式 Server 模式統一由 `:8010` HTTPS 提供靜態 `web/dist`、API 與 WebRTC；支援單一管理者密碼／PIN + HMAC `HttpOnly` Cookie 驗證（5 次失敗鎖定 60 秒）與跨裝置舞台接管（[ADR-0020](docs/adr/0020-single-active-stage-takeover-and-session-guard.md)）。
- **前端 XSS 與 Git 憑證防漏**：控制台 Markdown 經 **DOMPurify** 消毒、獨立舞台看板採純 DOM `textContent` 組裝；`.gitignore` 與 `scripts/check-integration.py` 自動阻擋追蹤 `.env`、憑證 JSON 或私鑰／API Token。

### 系統架構

```mermaid
flowchart LR
    Device["桌機 / 平板 / 手機<br/>(:8010 HTTPS 單一入口)"] -->|WebRTC 音訊 / 控制| VAD["Silero VAD"]
    VAD --> STT["STT<br/>faster-whisper"]
    STT --> Gate{"天氣 / 本機知識庫 (Haystack + Qdrant)<br/>/ 附件上下文"}
    Gate --> LLM["LLM<br/>Owned llama-server (CUDA) / 雲端 API (opt-in)"]
    LLM --> TTS["TTS<br/>Edge TTS / Google Cloud TTS (雲端額度護欄)"]
    TTS --> Avatar["數位人<br/>MuseTalk / 預錄呈現"]
    Avatar --> Scene["綠幕去背與舞台背景"]
    Scene -->|WebRTC 影音、字幕、看板、事件| Device
```

正式 Server 模式由 `aiohttp` + `aiortc` 在 `:8010` 單一入口提供全部前端靜態頁面（`web/dist`）、HTTP API 與 WebRTC；僅在開發前端 UI 時才另開 Vite（`:3000`）。完整資料流與原始碼對照見 [系統架構](docs/architecture.md) 與 [ADR 目錄](docs/adr/)。

### Jetson 優化與已知限制

| 項目 | 做法 |
| --- | --- |
| 嘴型推論與解碼 | MuseTalk UNet FP16 TensorRT engine + TAESD 近似解碼；失敗時自動回退 PyTorch UNet 與原 VAE（[realtime-avatar.md](docs/realtime-avatar.md)） |
| 輸出與嘴型銜接 | 直式 720×1280、25 fps、batch 8；**嘴型連續控制**、待機相位對齊與 4–6 影格**回答收尾穩定**（[config_jetson.yaml](config/config_jetson.yaml)） |
| 語音辨識與 LLM | CUDA 13.2 + SM 8.7 原生編譯 CTranslate2 與 llama.cpp v0.5.0（`GGML_CUDA=ON`）；`torch.cuda.mem_get_info()` 作為顯存規劃 fallback（[jetson-orin.md](docs/jetson-orin.md)） |
| CPU 爭用與緩衝 | 啟動腳本與 `systemd` unit 限制 OpenMP／OpenBLAS／MKL／OpenCV 執行緒為 1；瀏覽器接收端抖動緩衝目標 160 ms（[replyPlayout.js](web/src/replyPlayout.js)） |
| 單一活躍舞台 | `max_session: 1` 搭配跨裝置佔用／接管，避免多路並發爭搶 Orin GPU（[ADR-0020](docs/adr/0020-single-active-stage-takeover-and-session-guard.md)） |
| 知識庫與天氣 | 內嵌 Haystack + Qdrant 本機磁碟向量儲存搭配按需啟動純 CPU `Owned llama-server --embedding`（`-ngl 0`），與單角色輕量天氣閘門（[knowledge.md](docs/knowledge.md)、[ADR-0019](docs/adr/0019-single-role-weather-tool-on-jetson.md)、[ADR-0022](docs/adr/0022-use-embedded-haystack-qdrant-knowledge.md)） |

- **已知限制**：即時 MuseTalk 模式下 2026-09-30 短測試兩輪首音延遲為 6.85 秒與 4.48 秒（未達 2.5 秒目標），且 1080×1920 綠幕背景合成中位數 35.3 ms（超過 30 ms 預算）；Phase A 商用交付基線預設改採**預錄呈現**（`prerecorded`）。
- **對外商業銷售阻礙（Blocking）**：內部 POC 可暫用 Edge TTS 與測試角色 `musetalk_1`，對外商售前必須依 [商用交付前合規與授權檢查清單（Phase A）](docs/commercial-release-checklist.md) 替換為授權明確的商用 TTS 引擎（如完成授權與契約評估之本地／雲端方案）及自有肖像／聲音授權之預錄素材。

### 使用的模型與授權邊界

以下為 Phase A 商用審查基線（[config_commercial.yaml](config/config_commercial.yaml)）與目前 Jetson Orin 執行環境之預設組合（[config_jetson.yaml](config/config_jetson.yaml) 保留 `LFM2.5-2.6B-Q4_K_M` 與 `faster-whisper base` 的**出廠預設設定**，控制台變更則保存於不入 Git 的 `config/runtime_overrides.yaml`）：

| 環節 | 模型／引擎 | 位置與說明 | 授權依據（見 [docs/models.md](docs/models.md) 與 [checklist](docs/commercial-release-checklist.md)） |
| --- | --- | --- | --- |
| 語言與視覺模型（LLM） | **Gemma-4-E2B QAT q4_0**（含 `mmproj`） | `llama/gemma-4-E2B_q4_0-it.gguf` + `llama/gemma-4-E2B-it-mmproj.gguf`（CUDA `llama-server`） | 官方模型卡標示 Apache-2.0（固定 revision `675cff42a74c774d6cb76f76d8eacb49b48c9b93`） |
| 語音轉文字（STT） | **faster-whisper `small`**（CUDA） | `models/whisper-small/`（`language: auto` 或 `zh`，輸出繁體中文） | MIT（OpenAI Whisper + faster-whisper） |
| 語音端點偵測（VAD） | **Silero VAD**（CUDA / CPU） | `silero-vad` 套件內附 JIT 模型（靜音 300 ms 判定發話結束） | 套件標示 MIT；隨附權重尚未獨立稽核 |
| 語音合成（TTS） | **Edge TTS ／ Google Cloud TTS（opt-in）** | Edge TTS 預設 `zh-TW-HsiaoChenNeural`；Google Cloud TTS 選用 `cmn-TW-*`／`en-US-*` 並由 BigQuery 帳單與額度護欄控管 | `edge-tts` LGPLv3（僅限 POC）；Google Cloud TTS 須由營運主體自備 GCP 專案、憑證並遵守 Google Cloud 條款（[ADR-0021](docs/adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)） |
| 數位人呈現 | **`prerecorded`（預錄呈現，Phase A 基線）**／MuseTalk v1.5 | 預錄待機／說話影片或 `models/musetalk/` + FP16 TensorRT UNet + TAESD | MuseTalk 程式碼 MIT（TME）；TAESD MIT；權重未逐項稽核（測試角色 `musetalk_1` 僅限 POC） |
| 知識庫檢索與嵌入 | **Haystack + Qdrant** + CPU 嵌入 GGUF（選用） | `data/knowledge/` 本機磁碟索引；`models/knowledge/`（推薦 `bge-m3-f16.gguf`，由 `-ngl 0` `llama-server` 載入） | `haystack-ai`／`qdrant-haystack` Apache-2.0；`pypdf` BSD-3-Clause；`python-docx` MIT；嵌入模型權重未在本 repo 獨立稽核（[knowledge.md](docs/knowledge.md)） |

> 本機 `llama/` 與 `models/` 另可切換 Whisper `large-v3-turbo`／`base`、`LFM2.5`、`Granite-4.2-3B`、`Ministral-3-3B`、`Qwen3.5` 等（`config_commercial.yaml` 排除含年營收門檻之 `LFM2.5` 與未稽核之 `Qwen3.5`）。歷史版本曾附帶的 **Wav2Lip** 已自本專案移除（僅限 **Research / Non-commercial**，嚴禁納入商用發行）。完整清單見 [使用的模型](docs/models.md)。

---

## 系統安裝與環境建置

### 系統需求

- **硬體**：NVIDIA Jetson AGX Orin 64GB／32GB（或相容 Orin 模組）。
- **作業系統與 CUDA**：Ubuntu 24.04 LTS（aarch64）、JetPack 7 / L4T R39.2.1、CUDA Toolkit 13.2（`/usr/local/cuda`）、cuDNN 9（勿將 CUDA 13 流程直接套用於 JetPack 6）。
- **工具鏈**：Python 3.11（[uv](https://docs.astral.sh/uv/) 管理）、Node.js 22 與 npm。
- **系統套件**：

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg ninja-build cmake build-essential libopenblas-dev pkg-config lsof openssl
```

- **網路與 HTTPS**：Edge TTS 與 Google Cloud TTS 需要對外網路；跨裝置開啟麥克風建議安裝 `mkcert`（未安裝時腳本會改用 `openssl` 產生本地 Root CA）。

### 步驟 1：建置 Python／CUDA 環境與前端

```bash
git clone --branch jetson-orin https://github.com/s0966066980/nova-avatar.git
cd nova-avatar
bash scripts/setup-jetson.sh
```

亦可執行 `bash scripts/setup-env.sh musetalk`（偵測到 Jetson 後會自動轉交 `setup-jetson.sh`），依序完成 ARM64 CUDA 13.2 原生 CTranslate2 編譯、Python 3.11 `.venv` 與 PyTorch 2.11 cu130 安裝、cuSPARSELt metadata 修正、依賴同步、前端 `web/dist` 建置與 `scripts/check-cuda.py` 自檢。

### 步驟 2：編譯 llama.cpp

```bash
bash scripts/build-jetson-llama.sh
```

以 `GGML_CUDA=ON` 與 SM 87 編譯 llama.cpp v0.5.0（置於 `.local/jetson/llama.cpp/`）。可用 `NOVA_BUILD_JOBS=4` 降低並行度；加上 `--download-model` 可下載預設模型並驗證 SHA-256。

### 步驟 3：準備模型、素材與本機金鑰（不入 Git）

模型權重、TensorRT engine、角色素材與外部憑證不納入 Git，全新 checkout 需依下表準備：

| 項目 | 本機位置 | 準備方式 |
| --- | --- | --- |
| LLM 與視覺投影（預設 Gemma-4-E2B） | `llama/` | 下載 `gemma-4-E2B_q4_0-it.gguf` 與 `gemma-4-E2B-it-mmproj.gguf`（見下方指令） |
| 語音辨識（預設 `whisper-small`） | `models/whisper-small/` | 準備 CTranslate2 格式 Whisper `small`（`base` 可於首次執行自動下載） |
| 數位人角色素材 | `data/avatars/musetalk_1/` | 預設角色（含 `prerecorded/` 待機與說話影片素材） |
| 知識庫嵌入 GGUF（選用） | `models/knowledge/` | 於控制台「設定 → 知識庫與工作台」一鍵下載建議模型（預設 `bge-m3`）或自行放入 `.gguf` |
| MuseTalk 與即時嘴型權重（即時模式用） | `models/musetalk/`、`models/sd-vae/`、`models/face-parse-bisent/` | `bash scripts/download_musetalk_weights.sh` |
| TAESD 與 TensorRT UNet（即時模式用） | `.local/jetson/taesd/`、`.local/jetson/musetalk-unet-fp16.engine` | 下載 TAESD（見下方指令），並依 [realtime-avatar.md](docs/realtime-avatar.md#本機檔案) 建置 engine |
| CWA 天氣 API 金鑰（選用） | `config/cwa.env` | 複製 `config/cwa.env.example` 為 `config/cwa.env`，寫入 `NOVA_CWA_API_KEY=<氣象署授權碼>`（`chmod 600`），步驟見 [API 申請與匯入教學](docs/api-setup-guide.md#二中央氣象署-cwa-opendata-api-申請與匯入) |
| Google Cloud TTS 憑證（選用） | `config/google_tts.env` | 複製 `config/google_tts.env.example` 為 `config/google_tts.env`，將 `NOVA_GOOGLE_TTS_CREDENTIALS=` 設為 GCP **Service Account JSON** 實體路徑（禁止 symlink，`chmod 600`）；另可選填 `NOVA_GOOGLE_TTS_BILLING_TABLE=` 啟用 BigQuery 雲端帳單額度對齊，完整教學見 [API 申請與匯入教學](docs/api-setup-guide.md#一google-cloud-tts-api-申請與匯入含-bigquery-帳單對齊) |
| 雲端 LLM API 金鑰（選用） | `config/llm.env` | 複製 `config/llm.env.example` 為 `config/llm.env`（`chmod 600`），依供應商設定 `NOVA_GEMINI_API_KEY`、`NOVA_GROQ_API_KEY`、`NOVA_OPENROUTER_API_KEY`、`NOVA_CEREBRAS_API_KEY`、`NOVA_MISTRAL_API_KEY`、`NOVA_DEEPSEEK_API_KEY`、`NOVA_OPENAI_API_KEY` 或 `NOVA_LLM_API_KEY`，步驟見 [API 申請與匯入教學](docs/api-setup-guide.md#2-雲端-openai-相容-llmopt-in採伺服器端-configllmenv-憑證隔離) |

```bash
# 1. 下載 Gemma-4-E2B QAT q4_0 GGUF 與多模態 mmproj（固定版本）
uvx --from huggingface_hub hf download google/gemma-4-E2B-it-qat-q4_0-gguf \
  gemma-4-E2B_q4_0-it.gguf gemma-4-E2B-it-mmproj.gguf \
  --revision 675cff42a74c774d6cb76f76d8eacb49b48c9b93 \
  --local-dir llama

# 2. 若需即時 MuseTalk 嘴型，下載 TAESD 輕量解碼器
uvx --from huggingface_hub hf download madebyollin/taesd \
  config.json diffusion_pytorch_model.safetensors README.md \
  --revision 614f76814bbe30edbe2e627ace1c2234c81a2c0e \
  --local-dir .local/jetson/taesd
```

> [!CAUTION]
> 請將所有 `.env` 與 GCP Service Account `.json` 設為 `chmod 600`，切勿提交至版本控制。專案已透過 [.gitignore](.gitignore)（排除 `*.env`、`config/*.json`、`secrets/`、`*service-account*.json` 等）與 [check-integration.py](scripts/check-integration.py) 自動阻止秘密檔入庫。

### 步驟 4：產生多 SAN HTTPS 憑證

瀏覽器在非 `localhost` 來源開啟麥克風與 WebRTC 音訊必須使用受信任的 HTTPS：

```bash
bash scripts/create_ssl_certs.sh
# 若需額外指定網域或 Tailscale Host：
# bash scripts/create_ssl_certs.sh --host orin.tailnet.ts.net
```

檢查已簽入位址：

```bash
hostname -I
openssl x509 -in ssl_certs/localhost.crt -noout -ext subjectAltName
```

---

## 使用與維運流程

### 對話與額度保護執行流程

```mermaid
sequenceDiagram
    participant U as 訪客舞台 / 控制台
    participant S as VoiceTurnSession (:8010)
    participant M as VAD / STT / LLM
    participant G as TTS + 額度護欄
    participant A as 數位人與背景合成
    U->>S: WebRTC 使用者發話串流
    S->>M: Silero 切段 → STT → 品質閘門 → 上下文/天氣/本機知識庫 → LLM
    M-->>S: 可播回覆片段（或完整回覆）
    alt 使用 Google Cloud TTS
        S->>G: 檢查階級剩餘額度並預扣 len(text)
        G-->>S: 剩餘 ≤ 20% 通知控制台警戒；≤ 5% 且未開超過則阻斷 (google_tts_quota_exceeded)
    end
    G-->>A: 16kHz PCM → 數位人嘴型/預錄 + 綠幕合成
    A-->>U: WebRTC 音訊主時鐘播放與輪次提交
```

### 從啟動服務到跨裝置使用

1. **前置檢查與啟動常駐服務**（約需 15–30 秒完成 CUDA 檢查與模型預熱）：
   ```bash
   bash scripts/jetson-service.sh check
   # 若背景執行系統級 ollama 且未使用外部 Ollama LLM，可先停止釋放統一記憶體：
   # bash scripts/jetson-service.sh stop-ollama
   bash scripts/jetson-service.sh install --start --linger
   bash scripts/jetson-service.sh health
   # 確認輸出 {"code": 0, "ready": true, "model_ready": true, ...}
   ```
2. **在客戶端裝置匯入 Root CA 信任**（只傳 `ssl_certs/rootCA.crt` 或 `rootCA.pem`，**切勿傳送 `*.key`**；詳見 [https-device-trust.md](docs/https-device-trust.md)）：
   - **Windows**：雙擊 `rootCA.crt` →「本機電腦」→「受信任的根憑證授權單位」→ 重開瀏覽器。
   - **macOS**：雙擊 `rootCA.crt` 加入鑰匙圈 → 設為「永遠信任」。
   - **iPhone / iPad**：先於「VPN 與裝置管理」完成描述檔安裝，再到「關於本機 → 憑證信任設定」開啟完全信任。
   - **Android**：設定 → 安全性 → 從儲存空間安裝 → CA 憑證 → 選取 `rootCA.crt`。
3. **跨裝置開啟介面**（將 `<orin-host>` 換成 Orin IP 或 Tailscale 位址）：
   - **訪客／主要互動舞台**：`https://<orin-host>:8010/stage.html`（支援免按對話、插話、對話附件、文字輸入、雙語切換與跨裝置接管）。
   - **Web 控制台（管理與驗證）**：`https://<orin-host>:8010/`（若設定 `NOVA_ADMIN_PASSWORD` 會先顯示登入框）。

### 啟動模式對照與日常維運

> **請勿同時啟動 `nova-avatar.service` 與 `start-jetson.sh`**，兩者皆使用 `:8010`。切換至前景模式前請先執行 `bash scripts/jetson-service.sh stop`。

#### 方式 A：常駐服務與單一入口（`:8010`）

```bash
bash scripts/jetson-service.sh status    # 檢視服務與健康狀態
bash scripts/jetson-service.sh health    # 檢查 https://127.0.0.1:8010/health
bash scripts/jetson-service.sh logs      # 即時追蹤 journald 日誌
bash scripts/jetson-service.sh restart   # 更改設定、憑證或重建 web/dist 後重啟
bash scripts/jetson-service.sh stop      # 停止常駐服務
```

前景手動啟動單一入口（支援商用審查基線與管理者密碼）：

```bash
NOVA_ADMIN_PASSWORD=<管理者密碼> bash scripts/start-server.sh config/config_commercial.yaml
# 或使用 Orin 硬體出廠設定（加上 --build 可自動重建 web/dist）：
# bash scripts/start-server.sh --build config/config_jetson.yaml
```

#### 方式 B：前景開發與診斷模式

| 指令 | 設定檔 | 用途 |
| --- | --- | --- |
| `bash scripts/start-jetson.sh` | `config/config_jetson.yaml` | **開發期雙埠模式**：同時啟動 `:8010` 後端與 `:3000` Vite HMR |
| `bash scripts/start-jetson.sh --prod` | `config/config_jetson.yaml` | 通過 CUDA 檢查後轉交 `scripts/start-server.sh` 以 `:8010` 單一入口執行 |
| `bash scripts/start-jetson.sh --read-aloud` | `config/config_jetson_read_aloud.yaml` | 固定文字朗讀驗證，不載入 LLM／VAD／ASR |
| `bash scripts/start-jetson.sh --realtime` | `config/config_jetson_realtime.yaml` | 單一會話音畫同步與低延遲診斷，不載入 LLM／VAD／ASR |

#### 常見問題排查
- **`restart` 後馬上跑 `health` 顯示無法連線**：`ExecStartPre` 與模型預熱約需 15–30 秒，請稍候再執行 `health` 或查看 `logs`。
- **Orin 更換 IP 或新增 Tailscale**：重跑 `bash scripts/create_ssl_certs.sh`（沿用既有 CA，裝置端免重裝）並 `restart`。
- **Google Cloud TTS 顯示 `credentials file not found`**：確認 `config/google_tts.env` 的 `NOVA_GOOGLE_TTS_CREDENTIALS` 填的是 **Service Account JSON 檔案路徑**（非 `AIza...` 字串）且路徑無 symlink。
- **修改前端後 `:8010` 畫面未更新**：執行 `cd web && npm run build` 更新 `web/dist` 並重啟服務。

### 進階能力與日常操作

- **控制台 Google Cloud TTS 額度管理**：進入「設定 → 語音設定」切換為 `Google Cloud TTS`，可載入／刷新 `/v1/voices` 雙語清單並各自選定 `zh-TW`（`cmn-TW-*`）與 `en-US`（`en-US-*`）聲線與語速；下方的**雲端語音額度護欄**卡片即時由 BigQuery 帳單同步各階級本月用量、95% 硬停用上限與下次重置時間，支援開啟該月超額開關或手動鎖定特定階級。
- **本機知識庫與工作台（Haystack + Qdrant）**：
  - 於控制台「**設定 → 知識庫與工作台**」同一版面內以分頁隔開操作：第一分頁「**知識庫檢索**」（`KnowledgeSettings.vue`）為數位人設定知識範圍、**嚴格依據拒答模式**（`strict_grounding`）與自訂拒答話術，保存於 `config/knowledge_settings.yaml`；第二分頁「**知識庫工作台**」（`KnowledgeWorkbench.vue`）管理知識庫、上傳 `.txt`／`.md`／`.pdf`／`.docx`（≤ 20 MB）、線上編輯 `.txt`／`.md` 筆記、預覽唯讀 Chunks、測試檢索與管理 `models/knowledge/` 中的 GGUF 嵌入模型（後端按需啟動純 CPU `Owned llama-server --embedding`，`-ngl 0`，詳見 [knowledge.md](docs/knowledge.md)）。
- **即時氣象查詢（中央氣象署）**：於控制台「**設定 → 系統偏好與自訂**」（`WeatherSettings.vue`）啟用工具、設定展場預設縣市／鄉鎮市區並測試查詢結果。

### 驗證與防漏檢查流程

提交與發布前依序執行：

```bash
uv run python scripts/check-cuda.py --models                            # 真實 CUDA 模型推論自檢
uv run python scripts/check-integration.py                              # 品牌、授權、整合、秘密防漏與商用基線稽核
uv run python scripts/check-integration.py config/config_commercial.yaml  # 驗證 Phase A 商用審查設定檔
uv run pytest                                                           # Python 完整測試套件
cd web && npm test && npm run build                                     # 前端測試與 production build
```

部署後實機 50 輪預錄呈現穩定性與斷線恢復 soak 壓測指令見 [jetson-orin.md](docs/jetson-orin.md#orin-50-輪預錄呈現連續語音-soak-與異常恢復驗證)（`scripts/run_voice_soak.py --presentation prerecorded`）。不要只用 `torch.cuda.is_available()` 判斷模型可用。

---

## 資料夾結構

```text
nova-avatar/
├── config/                         # 預設設定、商用基線與本機金鑰範本
│   ├── config.yaml                 # 預設服務設定
│   ├── config_commercial.yaml      # Phase A 商用審查設定檔基線
│   ├── config_jetson*.yaml         # Jetson 對話、朗讀與即時診斷設定檔
│   ├── cwa.env.example             # 中央氣象署 API Key 範本（實機複製為 cwa.env，不入 Git）
│   ├── google_tts.env.example      # Google Cloud TTS Service Account 路徑範本（實機複製為 google_tts.env）
│   └── llm.env.example             # 雲端 OpenAI 相容 LLM API 金鑰範本（實機複製為 llm.env，不入 Git）
├── src/                            # 後端核心原始碼
│   ├── server/                     # aiohttp / WebRTC 服務、admin_auth.py、對話會話、routes/ 與 reply_streaming/
│   ├── vad/                        # Silero 串流語音端點偵測
│   ├── asr/                        # 語音轉文字（faster-whisper）
│   ├── llm/                        # LLM 路由、雲端預設與憑證解析 (cloud_presets.py)、Owned llama-server、回覆規則與看板協定
│   ├── tts/                        # TTS 引擎工廠、PCM 輸出、google_auth.py、google_billing.py、google_quota.py 與 engines/（edge、google）
│   ├── avatars/                    # 數位人引擎（musetalk、prerecorded）
│   ├── scene/                      # 綠幕色鍵去背與共用舞台背景合成
│   ├── knowledge/                  # 內嵌 Haystack + Qdrant 知識庫服務、文件解析、EmbeddingSupervisor 與範圍設定
│   ├── weather/                    # 中央氣象署天氣閘門與查詢工具
│   ├── config/                     # 設定載入、出廠預設與 runtime_overrides.yaml 持久化
│   └── utils/                      # 路徑、日誌與 WebRTC 工具
├── web/                            # Vue 3 + Vite 前端（控制台與獨立舞台）
│   ├── index.html                  # Web 控制台入口（/）
│   ├── stage.html                  # 訪客獨立舞台入口（/stage.html，純 DOM 看板）
│   ├── src/                        # App.vue、components/（含 SettingsPanel、KnowledgeWorkbench、KnowledgeSettings、GoogleTtsQuotaCard）、composables/、locales/
│   ├── tests/                      # 前端 node:test 單元與契約測試
│   └── dist/                       # npm run build 產出的靜態頁面（由 :8010 直接提供）
├── scripts/                        # 環境建置、憑證、啟動、維運與驗證腳本
│   ├── setup-jetson.sh             # Jetson Orin 全環境建置腳本
│   ├── build-jetson-llama.sh       # 編譯 CUDA llama.cpp v0.5.0
│   ├── create_ssl_certs.sh         # 產生多 SAN HTTPS 與本地 Root CA 憑證
│   ├── start-server.sh             # :8010 單一入口啟動腳本
│   ├── start-jetson.sh             # 開發期雙埠（:8010 + :3000）與診斷模式啟動腳本
│   ├── jetson-service.sh           # systemd --user 常駐服務檢查／安裝／健康檢查／日誌工具
│   ├── check-cuda.py               # CUDA 與模型真實推論自檢
│   ├── check-integration.py        # 品牌、授權、秘密防漏與商用基線離線檢查
│   ├── prune-trash.py              # 清理過期 .deleted 回收站檔案
│   └── run_voice_soak.py           # 多輪語音與異常恢復 soak 壓測
├── tools/                          # 開發與離線工具鏈
│   └── skill-maintenance/          # 本地 Agent 技能同步與維護工具
├── integrations/                   # 外部服務整合模板
│   └── systemd/                    # nova-avatar.service systemd unit
├── models/                         # Whisper／MuseTalk／知識庫嵌入 GGUF（models/knowledge/，不入 Git）
├── llama/                          # GGUF 語言與視覺模型（不入 Git）
├── data/                           # 本機執行期資產與用量帳本（不入 Git）
│   ├── avatars/                    # 數位人與預錄待機／說話素材
│   ├── backgrounds/                # 舞台背景圖／影片素材
│   ├── knowledge/                  # 本機知識庫文件與 Qdrant 磁碟向量索引
│   └── tts_quota/                  # Google Cloud TTS 每月用量帳本（google_tts_usage.json）
├── docs/                           # 系統文件、架構決策紀錄（ADR）與合規稽核清單
├── tests/                          # Python pytest 測試套件
├── third_party/                    # 第三方授權聲明（MuseTalk MIT、Wav2Lip 非商用等）
├── CONTEXT.md                      # 專案共通領域詞彙表
├── NOTICE / THIRD_PARTY_NOTICES.md # 上游來源與第三方授權聲明
└── pyproject.toml                  # Python 專案與依賴設定（uv 管理）
```

---

## 文件與授權標註

### 進階文件索引

完整索引見 [docs/README.md](docs/README.md)。

| 主題 | 文件 |
| --- | --- |
| 系統架構與原始碼對照 | [architecture.md](docs/architecture.md) |
| 各項 API 與 Google TTS 申請／匯入教學 | [api-setup-guide.md](docs/api-setup-guide.md) |
| 使用的模型與授權清單 | [models.md](docs/models.md) |
| 商用交付前合規檢查（Phase A） | [commercial-release-checklist.md](docs/commercial-release-checklist.md) |
| 軟體組合與授權邊界 | [software-stack.md](docs/software-stack.md) |
| Orin 建置、Soak 與 CUDA 驗證 | [jetson-orin.md](docs/jetson-orin.md) |
| 跨裝置 HTTPS 憑證信任指南 | [https-device-trust.md](docs/https-device-trust.md) |
| 對話模型、角色與回覆規則 | [llm-reply-rules.md](docs/llm-reply-rules.md) |
| 對話附件與舞台文字輸入 | [conversation-attachments.md](docs/conversation-attachments.md) |
| 預錄數位人與說話素材製作 | [prerecorded-avatars.md](docs/prerecorded-avatars.md) |
| 本機知識庫整合（Haystack + Qdrant） | [knowledge.md](docs/knowledge.md) |
| 即時生成與固定朗讀診斷 | [realtime-avatar.md](docs/realtime-avatar.md) / [fixed-read-aloud.md](docs/fixed-read-aloud.md) |
| 領域詞彙與架構決策 | [CONTEXT.md](CONTEXT.md) / [ADR 目錄](docs/adr/) |

### 授權與來源標註

- **Nova Avatar** 獨立撰寫的程式碼採 [Apache-2.0](LICENSE) 授權。
- **MuseTalk** 程式碼採 MIT 授權（Copyright Tencent Music Entertainment Group）；其模型權重及相依套件另受各自條款約束。
- 歷史版本曾包含的 **Wav2Lip** 僅供 **Research / Non-commercial**（學術與個人非商業用途），現已自專案移除；相關限制聲明保留於 `third_party/licenses/` 供歷史版本查閱。
- Haystack、Qdrant、pypdf、python-docx、`models/knowledge/` 嵌入模型（如 BGE-M3）、中央氣象署 API、外部語音合成服務（Edge TTS、Google Cloud TTS）與各語言模型權重都有獨立授權；根目錄授權不涵蓋它們的權重與外部服務。
- 詳見 [NOTICE](NOTICE)、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 與 [來源標註稽核](docs/source-attribution-audit.md)。
