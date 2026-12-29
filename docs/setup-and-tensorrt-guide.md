<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# Nova Avatar 完整安裝與 TensorRT 建置技術指南（Jetson AGX Orin）

本指南統整 **Nova Avatar（`jetson-orin` 分支）** 從零開始所需的系統環境、Python／前端依賴、各模組模型下載、選用動漫支援、HTTPS 憑證、外部 API 憑證隔離，以及 **MuseTalk / TAESD / 自訂權重 TensorRT 加速引擎**的完整建置、啟用與排錯流程。

> [!NOTE]
> 所有指令預設於專案根目錄（`nova-avatar/`）執行。若需部署對外商業版本，請先核對 [commercial-release-checklist.md](commercial-release-checklist.md) 與 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)，勿將未稽核或授權未確認的選用元件放入商用設定。

---

## 目錄

1. [系統與硬體需求](#1-系統與硬體需求)
2. [專案安裝與基礎環境](#2-專案安裝與基礎環境)
3. [HTTPS 多 SAN 憑證設定](#3-https-多-san-憑證設定)
4. [各模組模型與服務安裝](#4-各模組模型與服務安裝)
   - [4.1 對話 LLM（llama.cpp + Gemma-4-E2B）](#41-對話-llmllamacpp--gemma-4-e2b)
   - [4.2 語音辨識（STT）與端點偵測（VAD）](#42-語音辨識stt與端點偵測vad)
   - [4.3 本機知識庫（Haystack + Qdrant + CPU 嵌入模型）](#43-本機知識庫haystack--qdrant--cpu-嵌入模型)
   - [4.4 MuseTalk 基礎權重](#44-musetalk-基礎權重)
   - [4.5 選用動漫支援（動漫臉偵測器 + 自訂 MuseTalk 權重）](#45-選用動漫支援動漫臉偵測器--自訂-musetalk-權重)
   - [4.6 語音合成（TTS：MagpieTTS / MeloTTS / Google / Edge）](#46-語音合成ttsmagpietts--melotts--google--edge)
   - [4.7 人物靠近偵測（選用：內建 MIT LibreYOLO GTR）](#47-人物靠近偵測選用內建-mit-libreyolo-gtr)
   - [4.8 外部 API 憑證隔離設定](#48-外部-api-憑證隔離設定)
5. [TensorRT 加速引擎建置完整指南](#5-tensorrt-加速引擎建置完整指南)
   - [5.1 架構與回退鏈（ADR-0026 / ADR-0027）](#51-架構與回退鏈adr-0026--adr-0027)
   - [5.2 步驟 A：下載輕量解碼器 TAESD](#52-步驟-a下載輕量解碼器-taesd)
   - [5.3 步驟 B：建置官方 MuseTalk UNet 與 TAESD 引擎](#53-步驟-b建置官方-musetalk-unet-與-taesd-引擎)
   - [5.4 步驟 C：為自訂／動漫權重建置專屬 TensorRT UNet 引擎](#54-步驟-c為自訂動漫權重建置專屬-tensorrt-unet-引擎)
   - [5.5 步驟 D：啟用設定、執行期回退與快取生命週期](#55-步驟-d啟用設定執行期回退與快取生命週期)
6. [啟動、驗證與常見排錯](#6-啟動驗證與常見排錯)

---

## 1. 系統與硬體需求

本流程對應以下實機驗證環境：

| 項目 | 建議／驗證版本 |
| --- | --- |
| 硬體 | NVIDIA Jetson AGX Orin 64GB（ARM64 / `aarch64`，SM `8.7`） |
| 作業系統 | Ubuntu 24.04 LTS、JetPack 7 / L4T R39.2.1 |
| CUDA / cuDNN / TRT | CUDA Toolkit 13.2（`/usr/local/cuda`）、cuDNN 9、TensorRT 11.5 |
| 工具鏈 | Python 3.11（`>=3.10,<3.12`）、[uv](https://docs.astral.sh/uv/)、Node.js 22 與 npm |
| 磁碟空間 | 建議預留 ≥ 40 GB（模型、GGUF、ONNX 中繼檔與 TensorRT `.engine`） |

安裝基礎系統套件：

```bash
sudo apt-get update
sudo apt-get install -y \
  ffmpeg ninja-build cmake build-essential \
  libopenblas-dev pkg-config lsof openssl curl git
```

---

## 2. 專案安裝與基礎環境

### 2.1 取得程式碼

```bash
git clone --branch jetson-orin https://github.com/s0966066980/nova-avatar.git
cd nova-avatar
```

### 2.2 Python 虛擬環境與本地 CUDA CTranslate2

```bash
uv sync --python 3.11 --extra vad --extra musetalk
```

> [!IMPORTANT]
> **ARM64 CUDA 特別說明（詳見 [jetson-orin.md](jetson-orin.md)）**：
> - `pyproject.toml` 在 `aarch64` 上鎖定官方 `pytorch-cu130` 索引的 `torch==2.11.0`、`torchvision==0.26.0`、`torchaudio==2.11.0`（CUDA 13.2 驅動向下相容 cu130 runtime）。
> - PyPI 上的 ARM64 `ctranslate2==4.8.2` wheel **不含 CUDA backend**；本機已編譯的 CUDA wheel 須放在 `.local/jetson/wheels/ctranslate2-4.8.2-cp311-cp311-linux_aarch64.whl`，且依賴的原生函式庫位於 `.local/jetson/ctranslate2/lib/`。搬移專案目錄後請重新對齊原生函式庫路徑。
> - 若 `uv` 因 NVIDIA `cuSPARSELt 0.8.0` ARM64 wheel metadata tag 異常而反覆重裝，可執行：
>   ```bash
>   uv run --no-sync python scripts/ops/fix-jetson-wheel-tags.py
>   ```
> - 已安裝之 `onnxruntime`（`>=1.16,<1.24`）用於選用動漫臉偵測器 CPU 推論，無需額外編譯。

### 2.3 前端套件安裝與正式建置

```bash
cd web
npm ci
npm run build
cd ..
```

- 開發模式（`bash scripts/dev/start-jetson.sh`）由 Vite `:3000` 提供 HMR；正式單一入口模式（`--prod`）由 `:8010` 直接提供 `web/dist/`。

---

## 3. HTTPS 多 SAN 憑證設定

跨裝置使用瀏覽器麥克風（`getUserMedia`）與 WebRTC 必須透過受信任的 HTTPS：

```bash
# 基本產生（自動偵測主機名稱與區網 IP）
bash scripts/ops/create_ssl_certs.sh

# 若需加入額外網域或 Tailscale 主機名稱
bash scripts/ops/create_ssl_certs.sh --host my-orin.tailnet.ts.net
```

憑證輸出於 `ssl_certs/`（`rootCA.crt`、`localhost.crt`、`localhost.key`）。請將 **`ssl_certs/rootCA.crt`**（切勿傳送 `*.key`）匯入客戶端裝置信任清單，各作業系統步驟見 [https-device-trust.md](https-device-trust.md)。

---

## 4. 各模組模型與服務安裝

所有執行期模型與資產皆不入 Git（由 `.gitignore` 排除），統一放置於 `llama/`、`models/`、`data/` 與 `.local/jetson/`。

### 4.1 對話 LLM（llama.cpp + Gemma-4-E2B）

1. **`llama-server` 編譯**：固定使用 llama.cpp `v0.5.0`，以 `-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=87` 編譯，執行檔位於 `.local/jetson/llama.cpp/build/bin/llama-server`（可設 `NOVA_BUILD_JOBS=4` 避免編譯期吃滿記憶體）。
2. **下載預設模型（`Gemma-4-E2B` QAT q4_0 + 多模態投影 `mmproj`，Apache-2.0）**：

```bash
uvx --from huggingface_hub hf download google/gemma-4-E2B-it-qat-q4_0-gguf \
  gemma-4-E2B_q4_0-it.gguf gemma-4-E2B-it-mmproj.gguf \
  --revision 675cff42a74c774d6cb76f76d8eacb49b48c9b93 \
  --local-dir llama
```

3. 若不使用系統級 Ollama，建議停用常駐的 `ollama.service` 以釋放約 1.7 GB 統一記憶體：

```bash
sudo systemctl disable --now ollama
```

### 4.2 語音辨識（STT）與端點偵測（VAD）

- **Silero VAD**：已隨 `uv sync --extra vad` 內建，無需另外下載權重。
- **faster-whisper `small`（商業審查基線，MIT）**：準備 CTranslate2 格式模型至 `models/whisper-small/`（支援 `zh-TW` / `en-US` / `ja-JP` / `ko-KR`）。若暫用 `base`，首次啟動會自動下載。

### 4.3 本機知識庫（Haystack + Qdrant + CPU 嵌入模型）

知識庫採內嵌 **Haystack + Qdrant 本機磁碟向量儲存**（`data/knowledge/`），無需額外啟動資料庫容器。嵌入服務由後端按需啟動純 CPU `Owned llama-server --embedding`（`-ngl 0`，監聽 `127.0.0.1:11437`），避免搶佔 GPU。

將嵌入 GGUF 模型（預設建議 `bge-m3-f16.gguf`）放入 `models/knowledge/` 即可於控制台「**設定 → 知識庫與擴充能力**」建立索引。詳見 [knowledge.md](knowledge.md)。

### 4.4 MuseTalk 基礎權重

```bash
# 下載並驗證官方基礎權重
bash scripts/ops/download_musetalk_weights.sh

# 僅檢查既有檔案完整性（不下載）
bash scripts/ops/download_musetalk_weights.sh --check
```

此腳本會下載並驗證以下項目（**已移除閒置的 DWPose / `mmpose` 路徑**，不需下載 `dw-ll_ucoco_384.pth` 亦不需安裝 OpenMMLab `mmcv` / `mmpose`）：

- `models/musetalk/musetalkV15/{unet.pth, musetalk.json}`（官方 MuseTalk v1.5 UNet）
- `models/sd-vae/`（`stabilityai/sd-vae-ft-mse`，僅在匯入角色製作 `latents.pt` 與無 TAESD 回退時使用）
- `models/musetalk/whisper/`（`openai/whisper-tiny` 音訊特徵提取器）
- `models/musetalk/s3fd-619a316812/s3fd-619a316812.pth`（預設真人臉部偵測器）
- `models/face-parse-bisent/{79999_iter.pth, resnet18-5c106cde.pth}`（口型遮罩解析）

### 4.5 選用動漫支援（動漫臉偵測器 + 自訂 MuseTalk 權重）

> [!WARNING]
> 動漫臉偵測器（`deepghs/anime_face_detection` / `face_detect_v1.4_s/model.onnx`）在模型卡標示 MIT，但外觀疑似 Ultralytics YOLO 匯出（存在 AGPL-3.0 風險），目前狀態為 **`License status: unconfirmed`**。因此它**不會**隨預設指令下載，也不得納入 `config/config_commercial.yaml`。詳見 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md#anime-face-detector-optional)。

**1. 下載選用動漫臉偵測器（固定 revision + SHA-256 驗證）**：

```bash
bash scripts/ops/download_musetalk_weights.sh --anime-face

# 僅驗證已下載檔案的 SHA-256
bash scripts/ops/download_musetalk_weights.sh --anime-face --check
```

- 目標路徑：`models/musetalk/anime-face/face_detect_v1.4_s/model.onnx`
- 固定 revision：`784dc4c0bb692351ddcdbe6131a050b17d3025d5`
- 固定 SHA-256：`403b5bc93b6ff789b7d183418df4a1364049bac00c24acd927604a7ff6891483`
- 下載完成後，在控制台「**數位人與舞台 → 角色與引擎 → 匯入自訂短影片以產生新角色**」即可選取「**動漫臉偵測器**」（使用原始框 `margins=(0, 0)` 與約 1 秒時間平滑 `median=25, mean=13`）。

**2. 放置或上傳自訂 MuseTalk 權重**：

每組權重獨立一個資料夾（名稱只允許英數字、`.`、`-`、`_`，須以英數字開頭），亦可直接透過控制台「**數位人與舞台 → MuseTalk 權重**」上傳（`unet.pth` 上限 8 GiB、`musetalk.json` 上限 1 MiB，不會覆蓋同名權重）：

```text
models/musetalk/weights/<weights_id>/
├── unet.pth        # UNet state dict（介面須為 in_channels=8, out_channels=4, cross_attention_dim=384）
├── musetalk.json   # diffusers UNet2DConditionModel 設定（架構不可大於官方原始 MuseTalk）
└── info.json       # 選填：{"label": "顯示名稱", "description": "說明"}
```

- 刪除權重時只移至 `models/musetalk/weights/.deleted/` 回收桶，可復原或永久刪除；使用中或等待套用的權重無法刪除。
- 若連線中切換權重、角色、LLM、VAD 或 STT，系統會將變更持久化至 `config/pending_settings.json`（HTTP `202`），待所有 WebRTC 連線斷開或服務啟動時自動套用。

### 4.6 語音合成（TTS：MagpieTTS / MeloTTS / Google / Edge）

| 引擎 | 安裝方式 | 備註 |
| --- | --- | --- |
| **NVIDIA MagpieTTS 357M**（推薦本機四語超低延遲） | `bash scripts/ops/setup-magpie-tts.sh` | 自動編譯 `NeMo-Speech.cpp`（SM `87`、含 `ZH`/`JA`）、下載 GGUF 至 `.local/jetson/magpie-tts/` 並執行 `doctor`；權重採 `NVIDIA Open Model License`（[ADR-0025](adr/0025-neural-tts-magpie.md)） |
| **MeloTTS**（本機離線四語，MIT） | `bash scripts/ops/setup-melotts.sh` | 建立獨立 `.venv-melotts` 隔離 `transformers==4.27.4` 依賴 |
| **Google Cloud TTS**（選用雲端） | 設定 `config/google_tts.env` | 見 [api-setup-guide.md](api-setup-guide.md) 與 [ADR-0021](adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md) |
| **Edge TTS**（僅供開發／POC） | 隨主環境安裝 | 線上條款未通過商用審查，對外交付必換 |

> 可透過 `NOVA_CUDA_ARCH=87` / `NOVA_NEMO_SPEECH_REF=v0.3.1` 覆寫 MagpieTTS 編譯參數；若要在無 GPU 環境安裝純 CPU MeloTTS，設定 `NOVA_MELOTTS_CPU_ONLY=1`。

### 4.7 人物靠近偵測（選用：內建 MIT LibreYOLO GTR）

系統已內建精簡 MIT 授權 LibreYOLO GTR 推論子集（`src/vision/gtr/`，無需額外虛擬環境，見 [ADR-0018](adr/0018-libreyolo-proximity-sensing.md)）。接上 USB 攝影機並於控制台「**設定 → 知識庫與擴充能力 → 靠近偵測（YOLO）**」啟用，需備妥 `models/yolo/LibreGTRs-seg.pt` 與 `models/yolo/LibreGTRs-depth.pt` 權重。

### 4.8 外部 API 憑證隔離設定

外部金鑰僅保存在伺服器本機 `.env` 檔，不傳入前端亦不入 Git：

```bash
cp config/cwa.env.example config/cwa.env && chmod 600 config/cwa.env
cp config/google_tts.env.example config/google_tts.env && chmod 600 config/google_tts.env
cp config/llm.env.example config/llm.env && chmod 600 config/llm.env
```

各項金鑰申請與欄位說明見 [api-setup-guide.md](api-setup-guide.md)。

---

## 5. TensorRT 加速引擎建置完整指南

### 5.1 架構與回退鏈（ADR-0026 / ADR-0027）

TensorRT 引擎與特定 **GPU 架構（SM `8.7`）、模型權重、CUDA 及 TensorRT 版本**綁定，統一存放於機器本機快取區 `.local/jetson/`（不入 Git）。

```text
UNet 推論優先序：
  官方權重 (weights="")：  config.model.musetalk.unet_engine_path  → 官方 PyTorch FP16 UNet
  自訂權重 (weights=<id>)：.local/jetson/weights/<id>/musetalk-unet-fp16.engine → 該組權重 PyTorch FP16 UNet
  （※ 自訂權重永遠略過官方 unet_engine_path，絕不誤跑官方真人權重）

解碼器（Decoder）推論優先序（所有權重共用）：
  tiny_vae_engine_path (TRT TAESD FP16) → tiny_vae_path (PyTorch TAESD) → SD-VAE
```

- 啟用加速引擎時，啟動期不再常駐閒置的 PyTorch UNet（約 1.64 GB）與 SD-VAE（約 160 MB）；推論期若引擎失敗，會釋放引擎並從磁碟按需延遲載入回退模型。
- 匯入新角色製作 `latents.pt` 時，仍會短暫載入 Encoder-only SD-VAE（約 68.4 MB），完成後立即卸載並釋放 GPU 記憶體。

### 5.2 步驟 A：下載輕量解碼器 TAESD

```bash
uvx --from huggingface_hub hf download madebyollin/taesd \
  config.json diffusion_pytorch_model.safetensors README.md \
  --revision 614f76814bbe30edbe2e627ace1c2234c81a2c0e \
  --local-dir .local/jetson/taesd
```

- **來源授權**：`madebyollin/taesd`（MIT）。TAESD 為近似解碼，牙齒與唇緣細節會略微柔化，但可將 Orin 解碼耗時大幅降低。

### 5.3 步驟 B：建置官方 MuseTalk UNet 與 TAESD 引擎

使用整合建置腳本 [build_musetalk_tensorrt.py](../scripts/ops/build_musetalk_tensorrt.py)：

```bash
# 1. 建置官方 MuseTalk v1.5 UNet FP16 引擎
#    產出：.local/jetson/onnx-unet/musetalk-unet-fp16.onnx
#          .local/jetson/musetalk-unet-fp16.engine
uv run python scripts/ops/build_musetalk_tensorrt.py \
  --export-onnx --build-fp16 --avatar musetalk_avatar

# 2. 建置 TAESD FP16 引擎並執行 PSNR/SSIM 與 VRAM 基準測試
#    產出：.local/jetson/onnx-taesd/musetalk-taesd-fp16.onnx
#          .local/jetson/musetalk-taesd-fp16.engine（約 2.61 MB）
uv run python scripts/ops/build_musetalk_tensorrt.py \
  --taesd-all --avatar musetalk_avatar

# （或一次執行完整流程，含官方 UNet FP16 + 基準測試）
uv run python scripts/ops/build_musetalk_tensorrt.py --all --avatar musetalk_avatar
```

選用參數說明：

| 參數 | 用途 |
| --- | --- |
| `--avatar <id>` | 指定用來做基準測試／校正的角色目錄（位於 `data/avatars/<id>/`） |
| `--max-batch <n>` | 設定 TensorRT dynamic shape 最大 batch（預設 `8`，對應 `batch_size: 8`） |
| `--build-int8` | 實驗性 UNet INT8 QDQ 校正與建置（非預設） |
| `--build-taesd-int8` | 實驗性 TAESD INT8 建置對照（非預設，FP16 已足夠快） |
| `--benchmark` | 僅執行既有引擎的延遲與畫質對照測試 |

**Orin 官方基線實測參考（`musetalk_avatar`、`batch=8`，詳見 [ADR-0026](adr/0026-musetalk-trt-taesd-and-on-demand-vae.md)）**：
- `TRT TAESD FP16` 引擎 `2.61 MB`：解碼 `17.01 ms/batch=8`（`3.34 ms/batch=1`），對 PyTorch TAESD `PSNR 57.42 dB`、`SSIM 0.99913`。
- `TRT UNet FP16 + TRT TAESD FP16` 端到端：**`12.96 ms/幀`（`77.1 FPS`，`p95 = 13.30 ms/幀`）**。
- PyTorch CUDA 配置：`1881.4 MB → 76.3 MB`（省 `1805.1 MB`）；啟動期峰值 RSS：`7679.1 MB → 4410.0 MB`（省 `3269.1 MB`）。

### 5.4 步驟 C：為自訂／動漫權重建置專屬 TensorRT UNet 引擎

只要加上 `--weights <id>`，腳本會自動驗證 `models/musetalk/weights/<id>/`、匯出 FP16 ONNX，並建置該組權重專屬的 FP16 TensorRT 引擎（建議建置前先停掉運作中的後端，避免爭搶 GPU 記憶體）：

```bash
uv run python scripts/ops/build_musetalk_tensorrt.py --weights anime-ta2-all-last
```

產出位置（固定與權重來源分離）：

```text
.local/jetson/weights/<id>/
├── onnx-unet/musetalk-unet-fp16.onnx
└── musetalk-unet-fp16.engine
```

**Orin 實機驗證數據（`anime-ta2-all-last`，573M 參數，2026-12-28）**：
- ONNX 匯出耗時 `9.8 s`（`1094.4 MB`）；TensorRT FP16 編譯耗時 `209.3 s`（`1102.3 MB`，I/O 全 `HALF`，`Int8-refs=0`）。
- `batch=1`：PyTorch FP16 `45.37 ms` → TRT FP16 **`18.46 ms`**（**`2.46×` 加速**，`max_diff=0.01758`、`mean_diff=0.001755`）。
- `batch=8`：PyTorch FP16 `101.15 ms`（`12.64 ms/幀`）→ TRT FP16 **`54.33 ms`**（**`6.79 ms/幀`**，**`1.86×` 加速**，`max_diff=0.02148`、`mean_diff=0.001751`）。
- 建置完成後，控制台「**MuseTalk 權重**」列表會自動顯示 **`TRT 引擎已就緒`**（`trt_engine_ready: true`）。

### 5.5 步驟 D：啟用設定、執行期回退與快取生命週期

在設定檔（例如 `config/config_jetson_realtime.yaml` 或主設定檔的 `model.musetalk` 區塊）確認以下欄位：

```yaml
model:
  type: musetalk
  avatar_id: musetalk_1  # 依實際角色目錄填寫（如 musetalk_1 / musetalk_avatar）
  batch_size: 8
  musetalk:
    weights: ""  # "" 為官方原始權重；填 <id> 則啟用自訂權重
    tiny_vae_path: .local/jetson/taesd
    tiny_vae_engine_path: .local/jetson/musetalk-taesd-fp16.engine
    vae_engine_path: ""  # 與 tiny_vae_engine_path 互斥
    unet_engine_path: .local/jetson/musetalk-unet-fp16.engine
```

- **切換自訂權重時**：無需手動修改 `unet_engine_path`；`factory.py` 會自動忽略官方 `unet_engine_path`，改偵測 `.local/jetson/weights/<id>/musetalk-unet-fp16.engine`（存在就用 TRT，不存在就走該組權重 PyTorch FP16），同時保留共用的 `tiny_vae_engine_path`。
- **回收桶與快取清理**：移入回收桶時 `.local/jetson/weights/<id>/` 暫留以利快速復原；從回收桶**永久刪除**且無同名現役權重時，會一併清除 `.local/jetson/weights/<id>/`。
- **何時需要重建引擎**：升級 JetPack／CUDA／TensorRT、更換 GPU 裝置，或替換同名 `unet.pth` 後，請重新執行 `--weights <id>`（官方權重則重跑 `--export-onnx --build-fp16`）。

---

## 6. 啟動、驗證與常見排錯

### 6.1 啟動方式

```bash
# 開發模式（:8010 後端 + :3000 Vite HMR）
bash scripts/dev/start-jetson.sh

# 正式單一入口模式（:8010 直接提供 web/dist/）
cd web && npm run build && cd ..
bash scripts/dev/start-jetson.sh --prod

# 指定商業審查設定檔啟動
bash scripts/dev/start-jetson.sh --prod config/config_commercial.yaml

# 診斷模式（不啟動 LLM / VAD / ASR，只測即時 MuseTalk 或固定朗讀）
bash scripts/dev/start-jetson.sh --realtime
bash scripts/dev/start-jetson.sh --read-aloud
```

健康檢查：`curl -sk https://127.0.0.1:8010/health`（確認 `ready` 與 `model_ready` 皆為 `true`）。

### 6.2 安裝與建置後完整驗證

```bash
# 1. CUDA 矩陣、FP16 卷積、CTranslate2 與實模型載入檢查
uv run python scripts/ops/check-cuda.py --models

# 2. 預設與商業審查設定整合檢查
uv run python scripts/ops/check-integration.py
uv run python scripts/ops/check-integration.py config/config_commercial.yaml

# 3. 後端與前端測試及建置
uv run pytest
cd web && npm test && npm run build
```

### 6.3 常見排錯

| 現象 | 原因與處理 |
| --- | --- |
| `Found GPU0 Orin which is of compute capability (CC) 8.7` 警告 | PyTorch `cu130` wheel 的正常提醒，已於 Orin 實測通過；請以 `check-cuda.py --models` 實際推論為準。 |
| `DLA requests all profiles have same min, max, and opt value` 警告 | 建置 TensorRT dynamic shape（batch `1–8`）時的正常訊息，所有層皆在 GPU 執行。 |
| 動漫臉偵測器在控制台呈灰色停用 | 尚未下載 ONNX 檔；執行 `bash scripts/ops/download_musetalk_weights.sh --anime-face` 後重整設定頁即可。 |
| 自訂權重在控制台顯示 `PyTorch 推論` | 尚未建置專屬引擎；執行 `uv run python scripts/ops/build_musetalk_tensorrt.py --weights <id>` 後重整即可。 |
| 建置 TensorRT 時 OOM 或卡住 | 先停止運作中的 `start-jetson.sh`／`llama-server`，確保無背景 GPU 程式爭搶統一記憶體。 |
| `choose either TensorRT VAE or the approximate tiny decoder` | `vae_engine_path` 與 `tiny_vae_engine_path`（或 `tiny_vae_path`）互斥，保留其一並將另一項設為 `""`。 |
| 找不到 GGUF 模型或嵌入服務無法啟動 | 確認對話模型位於 `llama/`、嵌入模型位於 `models/knowledge/`，並檢查 `logs/start-all-backend.log`（開發模式）或 `logs/start-server.log`（`--prod` 模式）。 |
| 控制台顯示「等待斷線後套用」且無法刪除某權重 | 該設定已排入 `config/pending_settings.json`；關閉控制台與舞台所有 WebRTC 連線（或重啟後端）即會自動套用。 |
