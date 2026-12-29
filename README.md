# Nova Avatar

Nova Avatar 是即時對話數位人系統。瀏覽器透過 WebRTC 雙向傳輸音視訊，後端依序完成語音端點偵測（VAD）、語音轉文字（STT）、前處理與檢索、回答生成（LLM）、語音合成（TTS）與數位人渲染，將即時影音、字幕與看板送回瀏覽器。本分支專為 **NVIDIA Jetson AGX Orin**（ARM64、JetPack 7／L4T R39.2.1、CUDA 13.2）優化，以 `:8010` HTTPS 單一入口提供常駐服務。

- **控制台**（`https://<orin-host>:8010/`）：管理數位人、知識庫、迎賓與靠近偵測、模型與回覆規則，並進行對話驗證。
- **數位人舞台**（`https://<orin-host>:8010/stage.html`）：跨裝置開啟的訪客互動畫面，支援免按對話、插話、四語系切換（繁體中文／English／日本語／한국어）、人物靠近迎賓與單一活躍舞台接管。

> 本專案由 Kedreamix/Linly-Talker-Stream 衍生，現由 HongXian0903 獨立維護。
> 上游與第三方授權見 [NOTICE](NOTICE) 與 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 目錄

- [系統架構](#系統架構)
- [運作流程](#運作流程)
- [安裝](#安裝)
- [首次設定](#首次設定)
- [啟動與使用](#啟動與使用)
- [開發與檢查](#開發與檢查)
- [授權與來源](#授權與來源)
- [最近更新紀錄](#最近更新紀錄)

## 系統架構

### 專案目錄

```text
nova-avatar/
├── src/              後端核心（server、vad、asr、llm、tts、avatars、scene、knowledge、vision、weather、config、utils）
│   ├── avatars/      數位人抽象層與精簡後的 MuseTalk 推論模組（已移除訓練腳本、SyncNet 與內嵌 Whisper 副本）
│   ├── llm/          回答模型串流客戶端與回覆協定／規則
│   ├── server/       aiohttp 服務、路由、設定模組（settings/）、語音會話（voice/）與活躍輪次串流（reply_streaming/）
│   └── tts/          TTS 引擎與路由（router.py 語系覆寫路由、engines/{_neural_common,magpie,melo,edge,google}.py）
├── web/              控制台（/）與數位人舞台（/stage.html）前端（Vue 3 + Vite；含 src/console-glass.css 毛玻璃主題與 src/consoleTheme.js 深淺色切換）
├── config/           預設設定、Phase A 商用基線與本機金鑰範本（實際 .env 與 overrides 不入 Git）
├── scripts/          依生命週期分組的腳本（dev/、ops/、workers/）
│   ├── ops/          維運與基準腳本（download_musetalk_weights.sh、build_musetalk_tensorrt.py、setup-magpie-tts.sh、setup-melotts.sh、check-integration.py 等）
│   └── workers/      隔離環境子行程（magpietts_worker.py、melotts_worker.py、yolo_proximity_worker.py）
├── docs/             系統文件、ADR 決策紀錄與合規稽核清單
├── tests/            跨層整合、授權與依賴契約測試
├── models/、llama/   Whisper／MuseTalk／嵌入 GGUF／語言模型（執行期掛載，不入 Git）
├── data/             數位人素材、背景與知識庫向量索引（執行期掛載，不入 Git）
└── CONTEXT.md        專案共通領域詞彙表
```

進階文件：[文件總覽](docs/README.md) · [完整安裝與 TensorRT 建置指南](docs/setup-and-tensorrt-guide.md) · [系統架構](docs/architecture.md) · [Jetson 建置與驗證](docs/jetson-orin.md) · [模型與授權](docs/models.md) · [知識庫](docs/knowledge.md) · [API 設定](docs/api-setup-guide.md) · [領域詞彙](CONTEXT.md)

### 核心引擎組合

| 層級 | 預設引擎 | 可選項目 | 備註 |
| --- | --- | --- | --- |
| 數位人呈現 | 即時 MuseTalk v1.5（官方原始權重 `weights: ""`，商業審查基線） | 可切換自訂 `MuseTalk 權重`（`models/musetalk/weights/<id>/` + `.local/jetson/weights/<id>/musetalk-unet-fp16.engine`）、選用動漫臉偵測器（`--anime-face`，授權待確認） | FP16 TensorRT UNet + FP16 TensorRT TAESD，按需載入／卸載 SD-VAE；MuseTalk 採 MIT 授權（[ADR-0026](docs/adr/0026-musetalk-trt-taesd-and-on-demand-vae.md)、[ADR-0027](docs/adr/0027-musetalk-weights-trt-cache-and-anime-face-detector.md)） |
| 端點偵測（VAD） | Silero VAD（服務端串流） | — | 預設靜音 300 ms 判定發話結束；支援免按對話、按住說話與插話打斷 |
| 語音辨識（STT） | `faster-whisper`（`config.yaml`／`config_jetson.yaml` 預設 `base`；`config_commercial.yaml` 預設 `small` CUDA） | 其他 Whisper 大小 | 支援繁中／English／日本語／한국어與舞台目標語言同步 |
| 回答模型（LLM） | `config.yaml` 預設 Ollama `qwen3.5:4b`；`config_jetson.yaml` 預設 `LFM2.5-2.6B-Q4_K_M`；`config_commercial.yaml` 預設 `Gemma-4-E2B` + `mmproj` | `Owned llama-server`、Ollama、opt-in 雲端 OpenAI 相容端點 | 雲端 API 採 `config/llm.env` 憑證隔離（[ADR-0023](docs/adr/0023-allow-credentialed-cloud-llm-via-openai-api.md)） |
| 知識庫檢索（RAG） | 內嵌 Haystack + Qdrant 本機磁碟儲存 | CPU `Owned llama-server --embedding`（預設 `bge-m3`） | 支援動態切塊上限與嚴格依據拒答（[ADR-0022](docs/adr/0022-use-embedded-haystack-qdrant-knowledge.md)） |
| 語音合成（TTS） | `Edge TTS`（**僅供開發**） | `NVIDIA MagpieTTS`（357M 本機超低延遲四語主引擎）／`MeloTTS`（本機離線四語）／`Google Cloud TTS`（opt-in） | `NVIDIA MagpieTTS` 透過原生 `NeMo-Speech.cpp` C ABI 串流合成（[ADR-0025](docs/adr/0025-neural-tts-magpie.md)）；`MeloTTS` 採 `.venv-melotts`；Google 採憑證隔離（[ADR-0021](docs/adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)） |
| 天氣查詢（內建） | 關閉（需設定 `config/cwa.env`） | 中央氣象署 CWA OpenData | 兩階段輕量閘門，一般對話 0 ms 額外延遲（[ADR-0019](docs/adr/0019-single-role-weather-tool-on-jetson.md)） |
| 人物靠近偵測（內建） | 關閉（需接攝影機並於控制台啟用） | 內建 MIT LibreYOLO GTR（`LibreGTRs-seg` + `LibreGTRs-depth`） | 無人時跳過深度估測，並支援控制台即時預覽（[ADR-0018](docs/adr/0018-libreyolo-proximity-sensing.md)） |

## 運作流程

### 1. 即時對話輪次

```text
訪客語音 / 文字 / 推薦提問
  └─▶ Silero VAD 切分 ──▶ faster-whisper 轉寫 ──▶ 語音品質閘門
        ├─▶（並行）CWA 天氣閘門判斷
        ├─▶（並行）Haystack + Qdrant 本機知識庫檢索（2.0 秒預算；可開啟嚴格依據拒答）
        └─▶（並行）本輪對話附件準備（PDF / 圖片）
              └─▶ 回答模型純串流生成（口語 / 看板協定 + 首句精簡規則 + 計時語意等待）
                    └─▶ TTS 合成 PCM ──▶ 即時 MuseTalk 渲染（音訊主時鐘）──▶ WebRTC 輸出
```

- **輪次隔離與已播提交**：取消或插話即於輸出邊界丟棄未播放片段，僅將實際送出音訊的內容寫入對話記憶；串流斷路器開啟時直接播報固定降級提示。
- **延遲套用資源設定（Deferred Settings）**：連線期間變更 `MuseTalk 權重`、數位人角色、對話模型、收音設定或語音辨識時，會先寫入 `config/pending_settings.json`（HTTP `202`）並於所有 WebRTC 連線斷開或服務啟動時自動套用。
- **語系語音覆寫**：後端 `LocaleRoutingTTS` 支援在設定檔以四語系主引擎混搭覆寫特定舞台語系（`config.tts.locale_overrides`），執行期失敗不靜默降級。
- **跨裝置單一活躍舞台**：`max_session: 1` 避免多路並發爭搶 Orin 統一記憶體，支援跨裝置提示與一鍵接管（[ADR-0020](docs/adr/0020-single-active-stage-takeover-and-session-guard.md)）。
- **四語零文字空間舞台與兩階段閒置重置**：獨立舞台（`web/stage.html`）採零文字空間佈局與 SF Symbols 規範向量圖示，提供右上常駐 1-Tap 四語毛玻璃分段軌（`中`／`EN`／`日`／`한`）、中央多狀態動態語音球與圖示化狀態／附件輸入列（`ConversationComposer.vue` 舞台模式）；支援 `zh-TW`／`en-US`／`ja-JP`／`ko-KR` 語系獨立切換與**極簡靜態舞台歡迎詞與推薦提問設定**；回答結束閒置達設定秒數（`config_jetson*.yaml` 與設定頁預設 10 秒、`StageConfig` dataclass 預設 3 秒）清除畫面保留記憶，閒置達 120 秒執行場次完整清空。
- **毛玻璃控制台介面**：控制台導入合併整理後的毛玻璃深淺色主題系統（`consoleTheme.js`），迎賓設定頁簡化為極簡靜態表單。

### 2. 本機知識庫與嵌入模型工作台

系統內嵌 **Haystack + Qdrant 本機磁碟向量儲存**（`data/knowledge/`，無需額外資料庫容器），集中於控制台 **「設定 → 知識庫與擴充能力」** 操作（詳見 [knowledge.md](docs/knowledge.md)）：

1. **數位人知識範圍**：設定各角色可引用的知識範圍、**嚴格依據拒答模式**（`strict_grounding`）與自訂拒答話術，保存於 `config/knowledge_settings.yaml`。
2. **知識庫工作台（`KnowledgeWorkbench.vue`）**：建立／維護知識庫、上傳 `.txt`／`.md`／`.pdf`／`.docx`（單檔上限 20 MB）、線上編輯筆記、唯讀切分片段（Chunks）預覽與相似度測試，並以按需啟動的純 CPU `Owned llama-server --embedding`（`-ngl 0`）建立索引。

### 3. 人物靠近迎賓、對話附件與氣象查詢

- **人物靠近迎賓（LibreYOLO GTR）**：人員進入設定距離前鎖定舞台麥克風收音；首次開啟／重連與偵測到人時播報第一段招呼詞「您好，歡迎蒞臨，請選擇使用語言」並點亮右上 1-Tap 四語毛玻璃分段軌（`中`／`EN`／`日`／`한`）光暈，無遮擋彈窗、單擊立即以預熱的 MeloTTS 秒切語系、播報對應語音歡迎詞並開放互動；可於控制台「**設定 → 知識庫與擴充能力 → 靠近偵測（YOLO）**」調整參數，並於「**對話功能 → 舞台歡迎詞與推薦提問**」設定歡迎詞，在即時演播控制台「工具 ▾ → 靠近偵測畫面」查看偵測示意圖。
- **對話附件**：支援於控制台與舞台上傳 PDF 或圖片進行多輪追問，逐輪勾選本輪參考附件，不寫入永久知識庫（[ADR-0018](docs/adr/0018-session-owned-conversation-attachments.md)）。
- **即時氣象查詢**：於控制台「**設定 → 知識庫與擴充能力 → 場域氣象查詢**」啟用 CWA 工具與預設縣市／鄉鎮市區，亦支援對話臨時指定地點查詢。

## 安裝

### 環境需求

| 項目 | 需求 |
| --- | --- |
| 硬體與作業系統 | NVIDIA Jetson AGX Orin（ARM64）、Ubuntu 24.04 LTS、JetPack 7／L4T R39.2.1 |
| CUDA 與工具鏈 | CUDA Toolkit 13.2（`/usr/local/cuda`）、cuDNN 9、Python 3.11（[uv](https://docs.astral.sh/uv/)）、Node.js 22 與 npm |
| 系統套件 | `ffmpeg`、`ninja-build`、`cmake`、`build-essential`、`libopenblas-dev`、`pkg-config`、`lsof`、`openssl` |

Ubuntu 基礎系統套件：

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg ninja-build cmake build-essential libopenblas-dev pkg-config lsof openssl
```

### 安裝步驟

```bash
git clone --branch jetson-orin https://github.com/s0966066980/nova-avatar.git
cd nova-avatar

# 1. 安裝 Python 依賴與前端套件並建置前端
uv sync --python 3.11 --extra vad
cd web && npm ci && npm run build && cd ..

# 2. 若需啟用本機離線 MeloTTS，建立隔離環境
bash scripts/ops/setup-melotts.sh

# 2b. （選用）編譯 NVIDIA MagpieTTS（NeMo-Speech.cpp）與下載 GGUF 權重
# bash scripts/ops/setup-magpie-tts.sh

# 3. 產生多 SAN HTTPS 憑證（可加 --host <網域或Tailscale主機名稱>）
bash scripts/ops/create_ssl_certs.sh
```

### 準備模型與數位人素材

1. **回答模型（`llama/`）**：下載預設 `Gemma-4-E2B` QAT q4_0 GGUF 與多模態視覺投影 `mmproj`：

   ```bash
   uvx --from huggingface_hub hf download google/gemma-4-E2B-it-qat-q4_0-gguf \
     gemma-4-E2B_q4_0-it.gguf gemma-4-E2B-it-mmproj.gguf \
     --revision 675cff42a74c774d6cb76f76d8eacb49b48c9b93 \
     --local-dir llama
   ```

2. **語音辨識（`models/whisper-small/`）**：準備 CTranslate2 格式 Whisper `small` 模型（`base` 可於首次執行自動下載）。
3. **嵌入模型（`models/knowledge/`，選用）**：放入 `bge-m3-f16.gguf` 等嵌入 GGUF 模型供本機知識庫向量化使用。
4. **數位人素材（`data/avatars/musetalk_1/`）**：預設角色目錄，含即時 MuseTalk 所需的 `full_imgs/`、`mask/`、`coords.json`、`mask_coords.json` 與 `latents.pt`；亦可於控制台上傳影片匯入（預設 `S3FD` 臉部偵測器，選用動漫臉偵測器須另執行 `bash scripts/ops/download_musetalk_weights.sh --anime-face`）。
5. **MuseTalk 即時模式權重、自訂權重與 TAESD（選用）**：執行 `bash scripts/ops/download_musetalk_weights.sh` 取得官方權重，並依 [realtime-avatar.md](docs/realtime-avatar.md) 準備 TAESD 與 TensorRT engine；自訂 `MuseTalk 權重` 可於控制台「數位人與舞台 → MuseTalk 權重」上傳與切換，並以 `scripts/ops/build_musetalk_tensorrt.py --weights <id>` 離線編譯專屬 FP16 TRT UNet 引擎。
6. **MagpieTTS 權重（選用）**：可依 `scripts/ops/setup-magpie-tts.sh` 準備 `libnemo_speech_tts.so` 與 GGUF 權重（`.local/jetson/magpie-tts/`）。

## 首次設定

1. **區網 HTTPS 憑證信任**：跨裝置開啟麥克風必須使用受信任的 HTTPS；將 `ssl_certs/rootCA.crt`（切勿傳送 `*.key`）匯入客戶端裝置信任根憑證，步驟見 [https-device-trust.md](docs/https-device-trust.md)。
2. **外部 API 金鑰（選用，皆 `chmod 600`）**：依需求複製 `config/{cwa,google_tts,llm}.env.example` 為對應 `.env` 填入設定，步驟見 [api-setup-guide.md](docs/api-setup-guide.md)。

## 啟動與使用

### 本機啟動（`start-jetson.sh`）

- **開發模式（`:8010` 後端 + `:3000` Vite HMR）**：修改 `web/src/` 即時熱更新、無需手動 build：

  ```bash
  bash scripts/dev/start-jetson.sh
  ```

- **單一入口正式模式（`:8010` 直接提供 `web/dist/`）**：修改 `web/src/` 後先編譯前端再啟動：

  ```bash
  cd web && npm run build && cd ..
  bash scripts/dev/start-jetson.sh --prod
  ```

- **診斷／特定設定模式**：
  - 朗讀／即時診斷：`bash scripts/dev/start-jetson.sh --read-aloud`／`--realtime`
  - 指定設定檔：`bash scripts/dev/start-jetson.sh --prod config/config_commercial.yaml`

| 入口 | 預設位址 | 存取權限 |
| --- | --- | --- |
| 控制台 | `https://<orin-host>:8010/`（開發模式 `:3000`） | 管理模型、角色、知識庫、迎賓與回覆規則 |
| 數位人舞台 | `https://<orin-host>:8010/stage.html`（開發模式 `:3000/stage.html`） | 訪客免登入直接互動（受單一活躍舞台接管保護） |
| 健康檢查 | `https://<orin-host>:8010/health` | 公開，可用 `curl -sk https://127.0.0.1:8010/health` 驗證 |

## 開發與檢查

提交與發布前依序執行：

```bash
uv run python scripts/ops/check-cuda.py --models
uv run python scripts/ops/check-integration.py
uv run python scripts/ops/check-integration.py config/config_commercial.yaml
uv run pytest
cd web && npm test && npm run build
```

實機即時模式穩定性與斷線恢復 soak 壓測見 [jetson-orin.md](docs/jetson-orin.md)。

## 授權與來源

Nova Avatar 自行撰寫的程式碼採 [Apache-2.0](LICENSE) 授權。MuseTalk 程式碼採 MIT 授權（Copyright Tencent Music Entertainment Group），內建 LibreYOLO GTR 推論子集採 MIT 授權；第三方模型、權重、語音、套件（包含 Haystack、Qdrant、BGE-M3、faster-whisper、MeloTTS、NVIDIA MagpieTTS 與 `NeMo-Speech.cpp`、Edge TTS、Google Cloud TTS、中央氣象署 API 及外部 OpenAI 相容端點）均受各自條款約束（`NVIDIA Open Model License` 等），不繼承根目錄 Apache-2.0 授權。詳細軟體清單與來源歸屬稽核見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、[NOTICE](NOTICE) 與 [來源標註稽核](docs/source-attribution-audit.md)。

## 最近更新紀錄

- **2026-12-29**：移除已刪除的兩張 TensorRT 視覺對照圖（`docs/reports/musetalk-trt-fp16-int8-comparison-2026-12-17.png`、`docs/reports/musetalk-trt-taesd-comparison-2026-12-22.png`）與 `docs/realtime-avatar.md` 失效連結。
- **2026-12-29**：完成效能加速、精簡瘦身、舊 Bug 補測與隱含規則盤點：新增 [隱含工程規則](docs/implicit-rules.md) 並修正文件漂移與無效 YAML 區段；刪除 `tools/skill-maintenance/`（C10）、將迎賓設定精簡為極簡靜態表單（C4）並清除 61 條未使用 CSS 選擇器與重複神經 TTS 工具函式；修復 11+ 項 live 問題（含 `prewarm_melotts` 參數、四語系驗證、延遲設定錯誤保留與未知鍵值略過、PTT、WebRTC 握手逾時、Edge TTS 節流、DOCX 順序、WebRTC 自動播放降級等）並補齊 `test_session_guard.py` 與 `test_phase2_regressions.py` 迴歸測試；最佳化 Whisper 直傳 PCM、MuseTalk GPU log-mel 與平行載圖、GTR FP16、pypdfium2 PDF 解析、LLM KV 前綴快取、並行預熱及前端 Playwright 測試加速（`npm test` 24.18s → 8.67s）。
- **2026-12-29**：重構獨立舞台（`web/stage.html`）與舞台附件輸入列（`ConversationComposer.vue`）為零文字空間介面：全改用 SF Symbols 規範向量圖示、取消遮擋式語言彈窗與下拉選單並改為右上常駐 1-Tap 四語毛玻璃分段軌（`[ 🌐 | 中 | EN | 日 | 한 ]`，首次進場／重連與靠近偵測自動點亮光暈）、升級多狀態動態語音球與無文字狀態／斷線恢復晶片（全部保留 `.sr-only` 與 `aria-label` 無障礙標註）；同步更新四語人物靠近第一段招呼詞（`src/config/locale.py`：「您好，歡迎蒞臨，請選擇使用語言」）與對應前後端測試。
- **2026-12-29**：將設定中心分類「AI 對話與迎賓」更名為「**對話功能**」，並全面修正即時演播控制台與系統設定中心 5 大分類 16 個子分頁於 16:9 視窗（`1280×720`／`1920×1080`）的排版：改採 Flex 全高外殼與格內獨立捲動、消除外層雙捲軸與置頂標題遮擋、整合迎賓設定頁頂部操作列並移除巢狀底列、修正 9:16 舞台預覽縮放與除錯／診斷浮層高度，新增 `web/tests/console-16x9-layout.test.js` 迴歸測試。
- **2026-12-29**：新增舞台歡迎詞與訪客推薦提問獨立雙模式（`scripts` 固定預寫／`ai` AI 自動生成 Prompt）生成引擎（`src/llm/greeting_generator.py`，[ADR-0028](docs/adr/0028-ai-generated-stage-welcome-and-recommended-prompts.md)）：採單次無歷史呼叫（15 秒預算、最多 2 次嘗試）、背景非同步準備與優雅退回，推薦提問可 opt-in 讀取 ≤1,500 字元本機知識庫中繼資料與摘要且不啟動嵌入服務；同步導入毛玻璃控制台主題系統（`web/src/console-glass.css`、`web/src/consoleTheme.js`）與迎賓設定 Variant A 佈局（含 9:16 即時預覽與無副作用 AI 預覽）。
- **2026-12-29**：完成全倉程式碼稽核與清理：修復安全性、CORS／loopback 驗證、場景／天氣／LLM／知識庫、WebRTC／VAD／TTS／MuseTalk 資源洩漏與競態、語音會話與設定驗證及前端綁定與生命週期問題；移除後端閒置模組與過時路由、未使用的 `logger`／`websockets` 依賴、前端舊原型與多餘元件及未使用的 i18n 鍵值，並清理未使用的 MuseTalk 內嵌檔案（`whisper/whisper/`、`training_utils.py`、`syncnet.py`、`audio_processor.py`）與訓練輔助函式，保留全部授權與來源標註。
- **2026-12-28**：修復大頭／動漫角色綠幕合成造成語音卡頓問題：`scene_compose_hint()` 改回傳快取的 `face_box ∩ mask_box` 內實際 `mask > 0` 緊緻外框、`myutil.get_image_blending()` 修正原地覆寫待機影格並限縮 ROI 混合、`_apply_changed_roi()` 複用快取 matte 不再重跑 `distanceTransform`，並於 `process_frames()` 加入音訊優先跳幀護欄（`1080×1920` 動漫角色 `process_frames` CPU 由 `41.50 ms` 降至 `10.76 ms`）。
- **2026-12-28**：為 `anime-ta2-all-last` 建置專屬 FP16 TensorRT UNet 引擎（`1102.3 MB`，`batch=8` `6.79 ms/幀` / `1.86×` 加速），徹底移除閒置的 DWPose（`models/musetalk/dwpose/`、`src/avatars/musetalk/utils/dwpose/`、下載項與文件殘留），並新增 [完整安裝與 TensorRT 建置指南](docs/setup-and-tensorrt-guide.md)。
- **2026-12-28**：自 `fork/main` 定點移植可切換 **MuseTalk 權重**（含上傳、回收桶與每組權重專屬 `.local/jetson/weights/<id>/musetalk-unet-fp16.engine` 快取，保留 TRT TAESD 回退鏈）、選用 **動漫臉偵測器**（`--anime-face` 固定 revision／SHA-256 隔離，授權待確認）與五類資源端點 **延遲套用**（`config/pending_settings.json`）；同步完整移除預錄呈現（`ADR-0016` 退休、新增 [ADR-0027](docs/adr/0027-musetalk-weights-trt-cache-and-anime-face-detector.md)）並將商業審查基線切換為即時 MuseTalk 官方原始權重。
- **2026-12-23**：移除控制台 NVIDIA MagpieTTS 常駐綠色資訊提示卡（保留環境未就緒警告），並完整移除 **Chatterbox**（含 `.venv-neural-tts` 與 Orin 權重／TensorRT 快取約 `18.4 GB`）、零消費者的自訂參考聲線（`voice_store.py`、`/api/settings/tts/voices*`）及空的語系覆寫 UI 區塊，同步更新 [ADR-0025](docs/adr/0025-neural-tts-magpie.md)、`CONTEXT.md` 與 `THIRD_PARTY_NOTICES.md`。
- **2026-12-22**：最佳化 MuseTalk 推論與記憶體生命週期（[ADR-0026](docs/adr/0026-musetalk-trt-taesd-and-on-demand-vae.md)）：運行期啟用加速引擎時不再常駐閒置 PyTorch UNet／SD-VAE（PyTorch CUDA 配置由 `1881.4 MB` 降至 `76.3 MB`、啟動峰值 RSS 省 `3.27 GB`），角色匯入改採 Encoder-only SD-VAE 並於 `latents.pt` 完成後立即卸載；新增 `tiny_vae_engine_path` 與 **FP16 TensorRT TAESD**（含 GPU 端 `uint8 BGR` 後處理），Orin 實測端到端達 `12.96 ms/幀`（`77.1 FPS`、`PSNR 57.42 dB`、`SSIM 0.99913`）。
- **2026-12-22**：整合 **NVIDIA MagpieTTS Multilingual 357M**（`scripts/workers/magpietts_worker.py`、`src/tts/engines/magpie.py`，`NeMo-Speech.cpp` C ABI 串流合成）與優化 **Chatterbox Multilingual V3**（T3 CUDA Graph、GPU 原生採樣、S3Gen TRT `CFM=6`），補齊 MagpieTTS 尾段底噪歸零淡出，並完整移除 **BlueMagpie-TTS** 程式、權重、TensorRT 快取與相關依賴。
- **2026-12-18**：修正神經語音預熱與首音逾時（`playback_error_before_commit`）問題：新增 `estimate_max_new_tokens()` 動態上限、`prepare_conditionals()` 快取、收緊 `split_clauses()` 與跨片段預取。
- **2026-12-18**：完成神經語音整合雙軸審查修正：強化自訂聲線 API 非本機控制台權限與執行緒池卸載、為 `LocaleRoutingTTS` 加入 `_state_lock` 防止跨輪次狀態競態、抽出共用 `_neural_common.py`（`resample_pcm`／`WorkerAppError`）並修正錯誤／取消／空音訊處理與控制台語速／多語系標籤。
- **2026-12-18**：完成 **Chatterbox**（`multilingual`／`turbo`，MIT + `resemble-perth`）本機神經語音整合與 Jetson Orin `aarch64` Phase 1 環境相容性驗證：新增 `.venv-neural-tts` 安裝／基準腳本（`scripts/ops/setup-neural-tts.sh`、`scripts/ops/bench_neural_tts.py`）、語系語音覆寫路由（`src/tts/router.py`）、自訂參考聲線（`src/tts/voice_store.py`、`models/tts/voices/`）、隔離常駐 worker（`scripts/workers/chatterbox_worker.py`）、控制台設定／試聽介面，並同步更新 [ADR-0025](docs/adr/0025-neural-tts-magpie.md)。
- **2026-12-17**：最佳化 MuseTalk 即時嘴型貼回（`get_image_blending` 改為純 NumPy/OpenCV ROI 融合，與原 PIL 輸出最大像素差為 `0`）並於 `SceneService` 加入綠幕遮罩與靜態背景快取及局部 ROI 合成，使 Jetson AGX Orin 在 `720×1280` 含綠幕換背景串流由 `~69.3 ms` 降至 `22.7 ms/幀`（`44.1 FPS`）。
- **2026-12-17**：作為 `jetson-orin` 分支初版重整提交，新增 MuseTalk v1.5 UNet ONNX 匯出與 Jetson FP16/INT8 TensorRT 引擎建置／基準測試腳本（`scripts/ops/build_musetalk_tensorrt.py`）、更新權重下載腳本，並修正控制台即時／預錄呈現標籤與設定子分頁顯示。
- **2026-12-15**：移除 FeatherTalk 實驗性整合並完整還原 **MuseTalk v1.5** 即時嘴型推論、預錄呈現雙模式切換、角色影片匯入與唇邊畫質參數；保留新版即時演播控制台、五大重點分類系統設定與 `bash scripts/dev/start-jetson.sh` 啟動方式。
- **2026-12-14**：重新設計即時演播控制台（精簡對話／朗讀切換、工具選單、單一診斷面板與舞台角色徽章）、將系統設定重構為五大重點分類與頂部水平子分頁，並移除專案內 Docker / Compose 部署層（[ADR-0024](docs/adr/0024-jetson-docker-deployment.md) 改為 `retired`），統一回復使用 `bash scripts/dev/start-jetson.sh`（或 `--prod`）啟動。
- **2026-12-10**：精簡並重整 `jetson-orin` 分支 `README.md` 版面與章節結構以對齊 `main` 分支格式，保留 Jetson Docker Compose 部署、四語舞台流程與 LibreYOLO GTR 迎賓偵測等分支規格。
- **2026-12-10**：改版獨立舞台（`web/stage.html`）進場與迎賓互動流程：取消首次進入全螢幕語言遮罩，改為直接顯示數字人並於偵測到人且選語前鎖定麥克風收音；人員靠近觸發第一段招呼詞「請選擇使用語言」並彈出透明毛玻璃四語視窗（`中文` / `English` / `日本語` / `한국어`），點選後立即以預熱完成的 MeloTTS 秒切語系、播報對應語音歡迎詞並開放收音；同步縮小舞台圖示、移除錄影與收合看板按鈕，右上角改為點擊語言圖示向下彈出四語選單。
- **2026-12-10**：將人物靠近自動打招呼改為內建 **MIT 授權 LibreYOLO（GTR）** 推論子集（`src/vision/gtr/`、`LibreGTRs-seg.pt` + `LibreGTRs-depth.pt`，[ADR-0018](docs/adr/0018-libreyolo-proximity-sensing.md)），移除 AGPL-3.0 Ultralytics 與 `.venv-yolo`；整合「迎賓與靠近偵測」獨立分頁與即時偵測示意圖面板（`/api/proximity/preview.jpg`），並以純 PyTorch 向量化 `chunked_gla` 與最新幀排空大幅降低延遲。
- **2026-12-09**：完成專案瘦身與前後端模組化重整，將 `scripts/` 依生命週期整理為 `docker/`、`dev/`、`ops/`、`workers/`，並拆分 `src/server/{settings,voice}/` 與 `web/src/{components,composables}/settings/`；同步最佳化 **MeloTTS** CUDA 子句串流、跨段預取、真預熱與日／韓內嵌英文轉寫。
- **2026-12-09**：擴充舞台與語音辨識／合成為 `zh-TW`、`en-US`、`ja-JP`、`ko-KR` 四語系（[ADR-0017](docs/adr/0017-session-owned-stage-language.md)），並修正 Jetson Docker 映像實機建置與執行期相容性。
- **2026-12-08**：確立 Jetson AGX Orin **Docker Compose 單一應用容器**正式部署標準（[ADR-0024](docs/adr/0024-jetson-docker-deployment.md)），將設定、機密與快取外掛至 `/srv/nova-avatar/`，新增 Multi-stage `Dockerfile`、`compose.yaml` 與 [Docker Compose 正式部署指南](docs/docker-deployment.md)。
