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
├── web/              控制台（/）與數位人舞台（/stage.html）前端（Vue 3 + Vite）
├── config/           預設設定、Phase A 商用基線與本機金鑰範本（實際 .env 與 overrides 不入 Git）
├── Dockerfile        ARM64 SM 8.7 Multi-stage 建置檔（runtime-core / runtime-realtime）
├── compose.yaml      Jetson 單一應用容器正式部署設定（外掛 /srv/nova-avatar/*）
├── .env.docker.example  Docker Compose 環境變數範本（實際 .env.docker 不入 Git）
├── scripts/          依生命週期分組的腳本（docker/、dev/、ops/、workers/）
├── docs/             系統文件、Docker 部署指南、ADR 決策紀錄與合規稽核清單
├── tests/            跨層整合、授權與依賴契約測試
├── models/、llama/   Whisper／MuseTalk／嵌入 GGUF 與語言模型權重（執行期掛載，不入 Git）
├── data/             數位人素材、背景與知識庫向量索引（執行期掛載，不入 Git）
└── CONTEXT.md        專案共通領域詞彙表
```

進階文件：[文件總覽](docs/README.md) · [系統架構](docs/architecture.md) · [Docker 部署](docs/docker-deployment.md) · [模型與授權](docs/models.md) · [知識庫](docs/knowledge.md) · [API 設定](docs/api-setup-guide.md) · [領域詞彙](CONTEXT.md)

### 核心引擎組合

| 層級 | 預設引擎 | 可選項目 | 備註 |
| --- | --- | --- | --- |
| 數位人呈現 | `prerecorded`（預錄呈現，Phase A 基線） | MuseTalk v1.5（FP16 TensorRT UNet + TAESD） | MuseTalk 採 MIT 授權；`weights_only=True` 安全載入與 JSON 座標 |
| 端點偵測（VAD） | Silero VAD（服務端串流） | — | 預設靜音 300 ms 判定發話結束；支援免按對話、按住說話與插話打斷 |
| 語音辨識（STT） | `faster-whisper` `small`（CUDA） | 其他 Whisper 大小 | 支援繁中／English／日本語／한국어與舞台目標語言同步 |
| 回答模型（LLM） | `Owned llama-server`（CUDA，預設 `Gemma-4-E2B` + `mmproj`） | Ollama、opt-in 雲端 OpenAI 相容端點 | 雲端 API 採 `config/llm.env` 憑證隔離（[ADR-0023](docs/adr/0023-allow-credentialed-cloud-llm-via-openai-api.md)） |
| 知識庫檢索（RAG） | 內嵌 Haystack + Qdrant 本機磁碟儲存 | CPU `Owned llama-server --embedding`（預設 `bge-m3`） | 支援動態切塊上限與嚴格依據拒答（[ADR-0022](docs/adr/0022-use-embedded-haystack-qdrant-knowledge.md)） |
| 語音合成（TTS） | `Edge TTS`（**僅供開發**） | `MeloTTS`（本機離線 CUDA 四語）／`Google Cloud TTS`（opt-in） | `MeloTTS` 採隔離 `.venv-melotts` 與預熱；Google 採憑證隔離（[ADR-0021](docs/adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)） |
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
                    └─▶ TTS 合成 PCM ──▶ 數位人預錄 / MuseTalk 渲染（音訊主時鐘）──▶ WebRTC 輸出
```

- **輪次隔離與已播提交**：取消或插話即於輸出邊界丟棄未播放片段，僅將實際送出音訊的內容寫入對話記憶；串流斷路器開啟時直接播報固定降級提示。
- **跨裝置單一活躍舞台**：`max_session: 1` 避免多路並發爭搶 Orin 統一記憶體，支援跨裝置提示與一鍵接管（[ADR-0020](docs/adr/0020-single-active-stage-takeover-and-session-guard.md)）。
- **四語舞台與兩階段閒置重置**：支援 `zh-TW`／`en-US`／`ja-JP`／`ko-KR` 舞台語系獨立切換、舞台歡迎詞與 0–4 題推薦提問；回答結束閒置達設定秒數（預設 10 秒）清除畫面保留記憶，閒置達 120 秒執行場次完整清空。

### 2. 本機知識庫與嵌入模型工作台

系統內嵌 **Haystack + Qdrant 本機磁碟向量儲存**（`data/knowledge/`，無需額外資料庫容器），集中於控制台 **「設定 → 知識庫與工作台」** 操作（詳見 [knowledge.md](docs/knowledge.md)）：

1. **知識庫檢索**：設定數位人知識範圍、**嚴格依據拒答模式**（`strict_grounding`）與自訂拒答話術，保存於 `config/knowledge_settings.yaml`。
2. **知識庫工作台（`KnowledgeWorkbench.vue`）**：建立／維護知識庫、上傳 `.txt`／`.md`／`.pdf`／`.docx`（單檔上限 20 MB）、線上編輯筆記、唯讀切分片段（Chunks）預覽與相似度測試，並以按需啟動的純 CPU `Owned llama-server --embedding`（`-ngl 0`）建立索引。

### 3. 人物靠近迎賓、對話附件與氣象查詢

- **人物靠近迎賓（LibreYOLO GTR）**：人員進入設定距離前鎖定舞台麥克風收音；偵測到人後播報第一段招呼詞「請選擇使用語言」並彈出透明毛玻璃四語視窗（`中文`／`English`／`日本語`／`한국어`），點選後立即以預熱的 MeloTTS 秒切語系、播報對應語音歡迎詞並開放互動；可於控制台「**迎賓與靠近偵測**」調整參數並於即時演播控制台查看偵測示意圖。
- **對話附件**：支援於控制台與舞台上傳 PDF 或圖片進行多輪追問，逐輪勾選本輪參考附件，不寫入永久知識庫（[ADR-0018](docs/adr/0018-session-owned-conversation-attachments.md)）。
- **即時氣象查詢**：於控制台「**設定 → 系統偏好與自訂**」啟用 CWA 工具與預設縣市／鄉鎮市區，亦支援對話臨時指定地點查詢。

## 安裝

### 環境需求

| 項目 | 需求 |
| --- | --- |
| 硬體與作業系統 | NVIDIA Jetson AGX Orin（ARM64）、Ubuntu 24.04 LTS、JetPack 7／L4T R39.2.1 |
| CUDA 與工具鏈 | CUDA Toolkit 13.2（`/usr/local/cuda`）、cuDNN 9、Python 3.11（[uv](https://docs.astral.sh/uv/)）、Node.js 22 與 npm |
| 系統套件 | `ffmpeg`、`ninja-build`、`cmake`、`build-essential`、`libopenblas-dev`、`pkg-config`、`lsof`、`openssl` |
| 容器執行環境 | Docker Engine、Docker Compose v2 與 NVIDIA Container Runtime |

Ubuntu 基礎系統套件：

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg ninja-build cmake build-essential libopenblas-dev pkg-config lsof openssl
```

### 安裝步驟

```bash
git clone --branch jetson-orin https://github.com/s0966066980/nova-avatar.git
cd nova-avatar

# 1. 建置 Docker 映像（預設 runtime-core 預錄呈現；即時嘴型改 --target runtime-realtime）
bash scripts/docker/docker-build-export.sh --target runtime-core --tag nova-avatar:jetson-core

# 2. 產生多 SAN HTTPS 憑證（可加 --host <網域或Tailscale主機名稱>）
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
4. **數位人素材（`data/avatars/musetalk_1/`）**：預設角色目錄，含 `prerecorded/` 待機與說話影片素材；亦可於控制台上傳影片匯入。
5. **MuseTalk 即時模式權重與 TAESD（選用）**：執行 `bash scripts/ops/download_musetalk_weights.sh`，並依 [realtime-avatar.md](docs/realtime-avatar.md) 準備 TAESD 與 TensorRT engine。

## 首次設定

1. **初始化宿主資料目錄 `/srv/nova-avatar/`**：依據 [ADR-0024](docs/adr/0024-jetson-docker-deployment.md)，模型、素材、憑證與執行期設定皆掛載於宿主目錄，升級映像不遺失資料：

   ```bash
   sudo mkdir -p /srv/nova-avatar && sudo chown "$USER:$USER" /srv/nova-avatar
   bash scripts/docker/docker-init-host.sh /srv/nova-avatar

   rsync -a models/ /srv/nova-avatar/models/
   rsync -a llama/  /srv/nova-avatar/llama/
   rsync -a data/   /srv/nova-avatar/data/
   rsync -a ssl_certs/ /srv/nova-avatar/ssl_certs/
   cp -a config/runtime_overrides.yaml config/knowledge_settings.yaml /srv/nova-avatar/state/ 2>/dev/null || true
   ```

2. **區網 HTTPS 憑證信任**：跨裝置開啟麥克風必須使用受信任的 HTTPS；將 `ssl_certs/rootCA.crt`（切勿傳送 `*.key`）匯入客戶端裝置信任根憑證，步驟見 [https-device-trust.md](docs/https-device-trust.md)。
3. **外部 API 金鑰（選用，皆 `chmod 600`）**：依需求複製 `config/{cwa,google_tts,llm}.env.example` 填入設定後置入 `/srv/nova-avatar/secrets/`，步驟見 [api-setup-guide.md](docs/api-setup-guide.md)。

## 啟動與使用

### Docker Compose 啟動

正式部署流程與離線 tarball／Registry 交付詳見 [Docker Compose 正式部署指南](docs/docker-deployment.md)：

```bash
cp .env.docker.example .env.docker   # 依需要調整 NOVA_IMAGE、NOVA_CONFIG_FILE
docker compose --env-file .env.docker up -d
```

| 入口 | 預設位址 | 存取權限 |
| --- | --- | --- |
| 控制台 | `https://<orin-host>:8010/` | 管理模型、角色、知識庫、迎賓與回覆規則 |
| 數位人舞台 | `https://<orin-host>:8010/stage.html` | 訪客免登入直接互動（受單一活躍舞台接管保護） |
| 健康檢查 | `https://<orin-host>:8010/health` | 公開，可用 `curl -sk https://127.0.0.1:8010/health` 驗證 |

### 重建更新與本機開發模式

- **程式修改後重建**：修改 `src/`、`web/src/` 或 `config/config_*.yaml` 後重新執行 `docker-build-export.sh` 與 `docker compose --env-file .env.docker up -d`（未動到底層編譯依賴時可重用 Docker cache）；控制台修改設定與知識庫會直接寫入 `/srv/nova-avatar/`，無需重建。常用指令：`docker compose --env-file .env.docker logs -f`／`down`，離線交付可於建置時加 `--export dist/nova-avatar-jetson-core.tar.gz`。
- **本機開發與診斷模式**：
  - 雙埠開發模式（`:8010` 後端 + `:3000` Vite HMR）：`bash scripts/dev/start-jetson.sh`
  - 單一入口驗證：`bash scripts/dev/start-jetson.sh --prod` 或 `bash scripts/dev/start-server.sh config/config_commercial.yaml`
  - 朗讀／即時診斷：`bash scripts/dev/start-jetson.sh --read-aloud`／`--realtime`

## 開發與檢查

提交與發布前依序執行：

```bash
uv run python scripts/ops/check-cuda.py --models
uv run python scripts/ops/check-integration.py
uv run python scripts/ops/check-integration.py config/config_commercial.yaml
uv run pytest
cd web && npm test && npm run build
```

實機 50 輪預錄呈現穩定性與斷線恢復 soak 壓測見 [jetson-orin.md](docs/jetson-orin.md)。

## 授權與來源

Nova Avatar 自行撰寫的程式碼採 [Apache-2.0](LICENSE) 授權。MuseTalk 程式碼採 MIT 授權（Copyright Tencent Music Entertainment Group），內建 LibreYOLO GTR 推論子集採 MIT 授權；第三方模型、權重、語音、套件（包含 Haystack、Qdrant、BGE-M3、faster-whisper、MeloTTS、Edge TTS、Google Cloud TTS、中央氣象署 API 及外部 OpenAI 相容端點）均受各自條款約束，不繼承根目錄 Apache-2.0 授權。詳細軟體清單與來源歸屬稽核見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、[NOTICE](NOTICE) 與 [來源標註稽核](docs/source-attribution-audit.md)。

## 最近更新紀錄

- **2026-12-10**：精簡並重整 `jetson-orin` 分支 `README.md` 版面與章節結構以對齊 `main` 分支格式，保留 Jetson Docker Compose 部署、四語舞台流程與 LibreYOLO GTR 迎賓偵測等分支規格。
- **2026-12-10**：改版獨立舞台（`web/stage.html`）進場與迎賓互動流程：取消首次進入全螢幕語言遮罩，改為直接顯示數字人並於偵測到人且選語前鎖定麥克風收音；人員靠近觸發第一段招呼詞「請選擇使用語言」並彈出透明毛玻璃四語視窗（`中文` / `English` / `日本語` / `한국어`），點選後立即以預熱完成的 MeloTTS 秒切語系、播報對應語音歡迎詞並開放收音；同步縮小舞台圖示、移除錄影與收合看板按鈕，右上角改為點擊語言圖示向下彈出四語選單。
- **2026-12-10**：將人物靠近自動打招呼改為內建 **MIT 授權 LibreYOLO（GTR）** 推論子集（`src/vision/gtr/`、`LibreGTRs-seg.pt` + `LibreGTRs-depth.pt`，[ADR-0018](docs/adr/0018-libreyolo-proximity-sensing.md)），移除 AGPL-3.0 Ultralytics 與 `.venv-yolo`；整合「迎賓與靠近偵測」獨立分頁與即時偵測示意圖面板（`/api/proximity/preview.jpg`），並以純 PyTorch 向量化 `chunked_gla` 與最新幀排空大幅降低延遲。
- **2026-12-09**：完成專案瘦身與前後端模組化重整，將 `scripts/` 依生命週期整理為 `docker/`、`dev/`、`ops/`、`workers/`，並拆分 `src/server/{settings,voice}/` 與 `web/src/{components,composables}/settings/`；同步最佳化 **MeloTTS** CUDA 子句串流、跨段預取、真預熱與日／韓內嵌英文轉寫。
- **2026-12-09**：擴充舞台與語音辨識／合成為 `zh-TW`、`en-US`、`ja-JP`、`ko-KR` 四語系（[ADR-0017](docs/adr/0017-session-owned-stage-language.md)），並修正 Jetson Docker 映像實機建置與執行期相容性。
- **2026-12-08**：確立 Jetson AGX Orin **Docker Compose 單一應用容器**正式部署標準（[ADR-0024](docs/adr/0024-jetson-docker-deployment.md)），將設定、機密與快取外掛至 `/srv/nova-avatar/`，新增 Multi-stage `Dockerfile`、`compose.yaml` 與 [Docker Compose 正式部署指南](docs/docker-deployment.md)。
