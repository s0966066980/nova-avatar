# Nova Avatar

Nova Avatar 是即時對話數位人系統。瀏覽器透過 WebRTC 雙向傳輸音視訊，後端依序完成語音端點偵測（VAD）、語音辨識（STT）、前處理與檢索、回答生成（LLM）、語音合成（TTS）與數位人嘴型渲染，將即時影音、字幕與看板送回瀏覽器。本分支專為 **NVIDIA Jetson AGX Orin**（ARM64、JetPack 7 / L4T R39.2.1、CUDA 13.2）優化，以 `:8010` HTTPS 單一入口提供服務。

**部署範圍**：僅供可信任的區網或 VPN 使用。控制台與數位人舞台皆免登入，任何能連到伺服器的人都能修改設定、使用外部 API 及永久刪除素材。請勿將服務直接公開到網際網路。

首次部署請從[安裝步驟](#安裝步驟)開始。已有環境可直接[啟動服務](#一鍵啟動)，再從[控制台與舞台入口](#控制台與舞台入口)驗證對話。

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
├── src/              後端核心（server、vad、asr、llm、tts、avatars、scene、knowledge、vision、weather、config）
│   ├── avatars/      數位人抽象層與精簡 MuseTalk 推論模組
│   ├── server/       aiohttp 服務、路由、settings/、voice/ 與 reply_streaming/
│   ├── tts/          TTS 引擎與語系路由（src/tts/router.py、engines/{magpie,melo,edge,google}.py）
│   ├── knowledge/    內嵌 Haystack + Qdrant 本機知識庫與 CPU 嵌入監督器
│   └── vision/gtr/   內建 MIT LibreYOLO GTR 人物靠近與深度偵測子集
├── web/              控制台（/）與獨立舞台（/stage.html），含 KnowledgeWorkbench.vue
├── config/           預設設定、商業審查基線與 .env 範本（機密與覆寫不入 git）
├── scripts/          依生命週期分組（dev/、ops/、workers/）
│   ├── ops/          build_musetalk_tensorrt.py、setup-magpie-tts.sh、setup-melotts.sh、check-integration.py
│   └── workers/      magpietts_worker.py、melotts_worker.py、yolo_proximity_worker.py
├── docs/             系統文件、ADR 決策紀錄與合規稽核清單
├── tests/            跨層整合、授權與依賴契約測試
├── models/、llama/   Whisper、MuseTalk、models/knowledge/ 嵌入 GGUF 與 LLM（執行期準備，不入 git）
└── data/             數位人素材、背景與 data/knowledge/ 向量索引（執行期產生，不入 git）
```

進階文件：[文件總覽](docs/README.md) · [安裝與 TensorRT 指南](docs/setup-and-tensorrt-guide.md) · [系統架構](docs/architecture.md) · [隱含工程規則](docs/implicit-rules.md) · [Jetson 建置與驗證](docs/jetson-orin.md) · [模型與授權](docs/models.md) · [知識庫](docs/knowledge.md) · [API 設定](docs/api-setup-guide.md) · [領域詞彙](CONTEXT.md)

### 核心引擎組合

| 層級 | 預設引擎 | 可選項目 | 備註 |
| --- | --- | --- | --- |
| 數位人渲染 | 即時 MuseTalk v1.5（官方原始權重 `weights: ""`） | 自訂 MuseTalk 權重、選用 `--anime-face`（授權待確認） | FP16 TRT UNet + TRT TAESD，按需載卸 SD-VAE（[ADR-0026](docs/adr/0026-musetalk-trt-taesd-and-on-demand-vae.md)、[ADR-0027](docs/adr/0027-musetalk-weights-trt-cache-and-anime-face-detector.md)） |
| 端點偵測（VAD） | Silero VAD（服務端串流） | — | 靜音 300 ms 判定結束；支援免按、按住說話與插話 |
| 語音辨識（STT） | `faster-whisper`（`base`；商業基線 `small` CUDA） | 其他 Whisper 大小 | 支援 `zh-TW`／`en-US`／`ja-JP`／`ko-KR` 同步 |
| 回答模型（LLM） | `config_jetson.yaml` `LFM2.5-2.6B`；`config_commercial.yaml` `Gemma-4-E2B`；`config.yaml` Ollama | `Owned llama-server`、Ollama、opt-in 雲端 OpenAI 相容端點 | 雲端金鑰以 `config/llm.env` 隔離（[ADR-0023](docs/adr/0023-allow-credentialed-cloud-llm-via-openai-api.md)） |
| 知識庫檢索（RAG） | 內嵌 Haystack + Qdrant 本機儲存 | CPU `Owned llama-server --embedding`（預設 `bge-m3`） | 支援嚴格依據拒答與工作台管理（[ADR-0022](docs/adr/0022-use-embedded-haystack-qdrant-knowledge.md)） |
| 語音合成（TTS） | `Edge TTS`（**僅供開發 / POC**） | `NVIDIA MagpieTTS`（357M 本機四語）／`MeloTTS`（離線四語）／`Google Cloud TTS` | 支援 `src/tts/router.py` 語系覆寫與 `scripts/workers/magpietts_worker.py`；商用請替換 Edge TTS |
| 天氣查詢（選用） | 關閉（需 `config/cwa.env`） | 中央氣象署 CWA OpenData | 兩階段輕量閘門，一般對話 0 ms 額外延遲 |
| 靠近偵測（選用） | 關閉 | 內建 MIT LibreYOLO GTR | 無人時跳過深度推論，支援控制台即時預覽 |

## 運作流程

### 1. 即時對話輪次

```text
訪客語音 / 文字 / 推薦提問
  └─▶ Silero VAD ──▶ faster-whisper ──▶ 品質閘門
        ├─▶（並行）CWA 天氣閘門 / Haystack + Qdrant 檢索（2.0s 預算）/ 對話附件
        └─▶ 回答模型純串流（口語 / 看板協定）
              └─▶ TTS 合成 PCM ──▶ 即時 MuseTalk（音訊主時鐘）──▶ WebRTC 輸出
```

- **輪次隔離與已播提交**：取消或插話即丟棄未播放片段，僅將實際送出音訊寫入對話記憶；串流斷路器開啟時直接播報固定降級語句。
- **單一活躍舞台與延遲套用**：`max_session: 1` 支援跨裝置一鍵接管（[ADR-0020](docs/adr/0020-single-active-stage-takeover-and-session-guard.md)）；連線中修改五類資源設定會寫入 `config/pending_settings.json`（HTTP `202`）待斷線後套用。
- **四語零文字舞台與兩階段重置**：`web/stage.html` 採右上常駐 1-Tap 四語分段軌（`中`／`EN`／`日`／`한`）與極簡靜態歡迎詞設定；短閒置清除畫面保留記憶，滿 120 秒執行完整清空。

### 2. 本機知識庫與嵌入模型工作台

集中於控制台 **「設定 → 知識庫與擴充能力」**（詳見 [knowledge.md](docs/knowledge.md)）：

1. **知識庫工作台（`KnowledgeWorkbench.vue`）**：管理 `data/knowledge/` 文件（`.txt`／`.md`／`.pdf`／`.docx`，單檔 20 MB）、切分預覽與相似度測試，並以按需純 CPU `Owned llama-server --embedding`（`-ngl 0`）建立索引。
2. **數位人知識範圍**：逐角色設定引用範圍與嚴格依據拒答模式（`strict_grounding`），保存於 `config/knowledge_settings.yaml`。

### 3. 人物靠近迎賓、對話附件與氣象查詢

- **靠近迎賓**：人員進入設定距離前鎖定收音，偵測到人時播報招呼詞並點亮四語分段軌，單擊即可切換語系並開放互動。
- **對話附件**：支援 PDF 與圖片多輪追問，不寫入永久知識庫（[conversation-attachments.md](docs/conversation-attachments.md)）。
- **氣象查詢**：於控制台「場域氣象查詢」設定 CWA 預設地點，亦支援對話臨時指定地點查詢。

## 安裝

### 環境需求

| 項目 | 需求 |
| --- | --- |
| 硬體與作業系統 | NVIDIA Jetson AGX Orin（ARM64）、Ubuntu 24.04 LTS、JetPack 7 / L4T R39.2.1 |
| CUDA 與工具鏈 | CUDA 13.2、cuDNN 9、Python 3.11（`uv`）、Node.js 22 與 npm |
| 系統套件 | `ffmpeg`、`ninja-build`、`cmake`、`build-essential`、`libopenblas-dev`、`pkg-config`、`lsof`、`openssl` |

```bash
sudo apt-get update && sudo apt-get install -y \
  ffmpeg ninja-build cmake build-essential libopenblas-dev pkg-config lsof openssl
```

### 安裝步驟

```bash
git clone --branch jetson-orin https://github.com/s0966066980/nova-avatar.git
cd nova-avatar

# 1. 安裝 Python 依賴與建置前端
uv sync --python 3.11 --extra vad
cd web && npm ci && npm run build && cd ..

# 2. （選用）本機 TTS：MeloTTS 或 NVIDIA MagpieTTS（NeMo-Speech.cpp）
# bash scripts/ops/setup-melotts.sh
# bash scripts/ops/setup-magpie-tts.sh

# 3. 產生多 SAN HTTPS 憑證
bash scripts/ops/create_ssl_certs.sh
```

### 準備模型與數位人素材

1. **回答模型（`llama/`）**：放入 `gemma-4-E2B_q4_0-it.gguf` 與 `gemma-4-E2B-it-mmproj.gguf`（下載指令見 [setup-and-tensorrt-guide.md](docs/setup-and-tensorrt-guide.md)）。
2. **語音辨識與嵌入模型**：`models/whisper-small/`（商業基線）與選用的 `models/knowledge/bge-m3-f16.gguf`。
3. **數位人素材（`data/avatars/musetalk_1/`）**：放入預設角色素材，或於控制台上傳影片匯入（選用動漫臉偵測器須另執行 `download_musetalk_weights.sh --anime-face`）。
4. **MuseTalk 權重與 TensorRT（選用）**：執行 `bash scripts/ops/download_musetalk_weights.sh`，並依 [realtime-avatar.md](docs/realtime-avatar.md) 與 [setup-and-tensorrt-guide.md](docs/setup-and-tensorrt-guide.md) 建置 TAESD / UNet / MagpieTTS 引擎。

## 首次設定

1. **HTTPS 憑證信任**：跨裝置開啟麥克風須信任 `ssl_certs/rootCA.crt`（切勿傳送 `*.key`），步驟見 [https-device-trust.md](docs/https-device-trust.md)。
2. **外部 API 金鑰（選用，`chmod 600`）**：複製 `config/{cwa,google_tts,llm}.env.example` 為對應 `.env`，步驟見 [api-setup-guide.md](docs/api-setup-guide.md)。

## 啟動與使用

### 一鍵啟動

```bash
# 開發模式（:8010 後端 + :3000 Vite HMR）
bash scripts/dev/start-jetson.sh

# 單一入口正式模式（先 npm run build）
bash scripts/dev/start-jetson.sh --prod

# 診斷與商業基線設定
# bash scripts/dev/start-jetson.sh --realtime        # 或 --read-aloud
# bash scripts/dev/start-jetson.sh --prod config/config_commercial.yaml
```

### 控制台與舞台入口

| 入口 | 預設位址 | 存取權限 |
| --- | --- | --- |
| 控制台 | `https://<orin-host>:8010/`（開發 `:3000`） | **無密碼**：管理模型、角色、知識庫、迎賓與規則 |
| 數位人舞台 | `https://<orin-host>:8010/stage.html`（開發 `:3000/stage.html`） | **無密碼**：訪客互動（受單一活躍舞台接管保護） |
| 健康檢查 | `https://<orin-host>:8010/health` | 公開，確認 `ready` 與 `model_ready` 皆為 `true` |

### 人物素材、MuseTalk 權重與延遲套用

| 想調整的項目 | 在控制台的操作 | 生效範圍 |
| --- | --- | --- |
| 臉部偵測器 | 匯入影片時選 `S3FD` 或已下載的動漫臉偵測器 | 僅影響本次製作；更換須重新匯入 |
| MuseTalk 權重 | 「數位人與舞台 → MuseTalk 權重」上傳與切換 | 所有角色共用；連線中改排入斷線後套用 |
| 嘴部銳化、貼回插值 | 「角色與引擎」調整推論畫質 | 依角色設定套用 |

自訂權重可透過 `scripts/ops/build_musetalk_tensorrt.py --weights <id>` 建置專屬快取（`.local/jetson/weights/<id>/`）。

## 開發與檢查

```bash
uv run python scripts/ops/check-cuda.py --models
uv run python scripts/ops/check-integration.py
uv run python scripts/ops/check-integration.py config/config_commercial.yaml
uv run pytest
cd web && npm test && npm run build
```

測試標記與環境差異見 [tests/README.md](tests/README.md)；實機 50 輪 soak 壓測見 [jetson-orin.md](docs/jetson-orin.md)。

## 授權與來源

Nova Avatar 自行撰寫的程式碼採 [Apache-2.0](LICENSE) 授權。MuseTalk 與內建 LibreYOLO GTR 子集採 MIT 授權；第三方模型、權重、語音、套件（包含 Haystack、Qdrant、BGE-M3、faster-whisper、MeloTTS、NVIDIA MagpieTTS 與 `NeMo-Speech.cpp`、Edge TTS、Google Cloud TTS、CWA OpenData 及外部端點）均受各自條款約束，不繼承根目錄 Apache-2.0 授權。詳細聲明與稽核見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、[NOTICE](NOTICE) 與 [來源標註稽核](docs/source-attribution-audit.md)。

## 最近更新紀錄

- **2026-12-30**：完成 MuseTalk ROI／GPU 管線與 WebRTC `ultrafast` 節拍優化、縮短 LLM 協定標記、Whisper `beam_size=1`、Silero 執行緒還原與降低播放緩衝以消除卡頓；無損移除死碼／GTR 訓練殘留並整併 TTS 引擎共用層，修復 14 項潛在 Bug（含共用 `PDF_LOCK`、VAD 短雜訊鎖死、錄影路徑與退避重連）並補齊回歸測試與擴充 [隱含工程規則](docs/implicit-rules.md)。
- **2026-12-29**：完成效能加速、C4/C10 精簡瘦身、Bug 修復補測與 [隱含工程規則](docs/implicit-rules.md)；同步整理 `README.md`、`CONTEXT.md`、`THIRD_PARTY_NOTICES.md`、`docs/` 全部技術文件與 ADR（移除失效連結與已停用功能描述，將 ADR-0028 標記為 `retired`）。
- **2026-12-28**：建置 `anime-ta2-all-last` 專屬 FP16 TRT UNet 引擎、移除閒置 DWPose、移植可切換 MuseTalk 權重／延遲套用／動漫臉偵測器，並停用預錄呈現（[ADR-0027](docs/adr/0027-musetalk-weights-trt-cache-and-anime-face-detector.md)）。
- **2026-12-23**：完整移除 Chatterbox 與零消費者自訂參考聲線，保留 **NVIDIA MagpieTTS Multilingual 357M**（[ADR-0025](docs/adr/0025-neural-tts-magpie.md)）與 MuseTalk FP16 TRT TAESD（[ADR-0026](docs/adr/0026-musetalk-trt-taesd-and-on-demand-vae.md)）。
- **2026-12-10**：導入內建 MIT LibreYOLO GTR 靠近偵測（[ADR-0018](docs/adr/0018-libreyolo-proximity-sensing.md)）與四語舞台流程（[ADR-0017](docs/adr/0017-session-owned-stage-language.md)）。

完整變更歷史請見 `git log`。
