# Nova Avatar

Nova Avatar 是即時對話數位人系統。瀏覽器透過 WebRTC 雙向傳輸音視訊，核心依序完成語音端點偵測（VAD）、語音辨識（STT）、角色路由與檢索、回答生成（LLM）、語音合成（TTS）與數位人嘴型渲染，將即時影音與字幕送回瀏覽器。

**部署範圍**：預設只接受本機連線；需要時可[開放給可信任的區網或 VPN](#首次設定)。控制台與數位人舞台皆免登入，任何能連到伺服器的人都能修改雲端金鑰、使用付費服務及永久刪除素材。請勿將服務直接公開到網際網路。

首次部署請從[安裝步驟](#安裝步驟)開始。已有環境可直接[啟動服務](#一鍵啟動)，再從[控制台與舞台入口](#控制台與舞台入口)驗證對話。

> 本專案由 Kedreamix/Linly-Talker-Stream 衍生，現由 HongXian0903 獨立維護。
> 上游與第三方授權見 [NOTICE](NOTICE) 與 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 目錄

- [系統架構](#系統架構)
- [運作流程](#運作流程)
- [安裝](#安裝)
- [首次設定](#首次設定)
- [既有部署升級](#既有部署升級)
- [啟動與使用](#啟動與使用)
- [開發與檢查](#開發與檢查)
- [授權與來源](#授權與來源)

## 系統架構

### 處理層與專案目錄

程式碼依處理層劃分，各層維持獨立的 `pyproject.toml` 與 `README.md`（除 `contracts/` 外也各有 `tests/`，原因見 [contracts/README.md](contracts/README.md)），由 `lint-imports` 強制層邊界（處理層之間不互相呼叫，一律經由核心）：

```text
nova-avatar/
├── contracts/        nova_contracts：跨層共用 Pydantic 型別、Protocol 與 OpenAPI
├── core/             nova_core：伺服器、路由存取控制、輪次編排、VAD、數位人設定檔
├── services/
│   ├── stt/          nova_stt：語音轉文字（faster-whisper）
│   ├── llm/          nova_llm：回答模型、交接路由、天氣工具、Haystack+Qdrant 知識庫、網頁搜尋
│   └── tts/          nova_tts：語音合成（Edge TTS、Google Cloud TTS、MagpieTTS）
├── avatar/           nova_render：MuseTalk 數位人渲染與綠幕演播場景合成
├── web/              控制台與數位人舞台前端（Vue 3 + Vite）
├── config/           執行設定檔範本與預設值（機密、執行期覆寫另存）
├── scripts/          跨層安裝、啟動、憑證與驗證腳本
├── tests/            跨層整合、授權與依賴契約測試
└── data/、models/    數位人素材、知識庫向量與模型權重（執行期產生，不進 git）
```

各子模組文件：[contracts](contracts/README.md) · [core](core/README.md) · [stt](services/stt/README.md) · [llm](services/llm/README.md) · [tts](services/tts/README.md) · [avatar](avatar/README.md) · [web](web/README.md) · [config](config/README.md) · [scripts](scripts/README.md) · [tests](tests/README.md)

### 核心引擎組合

| 層級 | 預設引擎 | 可選項目 | 備註 |
| --- | --- | --- | --- |
| 數位人渲染 | MuseTalk（支援選用 TensorRT） | — | 綠幕去背與背景合成在伺服器端完成 |
| 端點偵測（VAD） | Silero VAD（服務端串流） | — | 支援免按對話、按住說話與插話打斷 |
| 語音辨識（STT） | faster-whisper `small` | 其他 Whisper 大小 | 每輪在中文、英文與對話語系（可為日文、韓文）之間自動偵測 |
| 回答模型（LLM） | llama.cpp（`models/llm/` GGUF，預設 Gemma 4 E2B） | Ollama、Claude、OpenAI GPT、Gemini、NVIDIA NIM、自訂 OpenAI 相容端點 | 核心受控啟停 `Owned llama-server` |
| 知識庫檢索（RAG） | 內嵌 Haystack + Qdrant 本機磁碟儲存 | CPU `Owned llama-server --embedding`（預設 `bge-m3`） | 控制台內建工作台管理文件與模型權重 |
| 語音合成（TTS） | Edge TTS（**僅供開發**） | Google Cloud TTS（付費 API，需伺服器端憑證）、NVIDIA MagpieTTS（本機 GPU，需另外安裝） | 憑證設定與本機引擎安裝見 [services/tts/README.md](services/tts/README.md) |
| 網頁搜尋（選用） | 關閉 | Brave Search API / DDGS | DDGS 僅限研究與非商用 |

## 運作流程

### 1. 即時對話輪次

```text
訪客語音 / 文字
  └─▶ Silero VAD 切分 ──▶ faster-whisper 轉寫 ──▶ 語音品質閘門
        ├─▶（並行）角色路由判斷 ──▶ 需交接時播放交接說明、執行轉場並切換角色回答
        ├─▶（並行）Haystack + Qdrant 本機知識庫檢索（預算 300 ms，逾時自動降級）
        └─▶ 回答模型串流生成（口語 / 看板協定）
              └─▶ 語意片段切分 ──▶ TTS 合成 PCM ──▶ 數位人嘴型渲染（MuseTalk，音訊主時鐘）──▶ WebRTC 輸出
```

- **輪次隔離與已播提交**：取消或插話即丟棄未播放片段，僅將實際送出音訊的內容寫入角色對話記憶。
- **控制台與舞台獨立**：兩端各自持有角色、記憶、語系與附件，操作互不干擾；舞台閒置清畫面與完整重置後可依設定播放閒置招呼。

### 2. 本機知識庫與嵌入模型工作台

系統內嵌 **Haystack + Qdrant 本機儲存**（無需 Docker 或外部資料庫），所有操作於控制台左側 **「知識庫與檢索」** 工作台完成：

1. **知識庫與文件管理**：建立／改名／刪除知識庫；拖放上傳 `.txt`、`.md`、`.pdf`（文字層）、`.docx`（單檔上限 20 MB）；支援線上新增與編輯 `.txt`／`.md` 筆記、覆蓋上傳檔案、唯讀切分片段（Chunks）預覽與即時檢索相似度測試。文件依 Markdown 標題或 Word 標題樣式切成一節一段，每段開頭帶上標題；沒有標題的文件（包括 PDF）每段最多 500 字，因此建議一個主題一個標題。更新前上傳的文件沿用舊的切分，重建索引後才會改用新的切法。
2. **嵌入模型與權重管理**：核心以 `Owned llama-server --embedding`（CPU，綁定 `127.0.0.1:11437`）自動啟動與管理嵌入服務；可在工作台直接從官方 Hugging Face 精選目錄下載 GGUF 至 `models/knowledge/`（或掃描本機自訂 `.gguf`）、切換啟用模型並一鍵重建受影響知識庫索引。
3. **數位人知識範圍**：於「數位人設定檔 → 數位人知識範圍」為每位數位人獨立勾選知識庫（最多 8 個）與全部／指定文本範圍（最多 200 份）；檢索片段僅作為本輪參考注入，不接管模型回答。

### 3. 角色組合、對話附件與網頁搜尋

- **角色組合與交接**：由 1 位主數位人與最多 5 位專門數位人組成。每位角色可在設定檔選擇回答模型與聲音，包含語音合成引擎和中、英、日、韓聲線。所有組合成員都使用 MuseTalk 與綠幕素材。非綠幕素材可作為單一角色使用。交接說明由目前角色播放，目的角色以自己的模型和聲音繼續回答。支援任意角色直接交接、轉場特效／影片及中央氣象署（CWA）天氣工具。
- **對話附件**：支援 PDF、JPG、PNG、WebP 問答（本機 PDFium 擷取、Tesseract OCR 與相容 `mmproj` 視覺模型分析），附件僅屬於單場對話，不寫入永久知識庫。
- **網頁搜尋（選用）**：可按角色開啟並限制允許網域；填了「官方網站」時會先讀完整個網站供回答使用，不受搜尋引擎限流影響；商用請設定 Brave Search API 金鑰（`uv run python services/llm/scripts/configure-brave.py`）。

## 安裝

### 環境需求

| 項目 | 需求 |
| --- | --- |
| 作業系統與硬體 | Linux x86_64、NVIDIA GPU（顯存須同時容納 MuseTalk 與本機 LLM）、CUDA Toolkit 12.4（`nvcc`） |
| 系統工具 | Git、FFmpeg、OpenSSL、Node.js 22+、C++ 編譯工具（`build-essential`、`python3-dev`）、可選 `tesseract-ocr`（繁中／英文 OCR） |
| Python 環境 | 部署用 Python 3.10，CI 同時驗證 3.10、3.11。由 `uv` 自動管理（固定 `uv.lock`，PyTorch 2.5.0 / cu124），統一使用 `uv run` |
| LLM 執行檔 | 已編譯的 [llama.cpp](https://github.com/ggml-org/llama.cpp) `llama-server`（置於 `PATH`、`.local/llama.cpp/build/bin/` 或 `~/llama/llama.cpp/build/bin/`） |

Ubuntu 基礎系統套件：

```bash
sudo apt-get update
sudo apt-get install git ffmpeg openssl build-essential python3-dev \
  tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-tra
```

### 安裝步驟

```bash
git clone https://github.com/s0966066980/nova-avatar.git
cd nova-avatar

# 1. 安裝 Python、MuseTalk、VAD 與前端依賴
bash scripts/setup-env.sh musetalk

# 2. 下載並核對 MuseTalk 權重（固定版本與 SHA-256）
bash avatar/scripts/download_musetalk_weights.sh
bash avatar/scripts/download_musetalk_weights.sh --check
# 選用：製作動漫人物素材時使用的臉部偵測器
# bash avatar/scripts/download_musetalk_weights.sh --anime-face

# 3. 產生本機 HTTPS 憑證（已安裝 mkcert 時自動以本機 CA 簽發）
bash scripts/create_ssl_certs.sh
```

> 若找不到 CUDA Toolkit，請先設定 `export CUDA_HOME=/usr/local/cuda-12.4 && export PATH="$CUDA_HOME/bin:$PATH"` 再執行 `setup-env.sh`。

### 準備模型與數位人素材

1. **回答模型（`models/llm/`）**：將 GGUF 模型放進 `models/llm/`（預設使用 [Google Gemma 4 E2B](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf) 的 `gemma-4-E2B_q4_0-it.gguf` 與視覺投影 `gemma-4-E2B-it-mmproj.gguf`）；若改用 Ollama 或其他 OpenAI 相容端點，於 `config/config.yaml` 的 `llm.endpoints` 設定。
2. **嵌入模型（`models/knowledge/`，選用）**：可將 `bge-m3-f16.gguf` 放進 `models/knowledge/`，或啟動後直接於控制台「知識庫與檢索 → 嵌入模型與權重」一鍵下載。
3. **數位人素材（`data/avatars/`）**：可於控制台上傳正面閉嘴影片匯入，或以指令產生：

   ```bash
   uv run python avatar/nova_render/musetalk/genavatar_musetalk.py \
     --avatar_id musetalk_avatar1 --file /path/to/silent_video.mp4
   ```

   指令只建立新人物素材。若 ID 已存在，請改用其他 ID，以保留原有素材。

4. **TensorRT GPU 加速（選用）**：

   ```bash
   bash avatar/scripts/setup-tensorrt.sh
   uv run python avatar/scripts/verify-musetalk-tensorrt.py
   ```

## 首次設定

1. **從其他裝置管理（選用）**：預設只有主機本身能連線。將 `config/config.yaml` 的 `app.listenhost` 改為 `0.0.0.0` 後重新啟動，並用防火牆只允許管理者的 VPN 或區網來源連到 TCP `8010`。控制台沒有登入，連得到的人都能操作。
2. **區網 HTTPS 憑證信任（選用）**：使用 `mkcert` 簽發憑證時，於主機執行 `mkcert -install`，並將 `$(mkcert -CAROOT)/rootCA.pem` 匯入管理者裝置的受信任根憑證；若以主機名稱連入，請將名稱加入 `config/config.yaml` 的 `app.allowed_hosts`。
3. **天氣與網頁搜尋金鑰（選用）**：
   - 中央氣象署 CWA：`uv run python services/llm/scripts/configure-cwa.py`
   - Brave Search API：`uv run python services/llm/scripts/configure-brave.py`

## 既有部署升級

場域人物渲染統一使用 MuseTalk。若原本使用 FeatherTalk，請先依[舊素材升級步驟](avatar/README.md#從舊版升級至-musetalk)備妥 MuseTalk 素材並重新套用角色組合。升級後用 `bash scripts/start-all.sh` 重新建置前端並啟動後端。

## 啟動與使用

### 一鍵啟動

```bash
bash scripts/start-all.sh
```

此指令會在前端有變更時重新建置（`web/dist`）並啟動核心服務（預設埠 `8010`，日誌寫入 `logs/start-all-backend.log`，按 `Ctrl+C` 優雅停止）；若 `models/knowledge/` 已備妥嵌入權重，核心會自動以 `Owned llama-server` 拉起 `127.0.0.1:11437`。

### 控制台與舞台入口

以下位址適用於場域主機。從其他裝置連線時，先依[首次設定](#首次設定)開放連線，再把 `localhost` 換成憑證涵蓋的主機名稱或 IP。控制台對話和舞台對話各自保有記憶與收音狀態。

| 入口 | 預設位址 | 存取權限 |
| --- | --- | --- |
| 控制台 | `https://localhost:8010` | **無密碼**：連得到伺服器的人都能操作 |
| 數位人舞台 | `https://localhost:8010/stage.html` | **無密碼**：連得到伺服器的人都能開啟 |
| 健康檢查 | `https://localhost:8010/health` | 公開 |

先開啟健康檢查，確認 `ready` 和 `model_ready` 都是 `true`。再到控制台連線並送出文字，確認能聽見回覆及看見嘴型與字幕。最後開啟舞台，允許麥克風權限，測試語音對話。

管理者可在控制台清空目前對話紀錄，並在數位人設定檔調整聲線。對話語系（繁體中文、英文、日文、韓文）可於舞台切換。詳見[控制台與舞台操作](web/README.md#控制台與舞台操作)。

### 人物素材與 MuseTalk 權重

| 想調整的項目 | 在控制台的操作 | 生效範圍 |
| --- | --- | --- |
| [臉部偵測器](avatar/README.md#選擇臉部偵測器) | 匯入影片時選 S3FD 或已下載的動漫臉偵測器 | 只影響本次製作。更換偵測器需重新匯入原影片 |
| [MuseTalk 權重](avatar/README.md#切換-musetalk-權重) | 在主機放入 `unet.pth` 與 `musetalk.json`，再到「Avatar模型」選取並按「套用權重」 | 所有 MuseTalk 人物共用。控制台與舞台都斷線後才切換 |
| 嘴部銳化、貼回插值 | 在數位人設定檔調整推論畫質 | 依各角色設定套用 |

使用自訂權重時，UNet 改用 PyTorch 推論。要恢復原始 TensorRT UNet，請切回原始權重。

### 選用雲端回答模型

在控制台開啟「數位人設定檔 → AI 模型與規則」。選擇 Anthropic Claude、OpenAI GPT、Google Gemini 或 NVIDIA NIM。首次設定請貼上 API Key，按「查詢此金鑰的模型」，從「回答模型」下拉選單選擇，再按「測試並儲存金鑰」。測試以固定短文字驗證串流，可能計費。端點若無法列出模型，可切換「手動輸入模型 ID」。OpenAI GPT 使用 OpenAI API 專案金鑰，計費與 ChatGPT 訂閱各自管理。

選擇 llama.cpp 時，控制台列出伺服器模型資料夾的 GGUF；Ollama 則列出已安裝的模型。新增模型後可按「重新偵測模型」更新下拉清單。

「套用至目前控制台對話」只調整目前試用的角色，更換端點會開啟新對話。同一組合可使用一個由 Nova Avatar 管理的本機 llama.cpp GGUF，並混用 Ollama、雲端或伺服器登錄的外部端點。

要讓舞台採用，請先儲存每位角色的設定，再套用角色組合。若有啟用角色使用雲端回答模型，套用時會列出角色與端點供管理者確認。組合通過驗證後於下一場舞台對話生效；若任一啟用角色的設定無效，舞台繼續使用上次成功套用的版本，重啟也會載入該版本。舞台若仍使用某把金鑰，可測試並輪替。移除金鑰前，須先為仍使用該端點的角色更換模型並套用。

雲端端點會收到本輪文字、語音轉寫、相關對話歷史、角色 Prompt 與回覆規則。原始錄音、附件與附件萃取內容留在場域主機。若需要引用本機知識庫，管理者可針對端點允許送出相關摘錄。費用與額度由供應商帳戶管理。[端點及伺服器金鑰設定](services/llm/README.md#雲端與自訂端點)

### 場域全螢幕模式（Kiosk）與分開啟動

- **場域全螢幕舞台**：`bash scripts/start-kiosk.sh`（自動連線、斷線退避重連並限定麥克風權限）。
- **分開啟動**：
  - 建置前端：`bash scripts/start-frontend.sh config/config.yaml`
  - 啟動核心：`bash scripts/start-backend.sh config/config.yaml`
  - 前端開發伺服器：`bash scripts/start-frontend.sh --dev config/config.yaml`（僅綁 `127.0.0.1:3000`）

## 開發與檢查

更新依賴（使用 `--inexact` 保留 OpenMMLab 等環境套件）：

```bash
uv sync --inexact --group dev --extra vad --extra musetalk
npm --prefix web ci
```

以下指令都在專案根目錄執行。[GitHub Actions](.github/workflows/ci.yml) 使用 uv 0.11.21、CPU 版 PyTorch 與 Node.js 22，環境差異見[測試說明](tests/README.md)。

```bash
uv lock --check
uv run --no-sync ruff check .
uv run --no-sync pyright
uv run --no-sync lint-imports
uv run --no-sync python scripts/generate_openapi.py --check
uv run --no-sync python scripts/check-integration.py
uv run --no-sync pytest
npm --prefix web audit --omit=dev
npm --prefix web run lint
npm --prefix web test
npm --prefix web run build
```

實機驗證（需備妥設定檔指定的 LLM 與語音服務）：`uv run --no-sync python scripts/check-integration.py --smoke`。

## 授權與來源

Nova Avatar 自行撰寫的程式碼採 [Apache-2.0](LICENSE) 授權。MuseTalk 程式採 MIT 授權；第三方模型、權重、語音、套件（包含 Haystack、Qdrant、BGE-M3、faster-whisper 等）及外部服務均受各自條款約束，不繼承根目錄 Apache-2.0 授權。詳細軟體清單、商業審查邊界與來源歸屬稽核見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 與 [NOTICE](NOTICE)。
