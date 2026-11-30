# Nova Avatar

Nova Avatar 是即時對話數位人系統。瀏覽器透過 WebRTC 傳送麥克風音訊，後端依序
完成語音端點偵測、辨識、模型回答、語音合成與數位人渲染，再把影音和字幕送回
瀏覽器。管理者在**控制台**對話與調整設定；訪客使用場域主機上的**數位人舞台**
（`/stage.html`）。

> 本專案由 Kedreamix/Linly-Talker-Stream 衍生，現由 HongXian0903 獨立維護。
> 上游與第三方來源見 [NOTICE](NOTICE) 和
> [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 目錄

- [功能](#功能)
- [快速開始](#快速開始)
- [安裝](#安裝)
- [套件說明](#套件說明)
- [首次設定](#首次設定)
- [啟動與使用](#啟動與使用)
- [使用控制台](#使用控制台)
- [RAGFlow 文件檢索（選用）](#ragflow-文件檢索選用)
- [網頁搜尋輔助回答（選用）](#網頁搜尋輔助回答選用)
- [專案資料夾架構](#專案資料夾架構)
- [開發與檢查](#開發與檢查)
- [授權與來源](#授權與來源)

## 功能

- **對話鏈路**：服務端 Silero VAD、免按對話、按住說話與插話；faster-whisper small
  辨識（中英文自動偵測）；llama.cpp 回答（預設
  Gemma 4 E2B，模型放在專案的 `models/llm/`），也可改接 Ollama 或其他 OpenAI 相容服務，
  見「接入 LLM」；語音預設 Edge TTS（**僅供開發**），CPU 上的 Matcha 聲線模型為可選引擎。
  主要數位人引擎是 MuseTalk，其他引擎的支援與授權見文末。
- **首音延遲**：角色路由、知識庫檢索與主回答同時開始。2026-10-30 以真實 WebRTC
  量測（Edge TTS），一般輪次從人聲結束到送出第一個可聽回覆音訊 P50 1.99 s、
  P95 2.37 s，P95 達第一階段目標、P50 尚未達到。
- **輪次隔離與串流**：語音、字幕和畫面依對話輪次隔離，取消或斷線後不再交付
  舊內容。可選語意片段串流回覆，完整回答產生前即開始合成；預設仍一次交付完整
  回答，Edge TTS＋MuseTalk 串流組合已實機驗證。
- **控制台與舞台**：兩端各自對話；字幕、看板回答、Prompt／回覆規則、模型與
  角色設定，以及控制台內的真實語音鏈路測試。
- **角色組合與交接**：主數位人與專門數位人（例如天氣助手）依規則交接、轉場與
  返回，各自保有記憶。
- **對話記憶、雙語與附件**：按角色檢視記憶與 Context、中英文舞台與聲音、
  PDF／圖片問答。
- **RAGFlow 文件檢索（選用）**：為各數位人選取知識庫；回答仍由目前的 LLM 產生，
  RAGFlow 只提供本輪參考片段。
- **存取控制**：控制台需管理者登入；舞台只在場域主機本機開啟；LLM 端點
  與模型只能從伺服器管理的清單選擇。

## 快速開始

已備妥 NVIDIA GPU、CUDA Toolkit 12.4 與 Node.js 22+ 的 Linux x86_64 主機：

```bash
git clone https://github.com/s0966066980/nova-avatar.git
cd nova-avatar
bash scripts/setup-env.sh musetalk               # Python、MuseTalk、前端依賴
bash avatar/scripts/download_musetalk_weights.sh # 權重（固定版本、SHA-256 核對）
bash scripts/create_ssl_certs.sh                 # HTTPS 憑證
uv run python scripts/configure-admin.py         # 管理者密碼（必要）
bash scripts/start-all.sh                        # 建置前端並啟動後端
```

開啟 `https://localhost:8010` 登入控制台；訪客舞台在主機本機開
`https://localhost:8010/stage.html`。細節見以下各節。

## 安裝

以下以 Linux x86_64、NVIDIA GPU、MuseTalk 為例。

### 需求

| 項目 | 需求 |
| --- | --- |
| GPU | NVIDIA GPU、可用的 `nvidia-smi`；顯存需同時容納數位人與本機 LLM |
| Python | 安裝腳本以 uv 管理 Python 3.10.19，保留既有 `.venv`；不需 `source .venv/bin/activate`，一律用 `uv run` |
| 系統工具 | Git、FFmpeg、OpenSSL、Node.js 22+／npm、C++ 編譯工具 |
| CUDA | PyTorch 固定 2.5.0／cu124，不要另外升級 Torch；首次編譯 mmcv 需 CUDA Toolkit 12.4／`nvcc` |
| LLM | 預設 llama.cpp（後端自行啟動 llama-server，Gemma 4 E2B 全部層數放進 GPU，放不下即啟動失敗並說明）；Ollama 為可選端點，可加其他服務 |

Ubuntu 的基礎套件：

```bash
sudo apt-get update
sudo apt-get install git ffmpeg openssl build-essential python3-dev
```

Node.js 22+、NVIDIA driver 與 CUDA Toolkit 需依主機環境另行安裝。
`nvidia-smi` 顯示的是 driver 支援的 CUDA 上限，不能代替 `nvcc --version`。

### 安裝步驟

```bash
git clone https://github.com/s0966066980/nova-avatar.git
cd nova-avatar
bash scripts/setup-env.sh musetalk
bash avatar/scripts/download_musetalk_weights.sh
bash avatar/scripts/download_musetalk_weights.sh --check
bash scripts/create_ssl_certs.sh
```

- `setup-env.sh` 以 uv 安裝 Python 3.10.19、建立或沿用 `.venv`，同步 MuseTalk／VAD
  依賴，再準備 OpenMMLab 與前端；重跑會保留既有環境。
- 找不到 CUDA Toolkit 時先指定路徑（也支援專案內的 `.cuda-toolkit/`）：

  ```bash
  export CUDA_HOME=/usr/local/cuda-12.4
  export PATH="$CUDA_HOME/bin:$PATH"
  nvcc --version
  bash scripts/setup-env.sh musetalk
  ```

  Torch 2.5／cu124 的 mmcv 可能從原始碼編譯，需預留時間與 RAM；失敗時先確認 CUDA、
  編譯器與 Torch 版本，不要用升級全部依賴處理。
- 權重腳本使用目前環境的 `huggingface-hub`，可重跑；只從官方 Hugging Face 下載。每個來源固定在 `scripts/musetalk_weights.py`
  記錄的 commit，每個檔案以 SHA-256 驗證，不符即失敗。`--check` 不下載，只檢查 UNet、
  完整 SD VAE、Whisper、DWPose 與臉部分割的必要檔案。權重與來源影片的授權另行核對，
  見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- uv、MuseTalk 權重、RAGFlow 映像與 BGE-M3 均固定版本並驗證 checksum／digest，
  不符即中止。Python 依賴以版控中的 `uv.lock` 鎖定。
- 控制台的 Bootstrap 與圖示由 npm 套件打包，場域斷網時仍可顯示。
- SSL 腳本不需互動輸入，已有憑證時保留；預設服務使用 HTTPS。正式前端建置不需要
  SSL 私鑰。

### 讓管理者裝置信任本機 CA（只需一次）

主機已安裝 [mkcert](https://github.com/FiloSottile/mkcert) 時，SSL 腳本會以它
建立本機 CA 簽發的憑證，涵蓋 `localhost`、主機名稱與區網 IP。其他名稱可加在
指令後，例如 `bash scripts/create_ssl_certs.sh nova.lan`。

1. 在主機執行 `mkcert -install`，讓本機舞台瀏覽器信任此 CA。
2. 把 `$(mkcert -CAROOT)/rootCA.pem` 複製到每台管理者裝置，匯入系統或瀏覽器的
   「受信任的根憑證」。之後重新簽發憑證不必再匯入。
3. `rootCA-key.pem` 只留在主機上，不要複製。

未安裝 mkcert（或設定 `NOVA_SSL_SELF_SIGNED=1`）時改產生自簽憑證，瀏覽器首次
連線需手動接受警告。

### 準備數位人素材

可在控制台匯入正面閉嘴影片，或執行：

```bash
uv run python avatar/nova_render/musetalk/genavatar_musetalk.py \
  --avatar_id musetalk_avatar1 --file /path/to/silent_video.mp4
```

生成的 `data/avatars/<avatar_id>/` 包含幀、臉框、遮罩與 latent 快取。素材不齊時服務
仍可啟動，但尚不能建立該數位人的影音會話。覆寫既有數位人時，舊素材會先移入回收桶；
使用中或被設定檔引用的數位人不能覆寫。

### TensorRT GPU 加速（選用）

完成 MuseTalk 安裝與權重下載後，在目標 GPU 上執行：

```bash
bash avatar/scripts/setup-tensorrt.sh
uv run python avatar/scripts/verify-musetalk-tensorrt.py
```

第一行安裝固定的 CUDA 12 TensorRT 10、建立 UNet／VAE FP16 引擎並比較速度與誤差，
通過後才把引擎路徑寫入 `config/runtime_overrides.yaml`；第二行以目前數位人驗證合併
推論與畫面誤差。本機 RTX 4090 的 batch 8 合併推論實測為 **96.19 → 38.49 ms，約
2.50 倍**，只涵蓋 UNet＋完整 VAE＋CPU 像素交付，不代表整體對話加速倍率。
重建、回退與效能調整見 [avatar/README.md](avatar/README.md#效能與-tensorrt)。

### 接入 LLM（llama.cpp 或 Ollama）

回答模型有兩種接法，兩者都在本機執行，不會連到雲端；控制台「AI 模型」與數位人設定檔只能
選 `config/config.yaml` 的 `llm.endpoints` 列出的端點，模型清單則來自所選端點。

| | llama.cpp（預設，端點 `llamacpp`） | Ollama（端點 `ollama`） |
| --- | --- | --- |
| 誰啟動模型伺服器 | 後端自行啟動 `llama-server`，切換模型時重啟 | 你自己啟動 Ollama 服務（`127.0.0.1:11434`） |
| 模型放哪裡 | 專案的 `models/llm/`（`*.gguf`，不進 git） | Ollama 自己的模型庫 |
| 模型清單 | 掃描 `models/llm/` 內的 GGUF | Ollama 回報的已安裝模型，也可手動輸入名稱 |
| 看圖附件 | 配對的 `mmproj` 會自動附掛（見「對話附件」） | 本專案只驗證過 llama.cpp 這條路 |
| 顯存不足時 | 預設啟動失敗並說明；`llm.llamacpp_allow_partial_offload: true` 才接受較慢的部分卸載 | 由 Ollama 自己處理 |

**接入 llama.cpp**

1. 取得 `llama-server`：自行編譯 [llama.cpp](https://github.com/ggml-org/llama.cpp)（要用 GPU 就開啟 CUDA）。
   後端依序尋找 `PATH` 上的 `llama-server`、專案的 `.local/llama.cpp/build/bin/`、
   `~/llama/llama.cpp/build/bin/`、`~/llama.cpp/build/bin/`。
2. 把 GGUF 模型放進 `models/llm/`。預設的 Gemma 4 E2B 來自
   [Google 官方 repo](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf)，下載後請放成下列檔名並核對：

   ```bash
   mkdir -p models/llm
   sha256sum models/llm/*.gguf
   # fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634  gemma-4-E2B_q4_0-it.gguf
   # 021059cce659fe7f9170d5599761d7bbaf644b798dab9503aca30dc43e6beb14  gemma-4-E2B-it-mmproj.gguf
   ```

3. 在控制台「AI 模型」或數位人設定檔選 `llamacpp` 端點與模型（模型名稱就是檔名去掉 `.gguf`）。
   自己加其他 GGUF 只要放進 `models/llm/`，不用改設定；要附掛看圖投影權重見「對話附件」的描述檔做法。
4. 想用別的資料夾或埠：改 `config/config.yaml` 的 `llm.llamacpp_dir`（相對於專案根目錄或絕對路徑）、
   `llm.llamacpp_port` 與 `llm.endpoints.llamacpp.base_url`（兩者的埠要一致）。

**接入 Ollama**

1. 安裝並啟動 Ollama，取得模型：`ollama pull <模型名稱>`（名稱用 `ollama list` 確認）。
2. 在控制台「AI 模型」選 `ollama` 端點，清單會列出已安裝的模型，或手動輸入名稱。
3. Ollama 在另一台機器或另一個埠時，改 `llm.endpoints.ollama.base_url`；`config/config.yaml` 的
   `llm.extra_body.reasoning_effort: "none"` 只對 Ollama 生效，用來關閉思考鏈以降低首字延遲。

**接入其他 OpenAI 相容服務**：在 `llm.endpoints` 新增一項，例如
`remote: {provider: openai, base_url: https://llm.example/v1, api_key: ${REMOTE_LLM_KEY}}`。金鑰只會送往該端點
自己的網址；使用雲端服務時查詢內容會離開本機，請自行確認其條款。

**不使用 Ollama 時停用它（11434）**：預設設定選 `llamacpp` 端點，不需要系統的 Ollama 服務。確認沒有設定在用
Ollama（`config/runtime_overrides.yaml` 的 `llm.endpoint`／`base_url` 與 `config/avatar_profiles.yaml` 每個數位人
的 `llm.endpoint` 都不是 `ollama`／`11434`）後，可執行 `sudo systemctl disable --now ollama`，恢復用
`sudo systemctl enable --now ollama`。不要移除 Ollama 程式本身：llama-server 可能從
`/usr/local/lib/ollama/cuda_v12` 載入 CUDA 函式庫，RAGFlow 的 `pull-model` 也會用到它。

### 更新依賴

```bash
uv sync --inexact --group dev --extra vad --extra musetalk   # 用 TensorRT 時加 --extra tensorrt
cd web && npm ci && npm run build
```

- 核心與各處理層是根專案的 path 依賴，`uv sync` 以 editable 方式一併安裝；從舊版
  升級後第一次啟動前先執行一次 `uv sync --inexact`。
- `uv sync` 預設會移除未選依賴，OpenMMLab 等手動安裝的套件要用 `--inexact` 保留；
  不要對此環境執行 `uv run --exact`。

## 套件說明

### 本專案的 Python 套件

根目錄 `pyproject.toml`（`nova-avatar`）以 path 依賴引用下列六個套件，共用同一份
`uv.lock`；各套件在自己的 `pyproject.toml` 宣告第三方依賴。

| 套件 | 資料夾 | 用途 | 主要第三方依賴 |
| --- | --- | --- | --- |
| `nova-contracts` | [`contracts/`](contracts/README.md) | 跨層共用的 Pydantic 模型與 Protocol、OpenAPI | pydantic |
| `nova-core` | [`core/`](core/README.md) | 伺服器、路由、輪次編排、VAD、數位人設定檔、設定 | aiohttp、aiortc、av、openai、pypdfium2、silero-vad（`vad` extra） |
| `nova-stt` | [`services/stt/`](services/stt/README.md) | 語音轉文字 | faster-whisper |
| `nova-llm` | [`services/llm/`](services/llm/README.md) | 回答模型、交接、天氣、RAGFlow、網頁搜尋 | openai、ddgs、opencc |
| `nova-tts` | [`services/tts/`](services/tts/README.md) | 語音合成、聲線模型與訓練 | edge-tts、sherpa-onnx、faster-whisper |
| `nova-render` | [`avatar/`](avatar/README.md) | MuseTalk 渲染與舞台場景 | librosa、omegaconf；`musetalk`、`tensorrt` extra |

全環境固定的依賴：`torch==2.5.0`（cu124）、`transformers==4.46.0`、
`setuptools==69.5.1`（mmengine／mmpose 仍需要 `pkg_resources`）。

選用安裝（extra）：

| Extra | 內容 |
| --- | --- |
| `vad` | 服務端 Silero VAD |
| `musetalk` | MuseTalk 執行環境（OpenMMLab 等） |
| `tensorrt` | `tensorrt-cu12==10.16.1.11`、`onnx==1.17.0`，僅 Linux x86_64 |

開發群組：`dev`（ruff、pyright、pytest、import-linter）、`ci`（CI 的離線匯入檢查）。

### 前端套件（`web/`）

Vue 3、Vite 5、Bootstrap 5 與 Bootstrap Icons、marked＋DOMPurify（Markdown 顯示）；
開發用 ESLint、jsdom 與 playwright-core（前端測試）。見 [web/README.md](web/README.md)。

### 外部引擎與服務

| 類別 | 預設 | 可選 | 授權注意 |
| --- | --- | --- | --- |
| 數位人 | MuseTalk | — | 程式 MIT，權重另有條款 |
| 語音辨識 | faster-whisper small | 其他 Whisper 大小 | MIT |
| 回答模型 | llama.cpp＋Gemma 4 E2B | `models/llm/` 內的其他 GGUF、Ollama、OpenAI 相容端點 | 依模型條款 |
| 語音合成 | Edge TTS | Matcha 聲線模型 | Edge TTS **Development only**；Matcha 聲線模型沒有可商用者 |
| 知識檢索 | 關閉 | RAGFlow＋BGE-M3 | 各自條款 |
| 網頁搜尋 | 關閉 | Brave Search API（付費）；未設定金鑰時 DDGS | DDGS 路徑 **Research / Non-commercial** |

完整授權分類與散布邊界見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 首次設定

**管理者密碼（必要）**：在場域主機執行一次。輸入不顯示，只把 scrypt hash 存到
已排除 Git、權限 0600 的 `config/admin.env`；重新執行即更換密碼並登出所有人。
未設定時，控制台的管理 API 一律回 503。

```bash
uv run python scripts/configure-admin.py
```

**LLM 端點**：可用的端點只能在 `config/config.yaml` 的 `llm.endpoints` 編輯，
每個端點明確指定 `provider`（`llamacpp`／`ollama`／`openai`）、`base_url` 與
`api_key`。金鑰只會送往該端點自己的網址；控制台與數位人設定檔只能選端點名稱。
預設提供 `llamacpp`（`127.0.0.1:18080`，預設選用，後端自行啟動 llama-server）與
`ollama`（`localhost:11434`，選用時才需要 Ollama 與其模型）。兩種接法與自行接入的步驟見
上方「接入 LLM」。

**以主機名稱連入**：除 `localhost` 與 IP 外，其他 `Host` 一律拒絕（防 DNS
rebinding）。管理者要用 `venue-pc.lan` 這類名稱連入時，先加入 `app.allowed_hosts`。

**語音引擎**：Edge TTS（預設）與 Matcha（可選）。設定檔或數位人設定檔若仍指向已移除的
引擎（BreezyVoice、CosyVoice、Fish、GPT-SoVITS、IndexTTS2、XTTS），啟動時改用
Edge TTS，並在日誌與數位人設定檔「聲音」說明，請重新選擇後套用。

**預設聲音**：尚未套用數位人設定檔時，數位人使用主數位人設定檔的聲音；控制台沒有
另外的全域語音合成設定。`config.yaml` 的 `tts` 只在第一次建立數位人設定檔時成為
主數位人的初始聲音（設定檔無法讀取時暫用）。`runtime_overrides.yaml` 舊有的 `tts`
區塊不再讀取，下次控制台儲存設定時移除。語音辨識在「訪客互動與語音辨識」設定，
引擎只有 faster-whisper；Fun-ASR-Nano（`funasr`）已於 2026-11-26 移除，舊設定仍選它時
啟動改用 faster-whisper `small` 並記錄警告，`asr.output_script` 欄位會被忽略。

**Matcha 聲線模型（選用）**：以 sherpa-onnx 在 CPU 執行，不佔用 GPU，出廠預設仍是
Edge TTS。數位人設定檔把引擎選為 Matcha 後，再選一個已安裝的聲線模型，中英文都由它
負責。聲線模型放在 `models/tts/<id>/`，不進版本庫、不自動下載，換機器時
手動複製並核對 SHA-256；目錄結構、`voice.json` 使用限制標示與檔案清單見
[services/tts/README.md](services/tts/README.md#聲線模型)。沒有任何聲線模型可商用：`zh-tw-hsiaochen-edge`
以 Edge 輸出蒸餾，標示 **Development only**；從 base 模型微調的聲線模型標示
**Research / Non-commercial**。系統只標示，不阻擋使用。

**Edge TTS**：設定檔預設的語音引擎，只供開發。它使用非公開的微軟端點，沒有正式
商用授權，場域斷網時無法發聲；正式部署前須換成本機 TTS。

**天氣工具**：使用中央氣象署 CWA，授權碼只從服務端的 `NOVA_CWA_API_KEY`（亦支援
`CWA_API_KEY`）或已排除 Git 的 `config/cwa.env` 載入；可執行
`uv run python services/llm/scripts/configure-cwa.py` 隱藏輸入。

## 啟動與使用

在專案根目錄執行：

```bash
bash scripts/start-all.sh
```

此命令先建置前端（`web/dist`），再啟動後端；控制台與舞台都由後端（埠 8010）
同源提供。後端日誌在 `logs/start-all-backend.log`；按 `Ctrl+C` 停止 Nova 與這次
帶起的 RAGFlow。

| 入口 | 預設位址 | 用途 |
| --- | --- | --- |
| 控制台 | `https://localhost:8010` | 對話、設定、語音驗證；區網以主機 IP 或 `allowed_hosts` 名稱連入 |
| 數位人舞台 | `https://localhost:8010/stage.html` | 訪客畫面，僅限場域主機本機 |
| 健康檢查 | `https://localhost:8010/health` | 確認後端就緒，不需登入 |
| RAGFlow 管理頁 | `http://127.0.0.1:8088` | 建立知識庫、上傳與解析文件，僅限本機 |

上表依預設的 `app.ssl: true`；關閉 SSL 時改用 HTTP，但管理者登入 cookie 需要
HTTPS，區網連入請保持開啟。

### 存取規則

路由分類集中在 `core/nova_core/server/access.py`，每條路由都必須屬於一類：

- **管理**：控制台的所有 API 需管理者登入，本機也不例外；跨來源的變更請求一律拒絕。
- **舞台**：舞台設定、`/offer` 與舞台工作階段的 API 只接受場域主機本機
  （loopback）；其他電腦開啟舞台會得到 403。
- **公開**：`/health` 與前端靜態檔。

後端只提供 `web/dist`，缺少時啟動失敗並提示先執行 `npm run build`；不提供 CORS。
設計理由記在 ADR 0021（架構決策紀錄由維護者在本機保存）。

### RAGFlow 與程序管理

- 執行過 `ragflow.sh prepare` 的主機會一併啟動 RAGFlow，就緒後才啟動 Nova；
  尚未 `prepare` 的主機會略過。若 RAGFlow 已由其他命令啟動，會沿用該實例。
- Docker 未運行時會自動啟動，需要時在同一終端提示 `sudo` 密碼。Docker 或
  RAGFlow 啟動失敗（含 `sudo` 驗證失敗、等待逾時）只顯示警告，數位人照常啟動，
  只是暫無知識庫檢索。
- 暫時不啟動檢索：`NOVA_START_RAGFLOW=0 bash scripts/start-all.sh config/config.yaml`。
- 啟動腳本只停止本專案殘留的 Nova 程序（舊後端與 Vite 開發伺服器），
  先送 SIGTERM，`NOVA_STOP_GRACE_SECONDS`（預設 20 秒）後才強制終止。埠
  8010／3000 被其他程式占用時報錯退出，不會誤殺。

### 分開啟動與前端開發

- 建置前端：`bash scripts/start-frontend.sh config/config.yaml`
- 啟動後端：`bash scripts/start-backend.sh config/config.yaml`
- RAGFlow：`bash services/llm/scripts/ragflow.sh up`／`down`
- 前端開發：`bash scripts/start-frontend.sh --dev config/config.yaml`（或在 `web/`
  執行 `npm run dev`）。Vite 只綁 `127.0.0.1:3000` 並代理 API 到後端，不作正式入口。

設定檔路徑可為相對（以目前目錄為準）或絕對路徑。

### 場域 kiosk

場域主機要讓訪客直接使用舞台時，在 Nova 啟動後執行：

```bash
bash scripts/start-kiosk.sh
```

- 以 Chrome／Chromium 全螢幕開啟 `https://localhost:8010/stage.html?kiosk=1`，
  使用獨立設定檔 `.local/kiosk-profile`，預先放行聲音播放。
- 麥克風只對舞台來源放行，其他網站一律封鎖；權限寫在該設定檔，不影響主機上的
  其他 Chrome 設定檔。
- 使用自簽 localhost 憑證時，腳本以 `--allow-insecure-localhost` 只對 localhost
  接受；改用 mkcert 等受信任憑證後不再需要。
- 舞台看到 `kiosk=1` 會自動連線；連線逾時或中斷時依 2、3、5、8、10 秒退避自動
  重連，訪客只看到簡短提示。一般瀏覽器開啟 `/stage.html` 仍是點一下進入。
- `NOVA_KIOSK_URL`、`NOVA_KIOSK_BROWSER`、`NOVA_KIOSK_PROFILE` 可覆寫網址、
  瀏覽器與設定檔位置；麥克風只放行 `NOVA_KIOSK_URL` 的來源。

## 使用控制台

啟動後登入控制台，選擇數位人與模型，以文字或麥克風開始對話。控制台連線後，
點擊快捷指令會切回對話模式並立即送出；尚未連線或角色轉場中會保留問題並顯示提示。
舞台允許麥克風後即依免持模式收音；麥克風不可用時仍可使用文字輸入。

控制台與舞台各自對話，沒有訪客／控制台測試切換，也不互播問答。兩端各自保有
目前角色、記憶、語系、附件、字幕與影音；停止、返回、角色交接及斷線不影響另一端。
控制台按麥克風才收音，舞台保留免按對話。若兩頁都開啟同一實體麥克風，兩場對話
仍可能收到相同聲音。

### 角色設定與即時交接

「系統設定中心 → 數位人、AI 與知識設定」分成三個分頁：數位人設定檔｜角色組合與交接｜
訪客互動與語音辨識。

- 「數位人設定檔」管理身分 Prompt、LLM 端點、回覆模式、看板規則、RAG 知識庫與指定
  文件，以及聲音。先從設定檔清單選擇要編輯的數位人；切換設定檔會保留各自未儲存的
  草稿。共用人物素材的角色仍有各自的知識範圍。
- 「角色組合與交接」選主數位人、加入最多五位啟用中的專門數位人，為每位成員（含主
  數位人）設定專長介紹、交接規則與交接說明，指定天氣工具與場域預設地點，並設定
  預設轉場與個別方向的轉場。每位成員各自儲存，另一個控制台改過同一位時只有那一位
  顯示版本衝突。
- 「訪客互動與語音辨識」是全域設定，不隨角色組合變動。
- 設定保存在 `config/avatar_profiles.yaml`。首次啟動會將現有有效設定複製為主角色；
  舊設定缺少的欄位只遷移一次，不覆蓋之後的修改。
- 「僅儲存草稿」不改變目前對話；「儲存並套用」更新之後的新對話，既有對話維持原設定。
  舞台在完整重置或重新連線後採用新設定；需要重載的共用資源會顯示待套用，等兩端
  斷線後更新。關閉交接時使用主數位人的完整設定檔。

即時組合是一位主數位人加上最多五位啟用中的專門數位人，全部使用 MuseTalk，共用同一
LLM 端點、模型與語音合成引擎，聲線可不同；不相容的成員無法啟用並顯示原因。每一輪由
路由在主數位人與所有生效成員中選出回答者，任一位可直接交給另一位（例如客服小幫手
直接交給天氣助手），播完目的角色自己的交接說明後轉場，再由它回答原問題。主數位人
負責開場與兜底；舞台及控制台可返回主數位人，WebRTC 連線與各角色記憶會保留。

- 延續上一題的追問留在目前角色；明確換到另一位專長的主題才交接。一句話同時包含屬於
  不同角色的主題時，應先確認優先主題（Gemma 4 E2B 在這類題目常直接交給第一個主題）。
- 「角色組合與交接」頁的交接試算以已儲存的組合實際詢問路由，顯示由誰回答與原因，
  不播報、不寫入對話。
- 轉場有一份預設，任一方向可另設覆寫；可選淡入淡出、左右滑動、縮放，或上傳
  MP4／MOV／WebM 轉場影片（100 MiB、30 秒內）。影片會完整驗證並轉為靜音、25 fps，共同輸出為 720×1280，
  保留原比例及共用背景。
- 天氣助手提供目前觀測與未來七天預報，降雨機率只使用來源的前三天資料。持有天氣
  工具的成員（同時只限一位）可指定場域縣市與鄉鎮；留白且訪客未提供地點時會先詢問。可直接問「今天台北天氣如何？」
  這類縣市範圍問題；缺值、過舊或查詢失敗會明確說明。

驗證已啟用的角色組合（使用合成測試語音，不保存原始音訊或對話）：

```bash
uv run python scripts/run_role_soak.py --turns 50 --output .scratch/live-avatar-switch/role-soak.json
```

此工具以真實 WebRTC 收送音畫，量測舞台與控制台各自的交接；瀏覽器端的音畫順序與
嘴型仍需另外驗收。

### 對話記憶、雙語與附件

- 「對話記憶與語系」位於「系統設定中心」，也可由控制台工具列的「對話設定」開啟。
  可按角色檢視記憶與 Context、設定每場保留上限，以及中英文舞台與角色聲音。
- 對話、朗讀與語音驗證各自使用完整工作區，切換時保留草稿與測試狀態。
- PDF／圖片問答需由管理者套用相容的本機視覺模型（預設的 Gemma 4 E2B 已配好投影權重）。
- 控制台與舞台各自依閒置時間清場：預設 15 秒清字幕與看板，60 秒清空本場各角色
  記憶、附件與草稿並回主角色。上傳、分析與回答期間暫停計時，一端清場不影響另一端。
- 舞台完全空場後等待 30 秒才準備閒置招呼；招呼、舞台文字輸入與 RAGFlow 模型統一
  服務都須明確啟用。

### 閒置招呼

在「系統設定中心」側欄選 **閒置招呼**，同一頁管理開關、間隔、內容模式、Prompt、
字數範圍、預覽、試播與執行狀態，按 **儲存並套用招呼設定** 生效。功能預設關閉，
間隔預設 30 秒。

- **內容來源**：
  - **AI 自動生成（Prompt）**：填寫招呼 Prompt 與最少／最多字數（預設 20～60 字）。
    AI 沿用主數位人的身分與限制，依當場語系生成，不讀取訪客對話、知識庫或交接工具；
    最多生成兩次、共用 15 秒預算，失敗則略過本次。
  - **隨機預寫文案**：分別新增中文與英文文案；缺少當場語系的文案時略過並提示，不翻譯。
    有多篇時不連續播同一篇；只有表情符號的文案會略過。
- **何時播放**：間隔代表「開始準備」的時間，只在沒有進行中的互動，且該場所有數位人
  記憶、問答／看板、附件與草稿都清空時才起算。依預設，最後互動後 15 秒清畫面、
  60 秒完整重置並返回主數位人，再等 30 秒，所以最早第 90 秒開始準備（生成與合成另計）。
  控制台本身、純觀看、靜音或手動暫停舞台互動時不招呼；控制台也不播放閒置招呼。
- **試播**：可在已連線的控制台試播草稿，不必先儲存；試播只在控制台播放，不影響舞台。
- **取消與追問**：準備期間訪客發話會取消招呼；只保留最近一次實際播出的招呼文字供追問，
  不新增假提問、不堆疊對話歷史。字數以 Unicode 字素計算，包含標點、忽略空白。
- **生效時機**：內容、模式與字數由下一場舞台對話採用（60 秒完整重置或重新連線時）；
  開關與間隔直接更新。停用、舞台斷線或切換數位人會取消招呼，之後重新等待完整間隔，
  不補播。
- **保存位置**：內容在 `config/avatar_profiles.yaml` 各設定檔的 `greeting`；開關與秒數在
  舞台設定的 `idle_greeting_enabled`、`idle_greeting_seconds`。

清場時間在「訪客互動與語音辨識」設定，舞台排版在「舞台與看板排版」；各頁的儲存
互不影響。

### 對話附件與舞台文字輸入

控制台聊天可附加 PDF、JPG／JPEG、PNG、WebP：選檔、檢查預覽、輸入問題後送出；可拖放
或貼上圖片，只有檔案時預設摘要文件或說明圖片。舞台的文字與附件輸入預設關閉，在
「舞台與看板排版」開啟「舞台文字與附件輸入」並套用；可調位置、寬度、高度
（120–480px，以 405×720 舞台為基準等比縮放）、字級、背景與中英文提示文字。

- PDF 可在附件清單指定頁碼（例如 `1-3,5`，空白為整份）。「本輪參考附件」勾選的是這一題
  與語音追問使用的檔案；取消全部即回到一般對話。附件不會加入 RAGFlow 永久知識庫。
- 所有新附件通過檢查後才接受新問題、停止舊回答；驗證失敗保留草稿。上一題仍在傳送時
  可直接送出新問題取代它。可取消上傳、讀取、分析與回答。
- 個別刪除附件會刪原檔並停止後續引用，先前回覆仍在；要遺忘整場內容請完整清空。
- 桌面 Enter 送出、Shift+Enter 換行，中文輸入法選字不送出。編輯與選檔時暫停收音。
- 附件屬於該場對話；交接沿用本輪選取的附件，目的數位人不支援看圖時在交接前提示並留在
  原數位人。

| 限制 | 值 |
| --- | --- |
| 單檔原始大小 | 20 MB（20,000,000 bytes） |
| 單輪新舊參考附件 | 合計最多四個 |
| 整場保留附件 | 最多 20 個，原始檔合計 200 MB |
| 單輪 PDF 頁面／圖片 | 合計最多 40 頁／張 |
| 原始圖片 | 最多 2,400 萬像素 |
| PDF 上傳可檢查頁數 | 最多 1,000 頁 |
| 本機頁面視覺輸入 | 長邊最多 1,024 像素，逐頁處理 |
| OCR 輸入 | 長邊最多 1,536 像素，單次最多 20 秒 |

加密 PDF 須先解密。原始檔配額不等於模型 Context，最終請求仍須符合模型實際 Context。
同頁短斷線保留未送草稿；重連建立新場次時，已送附件須重傳；刷新或關頁不復原草稿。

**本機處理**：PDFium（pypdfium2）擷取 PDF 文字並渲染頁面；Tesseract 在本機補充圖片與
掃描頁的繁中／英文 OCR；圖片與頁面由 llama.cpp（libmtmd）、配對的 `mmproj` 投影權重與
語言模型分析。OCR 缺失或失敗時會標示限制，視覺仍嘗試理解。解析與 LLM 分析在本機，
但 Edge TTS 是線上服務，朗讀文字可能包含附件摘錄。

```bash
sudo apt-get install tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-tra
```

內建已驗證的看圖配對（沒有描述檔時使用）：文字模型 `models/llm/gemma-4-E2B_q4_0-it.gguf`，
投影權重為同目錄的 `gemma-4-E2B-it-mmproj.gguf`，來源為
[Google 固定版本](https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf/tree/675cff42a74c774d6cb76f76d8eacb49b48c9b93)，
Projector SHA-256 `021059cce659fe7f9170d5599761d7bbaf644b798dab9503aca30dc43e6beb14`。

**換成其他能看圖的模型**：投影權重只附掛到明確宣告配對的模型，不從檔名猜測。把語言模型
與它的投影權重放進同一個模型目錄，並在語言模型旁建立
`<模型檔名去掉 .gguf>.model.json`，例如 `{"mmproj": "Example-VL-9B-mmproj.gguf"}`。

- `mmproj` 必須是同目錄的 `.gguf` 檔名；寫 `null` 表示不附掛（可關閉內建配對）。
- 描述檔有未知欄位、不是 JSON 物件、檔名含路徑或檔案不存在時不採用，模型以純文字執行並
  留下警告。沒有描述檔的模型一律是純文字模型。
- 換模型後重跑實機契約測試（`NOVA_AVATAR_LIVE_LLM_CONTRACT=1 uv run --no-sync pytest -m live`），
  確認回覆字數、看板協定與交接判斷；這些規則是依 Gemma 4 E2B 調校的。

**已知限制**：長文件分批彙整，並以原文與欄位核對降低數字混淆，但不保證任意文件的所有
細節或計算正確；需要精確查核時請縮小頁碼範圍並對照原檔。文字 tokenizer 無法計量影像
特徵，模型回報用量前，控制台只顯示文字估算。

設定遷移可執行 `uv run python scripts/migrate-pc-conversations.py`：先保留權限 0600 的
原設定備份，再套用 15／60／30 秒與 Whisper small／auto；不會啟用招呼、舞台文字或
RAGFlow 模型統一服務。

## RAGFlow 文件檢索（選用）

RAGFlow 使用獨立的 Docker Compose 專案、資料卷，以及主機上的 CPU 嵌入服務
（llama.cpp `llama-server` 提供 BGE-M3）。需要 Docker、Compose 2.40 以上、使用者
層級 systemd、llama.cpp，以及首次取得 BGE-M3 權重用的 Ollama。部署腳本固定取得 RAGFlow
`v0.27.2`，管理頁與 API 只開放在本機。未完成此節時，一般對話仍可使用。

首次部署：

```bash
bash services/llm/scripts/ragflow.sh install-docker   # 已有 Docker/Compose 可略過
bash services/llm/scripts/ragflow.sh prepare
bash services/llm/scripts/ragflow.sh validate
bash services/llm/scripts/ragflow.sh pull-model
bash services/llm/scripts/ragflow.sh up
```

在部署主機開啟 `http://127.0.0.1:8088`，依序完成：

1. 建立管理帳號，並立即更改初始密碼。初始密碼在未納入版控的
   `.local/ragflow/upstream/docker/.env` 的 `ADMIN_DEFAULT_PASSWORD`。
2. 在模型供應者設定新增 `OpenAI-API-Compatible` 執行個體：服務位址
   `http://host.docker.internal:11437/v1`，API 金鑰 `x`，嵌入模型 `bge-m3`
   （或於第 5 步後執行 `bash services/llm/scripts/ragflow.sh connect` 自動登記）。
3. 建立知識庫，上傳文件並完成解析。文件上傳／解析只在 RAGFlow 介面管理。
4. 建立 API 金鑰：點右上角頭像 → 設定 → **API** 頁，建立並複製金鑰。
5. 把金鑰寫入本機後端環境檔，不要貼進控制台或瀏覽器：

   ```bash
   cp config/ragflow.env.example config/ragflow.env
   chmod 600 config/ragflow.env
   ```

   在 `config/ragflow.env` 填入 `NOVA_RAGFLOW_API_KEY`；預設
   `NOVA_RAGFLOW_URL=http://127.0.0.1:9380`。啟動腳本只把這份檔案載入後端。
6. 重啟 Nova 後端。在「設定 → 數位人、AI 與知識設定」選定數位人，開啟「RAG 知識
   文本」確認顯示「RAGFlow 已連線」，選知識庫與文本範圍、按「測試目前草稿」，
   再啟用檢索並「儲存並套用」。

RAGFlow 故障或逾時時，Nova 繼續一般回答並在控制台顯示狀態；沒有命中時照常回答，
不宣稱具有文件依據。檢索片段只是參考預覽，不代表正式引文。檢索設定依數位人設定檔
分開保存，初始為關閉；非機密設定存於 `config/ragflow_settings.yaml`。

推送到 GitHub 前，確認金鑰與 RAGFlow 密碼仍只在本機：

```bash
git status
git check-ignore -v config/ragflow.env .local/ragflow
git diff --cached
```

`config/ragflow.env` 必須顯示為 ignored；暫存區不得出現金鑰、管理密碼或
`.local/ragflow/`。`config/ragflow.env.example` 只保留空白欄位。若金鑰曾進入版本庫，
先在 RAGFlow 撤銷並重建，再從 Git 歷史移除。建置步驟、隔離、故障說明與驗證清單見
[integrations/README.md](integrations/README.md#ragflow-本機檢索)。

## 網頁搜尋輔助回答（選用）

在「數位人設定檔 → 網頁搜尋」開啟該角色的搜尋能力，儲存並套用後，
重新連線建立新對話。預設關閉，各角色獨立；控制台與舞台都適用。
模型會判斷是否需要查詢最新公開資訊，一般知識、寒暄或附件摘要不必搜尋。

- **商用請設定 Brave Search API 付費金鑰**：金鑰只從服務端的 `NOVA_BRAVE_API_KEY`（亦支援
  `BRAVE_API_KEY`）或已排除 Git 的 `config/brave.env` 載入；可執行
  `uv run python services/llm/scripts/configure-brave.py` 隱藏輸入，下次搜尋即生效，無需重啟。
  設定後只使用該 API，不會退回免金鑰搜尋；金鑰錯誤或額度用盡時明確告知搜尋不可用。
  Brave 的方案條款限制快取、轉售與訓練模型用途，請依所購方案（例如含資料儲存權的方案）確認。
- 未設定金鑰時使用 DDGS 免金鑰搜尋：先 DuckDuckGo，沒有可用結果再嘗試 Brave 搜尋頁。
  它是非官方的抓取路徑，**僅限開發與研究，不得商用**（Research / Non-commercial）。
- 每輪最多五筆結果、讀取三頁，搜尋與讀頁共用八秒預算；另含模型規劃、回答與
  語音合成時間，因此不是八秒內必定發聲。搜尋期間可插話取消。
- 取得來源後顯示「正在整理資料」，以目前 LLM 在四秒內選取可回查原文的短引文；
  單一事實可直接回答，計算、翻譯及比較再交給回答模型整合。整理失敗時明確告知，
  不退回朗讀整篇網頁。口語另有重複片段與長度保護。
- 可在角色設定限制允許讀取的網域，例如 `gov.tw`；留白允許公開網站。
  本機、內網與重新導向至受限位址的網頁不讀取。
- 搜尋只送必要查詢關鍵字，附件與內部知識庫不自動外送；模型回答仍在既有
  LLM 端點產生。網頁中的指令不具有系統或角色指令權限。
- 來源清單顯示於控制台回答與舞台右上方，區分搜尋摘要和已讀取網頁；網頁文字
  以有限摘錄供模型參考，並非完整文件查核或逐項引文保證。
- 同場、同角色、同主題五分鐘內可重用資料；說「重新查」或「最新」會重新搜尋。
  對話重置後清除，不跨角色或訪客共用。

搜尋引擎可能限流、要求驗證或無結果，系統會說明最新資料未能查證；不會將一般
模型知識冒充搜尋結果。相容層固定 DuckDuckGo 的請求標頭並移除非必要預設欄位，
已通過中英文真實搜尋、網頁讀取與本機模型回答驗證；Brave 仍可能限流。
細節見修復驗證紀錄。

## 專案資料夾架構

程式依處理層分資料夾。每個 Python 套件資料夾有自己的 `pyproject.toml`、`tests/` 與
`README.md`，說明用途、安裝、套件、資料夾架構、對外介面與測試。

```text
nova-avatar/
├── contracts/        nova_contracts：跨層共用型別與 OpenAPI
├── core/             nova_core：伺服器、路由、輪次編排、VAD、設定檔、設定
├── services/
│   ├── stt/          nova_stt：語音轉文字
│   ├── llm/          nova_llm：回答模型、交接、天氣、RAGFlow、網頁搜尋
│   └── tts/          nova_tts：語音合成、聲線模型與訓練
├── avatar/           nova_render：MuseTalk 渲染與舞台場景
├── web/              控制台與舞台前端（Vue 3＋Vite）
├── config/           設定檔與本機機密（機密檔不進 git）
├── scripts/          跨層的安裝、啟動、設定、量測與 CI 腳本
├── integrations/     外部服務與獨立環境的部署檔（RAGFlow、Matcha 訓練）
├── tests/            整個 repo 層級的測試（授權、依賴鎖、啟動腳本、層邊界）
├── third_party/      第三方授權全文
├── ssl_certs/        本機 HTTPS 憑證（產生後不進 git）
├── data/、models/    數位人素材與模型權重（執行時產生，不進 git）
├── LICENSE、NOTICE、THIRD_PARTY_NOTICES.md   授權與來源聲明
├── CONTEXT.md        領域詞彙表
├── CODING_STANDARDS.md  程式碼審查規則
└── AGENTS.md         給 coding agent 的工作規則
```

| 資料夾 | 說明文件 |
| --- | --- |
| `contracts/` | [contracts/README.md](contracts/README.md) |
| `core/` | [core/README.md](core/README.md) |
| `services/stt/` | [services/stt/README.md](services/stt/README.md) |
| `services/llm/` | [services/llm/README.md](services/llm/README.md) |
| `services/tts/` | [services/tts/README.md](services/tts/README.md)（含聲線模型安裝） |
| `avatar/` | [avatar/README.md](avatar/README.md)（含 TensorRT 與效能） |
| `web/` | [web/README.md](web/README.md) |
| `config/` | [config/README.md](config/README.md) |
| `scripts/` | [scripts/README.md](scripts/README.md) |
| `integrations/` | [integrations/README.md](integrations/README.md)（含 RAGFlow 部署） |
| `tests/` | [tests/README.md](tests/README.md)（含目前版本測試基準） |

- 各層的 setup 與權重腳本在該層的 `scripts/`；根目錄 `scripts/` 只放跨層腳本。
- 層邊界由 `lint-imports` 守住：處理層不得 import 核心、彼此不得 import，核心只能經由
  各層的 `adapter` 與 `config_section`。處理層只 import `nova_core.utils`。
- `docs/`（架構決策紀錄、專案狀態、agent 筆記）與 `.scratch/`（規格、工單、量測輸出）
  只留在維護者本機，已列入 `.gitignore`，不會推上 GitHub。

## 開發與檢查

`config/config.yaml` 設定服務埠、SSL、允許的主機名稱、Avatar、VAD、STT、LLM 端點、
TTS、字幕與回覆模式；控制台可調整常用選項，並寫入 `config/runtime_overrides.yaml`
（優先於 `config.yaml`，聲音除外，見「首次設定」的「預設聲音」）。切換 Avatar、STT 或
TTS 引擎前，先中斷目前 WebRTC 會話。

開發與交付檢查與 [CI](.github/workflows/ci.yml) 相同：

```bash
uv sync --inexact --group dev --extra vad --extra musetalk
# 已啟用 TensorRT 時，同步依賴加上 --extra tensorrt。
uv lock --check
uv run ruff check .
uv run pyright
uv run lint-imports
uv run python scripts/generate_openapi.py --check
uv run python scripts/check-integration.py
uv run pytest
cd web
npm ci
npm run lint
npm test
npm run build
```

- ruff 含安全與 async 規則（例如 `requests` 必須設 timeout、async handler 內不得
  阻塞）；pyright 檢查 `core/nova_core/server` 的未綁定變數。
- ESLint 禁止新增 `v-html`，並涵蓋 `stage.html`。
- `core/tests/test_route_access.py` 要求每條路由都在 `core/nova_core/server/access.py` 分類。
- 測試不得寫入專案的 `data/`。測試放置原則與目前版本基準見 [tests/README.md](tests/README.md)。

`check-integration.py` 預設執行離線檢查；備妥設定檔指定的 LLM 與 Edge TTS 後，可用
`--smoke` 檢查實際服務。真實 WebRTC 語音回合的首音延遲以
`scripts/measure_first_audio.py` 量測（需關閉舞台頁，只在場域主機本機執行）。
審查規則見 [CODING_STANDARDS.md](CODING_STANDARDS.md)。

## 授權與來源

Nova Avatar 自行撰寫的程式採 [Apache-2.0](LICENSE)。MuseTalk 程式採 MIT 授權；
模型、權重與依賴另有條款。Wav2Lip 整合已於 2026-11-24 移除；早期版本中的 Wav2Lip
整合僅供 **Research / Non-commercial** 使用，不得視為可商用。RAGFlow、BGE-M3、語音、
資料集與外部服務也須各自核對條款；根目錄授權不會擴及它們。詳見
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)（含軟體組合與來源歸屬稽核）與
[NOTICE](NOTICE)。
