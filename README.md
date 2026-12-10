# Nova Avatar (Jetson Orin 版本)

Nova Avatar 是即時對話數位人系統。瀏覽器透過 WebRTC 雙向傳輸音視訊，後端依序完成語音端點偵測（VAD）、語音轉文字（STT）、前處理與檢索、模型回答（LLM）、語音合成（TTS）與數位人渲染，將即時影音、字幕與看板送回瀏覽器。

- **Web 控制台**（`https://<orin-host>:8010/`）：管理數位人、知識庫、模型與回覆規則，並進行對話驗證。
- **數位人舞台**（`https://<orin-host>:8010/stage.html`）：跨裝置開啟的訪客互動畫面，支援免按對話、插話、四語系切換（繁體中文／English／日本語／한국어）、對話附件與單一活躍舞台接管。

本分支專為 **NVIDIA Jetson AGX Orin**（ARM64、JetPack 7／L4T R39.2.1、CUDA 13.2、cuDNN 9、Python 3.11）移植與優化，支援以 `:8010` HTTPS 單一入口作為常駐數位人助理 Server。

> 本專案由 Kedreamix/Linly-Talker-Stream 衍生，現由 HongXian0903 獨立維護。
> 上游與第三方授權見 [NOTICE](NOTICE) 與 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## 目錄

- [最近更新紀錄](#最近更新紀錄)
- [系統架構](#系統架構)
- [運作流程](#運作流程)
- [安裝](#安裝)
- [首次設定](#首次設定)
- [啟動與使用](#啟動與使用)
- [開發與檢查](#開發與檢查)
- [文件與授權標註](#文件與授權標註)

---

## 最近更新紀錄

- **2026-12-10**：改版獨立舞台（`web/stage.html`）進場與迎賓互動流程：取消首次進入全螢幕語言遮罩，改為直接顯示數字人並於偵測到人並選語前鎖定麥克風收音；人員靠近觸發第一段招呼詞「請選擇使用語言」並彈出透明毛玻璃四語視窗（`中文` / `English` / `日本語` / `한국어`），點選後立即以預熱完成的 MeloTTS 秒切語系、播報第二段對應語音歡迎詞並開放收音互動；同步縮小舞台按鈕圖示、移除錄影與收合看板按鈕，並將右上角改為點擊語言圖示向下彈出四語選單。
- **2026-12-10**：將 **YOLO 人物靠近自動打招呼**改為內建 **MIT 授權 LibreYOLO（GTR）** 推論子集（`src/vision/gtr/`、`LibreGTRs-seg.pt` + `LibreGTRs-depth.pt` 還原公尺深度，[ADR-0018](docs/adr/0018-libreyolo-proximity-sensing.md)），徹底移除 AGPL-3.0 Ultralytics 與 `.venv-yolo` 隔離環境；並將「舞台歡迎詞與訪客推薦提問」與靠近偵測參數整合至控制台獨立頁面「**迎賓與靠近偵測**」，同時於即時演播控制台加入即時偵測框與距離示意圖面板（`/api/proximity/preview.jpg`），並以純 PyTorch 向量化 `chunked_gla` 與攝影機最新幀排空大幅降低偵測與預覽延遲。
- **2026-12-09**：完成專案瘦身與前後端模組化重整：移除歷史未接線檔案與測試固定夾具，將 `scripts/` 依生命週期整理為 `docker/`、`dev/`、`ops/`、`workers/` 四個子目錄；將後端 `runtime_settings.py` 與 `voice_session.py` 拆分為 `src/server/settings/` 與 `src/server/voice/` 領域子模組，並將前端 `SettingsPanel.vue` 與 `useRuntimeSettings.js` 依設定分頁與領域拆分為 `web/src/components/settings/` 與 `web/src/composables/settings/`。

- **2026-12-09**：最佳化 **MeloTTS** 多段延遲與跨語系穩定性：將 Jetson `.venv-melotts` 切換至 CUDA GPU 推論並實作子句串流、跨段預合成（Lookahead Prefetch）、真預熱與 LRU 快取；補齊 `zh-TW` 近端語系提示、切換語系自動重設該場舊對話歷史、非中文模式移除衝突中文規則與 `MeloTTS` 書寫系統保底路由，並於 `melotts_worker.py` 新增日／韓文內嵌英文單字與縮寫之片假名／諺文轉寫。
- **2026-12-09**：擴充**舞台語系**為繁體中文（`zh-TW`）、English（`en-US`）、日本語（`ja-JP`）與 한국어（`ko-KR`）四語系（[ADR-0017](docs/adr/0017-session-owned-stage-language.md)）：建立統一語系註冊表 `src/config/locale.py`，升級 `edge-tts>=7.4.2` 並清理下架聲線、新增本機離線 **MeloTTS**（MIT，隔離 `.venv-melotts` Worker）與 `Google Cloud TTS` 依舞台語系自動切換，同步更新 `faster-whisper` 目標語言（`zh` / `en` / `ja` / `ko`）、LLM 與**嚴格依據拒答模式**四語輸出，以及獨立舞台與控制台四語 UI。
- **2026-12-09**：修正 Jetson Docker 映像實機建置與執行期相容性：於 `Dockerfile` 補入 `tzdata`、MuseTalk metadata 前置複製、`--upgrade-package ctranslate2` 及 `llama-server` 複製驗證，並使 `google_auth.py` 在啟用 `NOVA_AVATAR_SECRETS_DIR` 時自動將 `config/google-tts-sa.json` 解析至 `secrets/` 目錄。
- **2026-12-08**：確立 Jetson AGX Orin **Docker Compose 單一應用容器**正式部署標準（[ADR-0024](docs/adr/0024-jetson-docker-deployment.md)），移除分支內 x86 依賴與安裝腳本，將**執行期覆蓋設定**、**伺服器端憑證隔離**機密與硬體快取分離至 `/srv/nova-avatar/` 外掛目錄（`NOVA_AVATAR_{STATE,SECRETS,CACHE}_DIR`），並新增 Multi-stage `Dockerfile`（`runtime-core`／`runtime-realtime`）、`compose.yaml`、宿主初始化／離線交付腳本與 [Docker Compose 正式部署指南](docs/docker-deployment.md)，同時將裸機 `systemd` 標示為已棄用。
- **2026-12-07**：重構 `README.md` 主題架構以對齊主線文件結構，並移除 **Google Cloud TTS** 本機「雲端語音額度護欄」（`google_quota.py`）、BigQuery 帳單對帳（`google_billing.py`）與控制台額度卡片／警戒橫幅，保留 opt-in Google Cloud TTS 伺服器端憑證隔離、動態聲線清單與語速控制（見 [ADR-0021](docs/adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)）。
- **2026-12-07**：完成主線同步與多項安全、穩定與延遲優化：強化 MuseTalk UNet 與數位人資產 `weights_only=True` 安全載入並將臉部座標轉為 JSON；導入每日日誌輪替、共用原子寫入與 `scripts/prune-trash.py` 回收清理；知識庫支援動態切塊大小與逐庫忙碌狀態，並為 Vite 前端拆分 vendor chunks；統一為純串流回覆模式（移除 `legacy` 模式），搭配前處理並行、計時語意等待與首句精簡規則降低首音延遲；移除未維護／非商用歷史引擎（`Wav2Lip`、`ER-NeRF`、`TalkingGaussian`、`UltraLight`、`FunASR`）與未使用的 `zh-CN` 語系檔，僅保留 **MuseTalk（含預錄呈現）**、**faster-whisper**、**Edge TTS** 與 **Google Cloud TTS**。
- **2026-12-02**：新增具備**伺服器端憑證隔離**的 opt-in **雲端 LLM API（OpenAI 相容）** 支援（見 [ADR-0023](docs/adr/0023-allow-credentialed-cloud-llm-via-openai-api.md)），於 `src/llm/cloud_presets.py` 提供多組雲端預設與自訂 Base URL，透過受保護的 `config/llm.env` 或環境變數讀取金鑰，並強化切換探測驗證與錯誤隔離。
- **2026-12-02**：重構控制台「**知識庫與工作台**」同頁分頁工作區，將「**即時氣象查詢**」移入「**系統偏好與自訂**」，並全面移除 **Matcha-TTS** 引擎與語音蒸餾工作台。
- **2026-12-01**：將知識庫檢索替換為後端內嵌 **Haystack + Qdrant** 本機磁碟向量儲存（`data/knowledge/`）搭配按需啟動純 CPU `Owned llama-server --embedding`（[ADR-0022](docs/adr/0022-use-embedded-haystack-qdrant-knowledge.md)），並新增 opt-in **Google Cloud TTS** 引擎（[ADR-0021](docs/adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)）。

---

## 系統架構

### 專案目錄

```text
nova-avatar/
├── config/                         # 預設設定、商用基線與本機金鑰範本（實際 .env 與 overrides 不入 Git）
│   ├── config.yaml                 # 預設服務設定
│   ├── config_commercial.yaml      # Phase A 商用審查設定檔基線
│   ├── config_jetson*.yaml         # Jetson 對話、朗讀與即時診斷設定檔
│   ├── cwa.env.example             # 中央氣象署 API Key 範本
│   ├── google_tts.env.example      # Google Cloud TTS Service Account 路徑範本
│   └── llm.env.example             # 雲端 OpenAI 相容 LLM API 金鑰範本
├── src/                            # 後端核心原始碼
│   ├── server/                     # aiohttp / WebRTC 服務、對話會話、routes/、settings/、voice/ 與 reply_streaming/
│   ├── vad/                        # Silero 串流語音端點偵測
│   ├── asr/                        # 語音轉文字（faster-whisper）
│   ├── llm/                        # LLM 路由、雲端預設與憑證解析 (cloud_presets.py)、Owned llama-server、回覆規則與看板協定
│   ├── tts/                        # TTS 引擎工廠、PCM 輸出、google_auth.py 與 engines/（edge、google、melo）
│   ├── avatars/                    # 數位人引擎（musetalk、prerecorded）與安全資產載入（asset_io.py）
│   ├── scene/                      # 綠幕色鍵去背與共用舞台背景合成
│   ├── knowledge/                  # 內嵌 Haystack + Qdrant 知識庫服務、文件解析、EmbeddingSupervisor 與範圍設定
│   ├── vision/                     # LibreYOLO GTR 人物靠近偵測（gtr/）與狀態機／Worker 協調（proximity.py）
│   ├── weather/                    # 中央氣象署天氣閘門與查詢工具
│   ├── config/                     # 設定載入、env_file 解析、出廠預設與 runtime_overrides.yaml 持久化
│   └── utils/                      # 路徑、每日日誌輪替、共用原子寫入／回收站工具與 WebRTC 工具
├── Dockerfile                      # ARM64 SM 8.7 Multi-stage 建置檔（runtime-core / runtime-realtime）
├── compose.yaml                    # Jetson 單一應用容器正式部署設定（掛載 /srv/nova-avatar/*）
├── .env.docker.example             # Docker Compose 環境變數範本（實際 .env.docker 不入 Git）
├── .dockerignore                   # 排除大型模型權重、狀態、機密與本機遺留目錄
├── web/                            # Vue 3 + Vite 前端（控制台 `/`、components/settings/、composables/settings/ 與獨立舞台 `/stage.html`）
├── scripts/                        # 依生命週期分組的腳本（docker/、dev/、ops/、workers/）
├── models/ & llama/                # Whisper／MuseTalk／嵌入 GGUF 與語言模型權重（不入 Git）
├── data/                           # 數位人素材、背景、知識庫向量索引與執行期資料（不入 Git）
├── docs/                           # 系統文件、Docker 部署指南、架構決策紀錄（ADR 0001–0024）與合規稽核清單
├── tests/                          # Python pytest 測試套件
└── CONTEXT.md                      # 專案共通領域詞彙表
```

### 核心引擎與功能組合

| 環節 | 預設／基線項目 | 可選項目 | 說明與授權邊界（詳見 [docs/models.md](docs/models.md)） |
| --- | --- | --- | --- |
| 數位人呈現 | `prerecorded`（預錄呈現，Phase A 基線） | MuseTalk v1.5（FP16 TensorRT UNet + TAESD） | MuseTalk 程式碼 MIT（TME）；`weights_only=True` 安全載入與 JSON 座標；測試角色 `musetalk_1` 僅限 POC |
| 端點偵測（VAD） | Silero VAD（服務端串流） | — | 預設靜音 300 ms 判定發話結束；支援免按對話、按住說話與插話打斷 |
| 語音辨識（STT） | `faster-whisper` `small`（CUDA） | 其他 Whisper 大小 | MIT；支援繁中／English／日本語／한국어與舞台目標語言同步 |
| 回答模型（LLM） | `Owned llama-server`（CUDA，預設 `Gemma-4-E2B` + `mmproj`） | Ollama、opt-in 雲端 OpenAI 相容端點 | Gemma-4-E2B 官方標示 Apache-2.0；雲端 API 採 `config/llm.env` 憑證隔離（[ADR-0023](docs/adr/0023-allow-credentialed-cloud-llm-via-openai-api.md)） |
| 知識庫檢索（RAG） | 內嵌 Haystack + Qdrant 本機磁碟儲存 | CPU `Owned llama-server --embedding`（預設 `bge-m3`） | Apache-2.0（Haystack/Qdrant）；支援動態切塊上限與**嚴格依據拒答模式**（[ADR-0022](docs/adr/0022-use-embedded-haystack-qdrant-knowledge.md)） |
| 語音合成（TTS） | `Edge TTS`（**僅供內部 POC**） | `MeloTTS`（本機離線 CUDA 四語系）／`Google Cloud TTS`（opt-in） | `edge-tts` LGPLv3；`MeloTTS` MIT（隔離 `.venv-melotts`、子句串流與預取、日／韓英文轉寫）；Google Cloud TTS 採伺服器端憑證隔離（[ADR-0021](docs/adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)） |
| 天氣查詢（內建） | 關閉（需設定 `config/cwa.env`） | 中央氣象署 CWA OpenData | 兩階段輕量閘門，一般對話 0 ms 額外延遲（[ADR-0019](docs/adr/0019-single-role-weather-tool-on-jetson.md)） |
| 人物靠近偵測（內建） | 關閉（需接攝影機並於控制台啟用） | `LibreGTRs-seg` + `LibreGTRs-depth` | 內建 MIT LibreYOLO GTR 推論子集（`src/vision/gtr/`），無人時跳過深度估測（[ADR-0018](docs/adr/0018-libreyolo-proximity-sensing.md)） |

### 系統資料流

```mermaid
flowchart LR
    Device["桌機 / 平板 / 手機<br/>(:8010 HTTPS 單一入口)"] -->|WebRTC 音訊 / 控制| VAD["Silero VAD"]
    VAD --> STT["STT<br/>faster-whisper"]
    STT --> Gate{"並行前處理<br/>天氣閘門 / 本機知識庫 (Haystack + Qdrant) / 附件"}
    Gate --> LLM["LLM<br/>Owned llama-server (CUDA) / 雲端 API (opt-in)"]
    LLM --> TTS["TTS<br/>Edge TTS / MeloTTS / Google Cloud TTS (opt-in)"]
    TTS --> Avatar["數位人<br/>預錄呈現 / MuseTalk"]
    Avatar --> Scene["綠幕去背與舞台背景"]
    Scene -->|WebRTC 影音、字幕、看板、事件| Device
```

---

## 運作流程

### 1. 即時對話輪次（純串流模式）

```text
訪客語音 / 文字 / 推薦提問
  └─▶ Silero VAD 切分 ──▶ faster-whisper 轉寫 ──▶ 語音品質閘門
        ├─▶（並行）CWA 天氣閘門判斷
        ├─▶（並行）Haystack + Qdrant 本機知識庫檢索（2.0 秒預算；可開啟嚴格依據拒答）
        └─▶（並行）本輪對話附件準備（PDF / 圖片）
              └─▶ 單一 LLM 純串流生成（口語 / 看板協定 + 首句精簡規則 + 計時語意等待）
                    └─▶ TTS 合成 PCM ──▶ 數位人嘴型 / 預錄 + 綠幕合成（音訊主時鐘）──▶ WebRTC 輸出
```

- **輪次隔離與已播提交**：取消或插話即於輸出邊界丟棄未播放片段，僅將實際送出音訊的內容寫入對話記憶；串流斷路器開啟時直接播報固定降級提示。
- **跨裝置單一活躍舞台**：`max_session: 1` 避免多路並發爭搶 Orin 統一記憶體，支援跨裝置提示與一鍵接管（[ADR-0020](docs/adr/0020-single-active-stage-takeover-and-session-guard.md)）。
- **四語舞台與兩階段閒置重置**：支援 `zh-TW` / `en-US` / `ja-JP` / `ko-KR` 舞台語系獨立切換、舞台歡迎詞與 0–4 題推薦提問；回答結束閒置達設定秒數（預設 10 秒）清除畫面保留記憶，閒置達 120 秒執行場次完整清空。

### 2. 本機知識庫與工作台（Haystack + Qdrant）

系統內嵌 **Haystack + Qdrant 本機磁碟向量儲存**（無需 Docker），集中於控制台 **「設定 → 知識庫與工作台」** 同頁分頁操作（詳見 [knowledge.md](docs/knowledge.md)）：

1. **知識庫檢索（`KnowledgeSettings.vue`）**：設定數位人知識範圍、**嚴格依據拒答模式**（`strict_grounding`）與自訂拒答話術，保存於 `config/knowledge_settings.yaml`。
2. **知識庫工作台（`KnowledgeWorkbench.vue`）**：建立／維護知識庫、上傳 `.txt`／`.md`／`.pdf`／`.docx`（≤ 20 MB）、線上編輯筆記、唯讀 Chunks 預覽（依目前嵌入模型 context 動態限制切塊上限）、檢索相似度測試，以及管理與一鍵下載 `models/knowledge/` GGUF 嵌入模型（按需啟動純 CPU `Owned llama-server --embedding`，`-ngl 0`）。

### 3. 對話附件、舞台輸入與氣象查詢

- **對話附件**：支援於控制台與舞台上傳 PDF 或圖片進行多輪追問，逐輪勾選**本輪參考附件**，不寫入永久知識庫（[ADR-0018](docs/adr/0018-session-owned-conversation-attachments.md)）。
- **即時氣象查詢**：於控制台「**設定 → 系統偏好與自訂**」啟用工具、設定場域預設縣市／鄉鎮市區並測試查詢，亦支援對話臨時指定地點查詢。

---

## 安裝

### 環境需求

| 項目 | 需求 |
| --- | --- |
| 硬體與作業系統 | NVIDIA Jetson AGX Orin（ARM64）、Ubuntu 24.04 LTS、JetPack 7 / L4T R39.2.1 |
| CUDA 與工具鏈 | CUDA Toolkit 13.2（`/usr/local/cuda`）、cuDNN 9、Python 3.11（[uv](https://docs.astral.sh/uv/)）、Node.js 22 與 npm |
| 系統套件 | `ffmpeg ninja-build cmake build-essential libopenblas-dev pkg-config lsof openssl` |

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg ninja-build cmake build-essential libopenblas-dev pkg-config lsof openssl
```

### 安裝與建置步驟

```bash
# 1. 取得專案並以 Docker Compose 多階段建置（或依 docs/docker-deployment.md 匯出映像）
git clone --branch jetson-orin https://github.com/s0966066980/nova-avatar.git
cd nova-avatar
bash scripts/docker/docker-build-export.sh --target runtime-core --tag nova-avatar:jetson-core
```

### 準備模型、素材與本機金鑰（不入 Git）

| 項目 | 本機位置 | 準備方式 |
| --- | --- | --- |
| LLM 與視覺投影（預設 Gemma-4-E2B） | `llama/` | 下載 `gemma-4-E2B_q4_0-it.gguf` 與 `gemma-4-E2B-it-mmproj.gguf`（見下方指令） |
| 語音辨識（預設 `whisper-small`） | `models/whisper-small/` | 準備 CTranslate2 格式 Whisper `small`（`base` 可於首次執行自動下載） |
| 數位人角色素材 | `data/avatars/musetalk_1/` | 預設角色（含 `prerecorded/` 待機與說話影片素材） |
| 知識庫嵌入 GGUF（選用） | `models/knowledge/` | 於控制台「設定 → 知識庫與工作台」一鍵下載建議模型（預設 `bge-m3`）或放入 `.gguf` |
| MuseTalk 權重與 TAESD（即時模式用） | `models/musetalk/`、`.local/jetson/` | `bash scripts/ops/download_musetalk_weights.sh`，並依 [realtime-avatar.md](docs/realtime-avatar.md) 準備 TAESD 與 TRT engine |
| 外部 API 金鑰（選用，皆採 `chmod 600`） | `config/{cwa,google_tts,llm}.env` | 複製對應 `*.env.example` 並填入本機金鑰或 Service Account 路徑，步驟見 [API 申請與匯入教學](docs/api-setup-guide.md) |

```bash
# 下載 Gemma-4-E2B QAT q4_0 GGUF 與多模態 mmproj（固定 revision）
uvx --from huggingface_hub hf download google/gemma-4-E2B-it-qat-q4_0-gguf \
  gemma-4-E2B_q4_0-it.gguf gemma-4-E2B-it-mmproj.gguf \
  --revision 675cff42a74c774d6cb76f76d8eacb49b48c9b93 \
  --local-dir llama
```

---

## 首次設定

1. **產生多 SAN HTTPS 憑證**：跨裝置開啟麥克風與 WebRTC 音訊必須使用受信任的 HTTPS：
   ```bash
   bash scripts/ops/create_ssl_certs.sh
   # 若需額外指定網域或 Tailscale Host：
   # bash scripts/ops/create_ssl_certs.sh --host orin.tailnet.ts.net
   ```
2. **客戶端裝置匯入 Root CA**：僅傳送 `ssl_certs/rootCA.crt`（切勿傳送 `*.key`）並完成系統信任（步驟見 [https-device-trust.md](docs/https-device-trust.md)）。
3. **設定選用 API 金鑰**：選用 Google Cloud TTS（`config/google_tts.env`）、CWA 天氣（`config/cwa.env`）或雲端 LLM（`config/llm.env`）請參考 [api-setup-guide.md](docs/api-setup-guide.md)。

---

## 啟動與使用

### 方式 A：Docker Compose 單一應用容器（Jetson 正式部署標準）

依據 [ADR-0024](docs/adr/0024-jetson-docker-deployment.md)，正式交付採**預建映像＋宿主外掛資料**模式：程式碼與執行環境在映像內，模型、素材、設定與金鑰全部留在宿主 `/srv/nova-avatar/`，升級不遺失資料。詳細離線 tarball／Registry 交付與回滾請見 [Docker Compose 正式部署指南](docs/docker-deployment.md)。

#### 1. 首次建置與啟動

```bash
# ① 建置映像（預設 runtime-core 預錄呈現；若需 MuseTalk 即時嘴型，改 --target runtime-realtime）
bash scripts/docker/docker-build-export.sh --target runtime-core --tag nova-avatar:jetson-core

# ② 建立宿主資料目錄（只需做一次，之後升級映像不用重複）
sudo mkdir -p /srv/nova-avatar && sudo chown "$USER:$USER" /srv/nova-avatar
bash scripts/docker/docker-init-host.sh /srv/nova-avatar

# ③ 複製既有權重、素材與憑證進 /srv/nova-avatar/
rsync -a models/ /srv/nova-avatar/models/
rsync -a llama/  /srv/nova-avatar/llama/
rsync -a data/   /srv/nova-avatar/data/
rsync -a ssl_certs/ /srv/nova-avatar/ssl_certs/
cp -a config/runtime_overrides.yaml config/knowledge_settings.yaml /srv/nova-avatar/state/ 2>/dev/null || true
cp -a config/cwa.env config/google_tts.env config/google-tts-sa.json config/llm.env /srv/nova-avatar/secrets/ 2>/dev/null || true
chmod 600 /srv/nova-avatar/secrets/* 2>/dev/null || true

# ④ 設定環境檔並啟動（:8010 單一入口，保留 Owned llama-server）
cp .env.docker.example .env.docker   # 依需要修改 NOVA_IMAGE、NOVA_CONFIG_FILE
docker compose --env-file .env.docker up -d
```

#### 2. 開啟前台與後台

容器啟動後直接用瀏覽器開啟（本機可將 `<orin-host>` 改為 `127.0.0.1`；跨裝置連入請先依 [https-device-trust.md](docs/https-device-trust.md) 信任憑證以啟用麥克風）：

| 入口 | 預設位址 | 說明與存取權限 |
| --- | --- | --- |
| **後台（Web 控制台）** | `https://<orin-host>:8010/` | 管理模型、角色、聲音、知識庫與回覆規則 |
| **前台（數位人舞台）** | `https://<orin-host>:8010/stage.html` | 訪客免登入直接語音／文字互動（受單一活躍舞台接管保護） |
| **健康檢查** | `https://<orin-host>:8010/health` | 公開，可用 `curl -sk https://127.0.0.1:8010/health` 驗證 |

#### 3. 之後修改程式如何重新 Build 與常用指令

只要沒動到底層編譯版本，Docker cache 會自動略過耗時的 `CTranslate2`／`llama.cpp` 編譯，重 build 通常只需數十秒：

```bash
# 修改 src/、web/src/ 或 config/config_*.yaml 後重新建置並重啟容器
bash scripts/docker/docker-build-export.sh --target runtime-core --tag nova-avatar:jetson-core
docker compose --env-file .env.docker up -d

# 常用維運：查看即時日誌 / 停止服務
docker compose --env-file .env.docker logs -f
docker compose --env-file .env.docker down
```

- 在控制台修改設定、切換模型或上傳知識庫文件會直接寫入 `/srv/nova-avatar/state/` 與 `data/`，**不需要重新 build**。
- 若需將映像離線交付到另一台 Orin，建置時加上 `--export dist/nova-avatar-jetson-core.tar.gz`，目標機以 `gunzip -c <檔名> | docker load` 匯入即可。

> 既有裸機 `systemd --user` 層已移除，正式常駐部署請使用上方 Docker Compose 流程。本機手動啟動單一入口仍可使用：
> ```bash
> bash scripts/dev/start-server.sh config/config_commercial.yaml
> ```

### 方式 B：前景開發與診斷模式

| 指令 | 設定檔 | 用途 |
| --- | --- | --- |
| `bash scripts/dev/start-jetson.sh` | `config/config_jetson.yaml` | **開發期雙埠模式**：同時啟動 `:8010` 後端與 `:3000` Vite HMR |
| `bash scripts/dev/start-jetson.sh --prod` | `config/config_jetson.yaml` | CUDA 檢查後轉交 `scripts/dev/start-server.sh` 以 `:8010` 單一入口執行 |
| `bash scripts/dev/start-jetson.sh --read-aloud` | `config/config_jetson_read_aloud.yaml` | 固定文字朗讀驗證，不載入 LLM／VAD／ASR |
| `bash scripts/dev/start-jetson.sh --realtime` | `config/config_jetson_realtime.yaml` | 單一會話音畫同步與低延遲診斷，不載入 LLM／VAD／ASR |

> 日誌預設按日輪替並保留 14 天（`logs/`）；過期回收站 `.deleted` 檔案可用 `uv run python scripts/ops/prune-trash.py`（加上 `--yes` 實際刪除）清理。

---

## 開發與檢查

提交與發布前依序執行：

```bash
uv run python scripts/ops/check-cuda.py --models                            # 真實 CUDA 模型推論自檢
uv run python scripts/ops/check-integration.py                              # 品牌、授權、整合、秘密防漏與商用基線稽核
uv run python scripts/ops/check-integration.py config/config_commercial.yaml  # 驗證 Phase A 商用審查設定檔
uv run pytest                                                           # Python 完整測試套件
cd web && npm test && npm run build                                     # 前端測試與 production build
```

實機 50 輪預錄呈現穩定性與斷線恢復 soak 壓測指令見 [jetson-orin.md](docs/jetson-orin.md#orin-50-輪預錄呈現連續語音-soak-與異常恢復驗證)（`scripts/ops/run_voice_soak.py --presentation prerecorded`）。

---

## 文件與授權標註

### 進階文件索引

完整索引見 [docs/README.md](docs/README.md)。

| 主題 | 文件 |
| --- | --- |
| 系統架構與原始碼對照 | [architecture.md](docs/architecture.md) |
| Jetson Docker Compose 正式部署與離線交付 | [docker-deployment.md](docs/docker-deployment.md) |
| 各項 API 與憑證申請／匯入教學 | [api-setup-guide.md](docs/api-setup-guide.md) |
| 使用的模型與授權清單 | [models.md](docs/models.md) |
| 商用交付前合規檢查（Phase A） | [commercial-release-checklist.md](docs/commercial-release-checklist.md) |
| 軟體組合與授權邊界 | [software-stack.md](docs/software-stack.md) |
| Orin 建置、Soak 與 CUDA 驗證 | [jetson-orin.md](docs/jetson-orin.md) |
| 跨裝置 HTTPS 憑證信任指南 | [https-device-trust.md](docs/https-device-trust.md) |
| 對話模型、規則、附件與知識庫 | [llm-reply-rules.md](docs/llm-reply-rules.md) · [conversation-attachments.md](docs/conversation-attachments.md) · [knowledge.md](docs/knowledge.md) |
| 預錄呈現與即時／朗讀診斷 | [prerecorded-avatars.md](docs/prerecorded-avatars.md) · [realtime-avatar.md](docs/realtime-avatar.md) · [fixed-read-aloud.md](docs/fixed-read-aloud.md) |
| 領域詞彙與架構決策 | [CONTEXT.md](CONTEXT.md) · [ADR 目錄](docs/adr/) |

### 授權與來源標註

- **Nova Avatar** 獨立撰寫的程式碼採 [Apache-2.0](LICENSE) 授權。
- **MuseTalk** 程式碼採 MIT 授權（Copyright Tencent Music Entertainment Group）；其模型權重及相依套件另受各自條款約束。
- 歷史版本曾包含的 **Wav2Lip** 僅供 **Research / Non-commercial**，現已自專案移除；相關聲明保留於 `third_party/licenses/` 供查閱。
- Haystack、Qdrant、pypdf、python-docx、嵌入模型（如 BGE-M3）、中央氣象署 API、外部語音／雲端模型服務（Edge TTS、Google Cloud TTS、OpenAI 相容端點）與各語言模型權重皆受各自獨立授權約束，根目錄授權不涵蓋它們的權重與外部服務。
- 詳見 [NOTICE](NOTICE)、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 與 [來源標註稽核](docs/source-attribution-audit.md)。
