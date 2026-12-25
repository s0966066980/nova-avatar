<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# nova-render

數位人渲染層（ADR 0027）。Python 套件名稱是 `nova_render`，內含 `musetalk`（MuseTalk 整合）與 `scene`（舞台背景與綠幕合成）。

與 STT、LLM、TTS 不同，渲染留在核心行程內，只以程式介面隔開（`nova_contracts.avatar`，沒有 loopback HTTP）。

## 職責

- 依核心交來的 TTS PCM 逐格產生嘴型畫面與影像輸出（`base`、`audio_stream_handler`、`video_output`）；本層不持有 TTS。
- 模型載入與換人物（`factory`、`builder`）、人物素材目錄與匯入（`catalog`、`asset_io`）、嘴型畫質（`mouth_quality`）。
- 舞台場景：背景圖片／影片的解碼、綠幕去背與合成、角色呈現（`scene.service`、`scene.role_presentation`）。

## 安裝

在專案根目錄依[安裝步驟](../README.md#安裝步驟)建置環境，根專案會以可編輯模式安裝本套件。下列指令皆從專案根目錄執行。MuseTalk 與 TensorRT 是選用 extra：`uv sync --extra musetalk`、`--extra tensorrt`。

## 套件說明

| 第三方依賴 | 用途 |
| --- | --- |
| `numpy<2` | 音訊特徵 |
| `opencv-python-headless`、`Pillow`、`scipy`、`av` | 影像與影片（`scipy` 供 MuseTalk 人臉偵測使用） |
| `tqdm` | 進度 |
| `nova-avatar-musetalk`（`musetalk` extra） | MuseTalk 移植碼與 OpenMMLab 依賴（MIT，Tencent Music Entertainment Group） |
| `tensorrt-cu12==10.16.1.11`、`onnx==1.17.0`（`tensorrt` extra） | UNet／VAE FP16 引擎，僅 Linux x86_64 |

## 資料夾架構

```text
avatar/
├── nova_render/
│   ├── adapter.py、config_section.py、factory.py、catalog.py   核心使用的入口與引擎目錄
│   ├── base.py、builder.py、asset_io.py、video_output.py       渲染共用邏輯與素材讀寫
│   ├── musetalk/      MuseTalk 移植碼（保留上游版權與 Modified by 標示）
│   ├── scene/         舞台場景與角色畫面呈現
│   └── fake.py        測試用 fake 渲染器
├── scripts/           權重下載、TensorRT 建置與驗證、量測
├── tests/             不需要核心的測試
└── pyproject.toml
```

## 對外介面

- `nova_render.adapter.create_avatar_service()`：回傳 `nova_contracts.avatar.AvatarService`；每場對話的渲染器是 `AvatarRenderer`。
- `nova_render.config_section`：核心的設定載入器用它遷移與匯出 `model` 設定段落。
- 其餘模組是內部實作，核心不得 import（import-linter 契約 `avatar-internals-private`）。
- 型別在 [`nova_contracts.avatar`](../contracts/README.md)。

## 引擎

| 引擎 | `model.type` | 備註 |
|---|---|---|
| MuseTalk | `musetalk` | 授權為 MIT（Tencent Music Entertainment Group 著作權）；模型與相依套件各有授權，見 [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) |
| FeatherTalk | `feathertalk` | 選用的單角色串流渲染器，每位角色需要專屬視覺權重 |
| fake | `fake` | 只供測試，輸出固定畫面，不出現在控制台 |

Wav2Lip 整合已於 2026-11-24 移除、不再內建；它的上游程式與權重屬 **Research / Non-commercial**，不得進入商用發行版，細節見 `THIRD_PARTY_NOTICES.md`。

`nova_render/musetalk/` 帶著自己的 `pyproject.toml`（套件 `nova-avatar-musetalk`，OpenMMLab 等重型依賴），由 `nova-render` 的 `musetalk` extra 引用；其中 `utils/`、`whisper/` 是 MuseTalk 上游衍生程式，保留各檔的上游授權標示與 `Modified by HongXian0903, 2026`。

## 選擇臉部偵測器

在控制台「匯入自訂短影片」製作 MuseTalk 人物素材時，可以選擇找臉的方式；每次預設 S3FD。

| 偵測器 | 適合 | 臉框 |
|---|---|---|
| S3FD | 真人 | 偵測框四周略為外擴；安裝了 mmpose 時改用臉部關鍵點 |
| 動漫臉偵測器 | 動漫、卡通、3D 動畫風格 | 直接使用偵測框，並做約一秒的時間平滑，減少說話時的抖動 |

動漫臉偵測器是選用模型（`deepghs/anime_face_detection` 的 `face_detect_v1.4_s`，45 MB，在 CPU 執行），下載後才能選：

```bash
bash avatar/scripts/download_musetalk_weights.sh --anime-face
```

選擇會記在該份人物素材 `avator_info.json` 的 `face_detector`，製作後不能更換；要改用另一種，請以原影片重新匯入。`genavatar_musetalk.py` 固定使用 S3FD。

「角色訓練」建立 FeatherTalk 角色時也可以選擇，每次預設真人臉。選擇套用在兩處：上傳新的閉嘴影片時製作 MuseTalk 素材，以及 FeatherTalk 前處理找臉。真人臉在前處理沿用 FeatherTalk 內建的 SCRFD；動漫臉改用動漫臉偵測器的框，再由 FeatherTalk 內建的模型標出 110 個關鍵點。該模型以真人臉訓練，正面的動漫臉可用，側臉和非人角色的關鍵點不準。

模型的授權尚待確認，見 [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md#anime-face-detector-optional)。

## 切換 MuseTalk 權重

除了原始權重，還可以放入多組介面相同的 UNet 權重，在控制台「Avatar模型」→「MuseTalk 權重」新增、切換和刪除。也可以直接把檔案放進資料夾；每組權重一個資料夾，名稱只能使用英文、數字、`.`、`-` 和 `_`：

```text
models/musetalk/weights/<名稱>/
├── unet.pth        # UNet state dict
├── musetalk.json   # diffusers UNet2DConditionModel 設定；架構不能大於原始 MuseTalk
└── info.json       # 選填：{"label": "顯示名稱", "description": "說明"}
```

- 原始權重留在 `models/musetalk/musetalkV15/`，不會被改動，隨時可以切回。
- 同時只載入一組，所有 MuseTalk 人物共用；連線中儲存的選擇會等控制台與舞台都斷線後套用，載入失敗時沿用目前的模型。
- 以原始權重建立的 TensorRT UNet 引擎不適用其他權重，切換後 UNet 改用 PyTorch；VAE 引擎不受影響。
- 控制台新增時上傳 `unet.pth`（上限 8 GiB）和 `musetalk.json`，不會覆蓋同名權重。
- 刪除只移到 `models/musetalk/weights/.deleted/`，使用中、等待套用和原始權重不能刪。控制台的「權重回收桶」可以復原或永久刪除，永久刪除後才釋放磁碟空間。
- 人物素材製作與 FeatherTalk 角色訓練固定使用原始權重。
- 只放入可信來源的檔案，並自行確認權重授權。

## FeatherTalk 即時串流

從 Nova Avatar 根目錄將 FeatherTalk 專案安裝至既有虛擬環境。

```bash
uv pip install --python .venv/bin/python --no-deps -e "/path/to/FeatherTalk"
```

將共用音訊權重 `feather_hubert.pth` 放在 `models/feathertalk/`。
在 `data/avatars/<角色 ID>/` 放入該角色的 `last.pth`、`full_body_img/` 與
`landmarks/`，影格及關鍵點須從 0 連續編號。角色資料可用 FeatherTalk 的
`data_utils/process.py` 產生，專屬權重由 `train.py` 產生。

重新啟動 Nova Avatar 後，在控制台的「數位人設定檔」編輯主數位人，將推理引擎選為
FeatherTalk 並選擇對應的人物素材。儲存後到「角色組合與交接」停用專門數位人，
再按「套用組合」。尚未套用設定檔的環境，也可直接從推理引擎設定切換。
語音以 20 ms 的 PCM 音訊幀輸入，
使用最多約 400 ms 的首段前瞻緩衝，並以每秒 25 張影格配對輸出到 WebRTC。
測試首音延遲時須另外計入文字生成、TTS 與 WebRTC 開銷。

## 從 MuseTalk 製作 FeatherTalk 角色

在控制台開啟「數位人與畫質」→「角色訓練」。主機須有 CUDA、FFmpeg、MuseTalk 權重及上方安裝的 FeatherTalk 原始碼。依 FeatherTalk 的安裝說明備妥訓練依賴、VGG19 權重，以及 `data_utils/` 中的 `scrfd_2.5g_kps.onnx`、`checkpoint_epoch_335.pth.tar` 和 `mean_face.txt`。

1. 選擇已有的 MuseTalk 人物素材，或上傳正面、自然閉嘴、會眨眼微動的影片。原片為綠幕時勾選綠幕。控制台會保留原背景，讓角色日後能搭配其他舞台背景。
2. 指定秒數、回答模型、語音合成引擎與聲線，或上傳長度相符的 WAV／MP3。自動講稿可加生成指令，也可自行貼上講稿。Google Cloud TTS 的用量與對話計入同一份 Google Cloud 帳單。使用雲端模型時，生成指令會傳送至所選服務，請確認素材與服務的使用條件。
3. 選擇 FeatherTalk 或 MobileOne。預設產生 180 秒、25 FPS 的訓練影片，訓練 60 輪、批次大小 8。第一次製作可選分階段模式，聽取配音並檢查影片後再繼續。工作交由後端執行，開始後舞台暫停服務，整批結束再恢復。
4. 在「訓練佇列」查看進度。暫停訓練會等到檢查點完成，續訓時指定的輪數包含已訓練輪數。完整紀錄與產物存放在 `data/training/`，清理前處理快取後可由訓練影片重建。
5. 在「品質比較」同步播放兩個引擎產生的影片。離線速度包含編碼，FeatherTalk 使用已算好的語音特徵。請再以數位人設定檔試講，確認待機、開口及回答收尾效果後套用。新版本使用原片的待機動作，既有未標記的說話素材維持固定待機影格。

「角色版本」可匯出與匯入部署用 ZIP。目的主機仍須安裝 FeatherTalk 與共用音訊權重。若需續訓，請保留原主機上的訓練紀錄與檢查點。

## 依賴

`pyproject.toml` 宣告本層自己的第三方依賴與 extra（`musetalk`、`tensorrt`），根專案以 path 依賴引用並共用根目錄的 `uv.lock`。本層 import `nova_core.utils`（日誌、路徑），但不宣告 `nova-core`，避免與核心對各層 adapter 的依賴形成循環。

## 測試

```bash
uv run --no-sync pytest avatar
```

`avatar/tests/` 放不需要核心的測試（安全載入、嘴型連續性、MuseTalk 前處理）。需要核心設定或伺服器的測試（人物匯入、場景背景、媒體柵欄、嘴型畫質、即時渲染）在 [`core/tests/`](../core/README.md)。

## 腳本

`avatar/scripts/`：

| 腳本 | 用途 |
|---|---|
| `download_musetalk_weights.sh` | 下載 MuseTalk 權重並驗證，加 `--anime-face` 則只處理選用的動漫臉偵測器（清單與雜湊在 `avatar/scripts/musetalk_weights.py`） |
| `post_musetalk_install.sh` | 安裝 MuseTalk 之後修補專案 venv 的 mmdet 版本檢查 |
| `setup-tensorrt.sh`、`build-musetalk-tensorrt.py`、`verify-musetalk-tensorrt.py` | 建置與驗證 TensorRT 引擎 |
| `benchmark-compositor.py` | 綠幕合成的效能比較 |

## 效能與 TensorRT

預設使用素材原解析度與完整 VAE；TensorRT 與輸出縮圖由部署者另行選用。TensorRT 只加速 MuseTalk 的 UNet／VAE 模型階段，不會直接加速 STT、LLM、TTS、合成、編碼或網路。

### 啟動預熱

`app.prewarm: true`（預設）在服務開放前完成預熱：Edge TTS 連線與 MP3→PCM 解碼（與模型載入重疊）、本機 llama.cpp 以實際角色 Prompt 短生成、STT 以一秒靜音實際推理、VAD 載入與試跑，以及 MuseTalk 的 Whisper 特徵抽取與首批 `min(batch_size, 4)`／穩態 batch 的 UNet＋完整 VAE。預熱輸出不進入會話、字幕或對話歷史；外部 LLM provider 不做 Prompt 預熱。

- Edge 預熱最多兩次、共用一個總期限；握手被拒時切換 endpoint，HTTP 429 時退避再試。
- 預熱失敗只記錄警告，正式回覆保留原有恢復流程；STT 預熱失敗會在下一次會話準備時重試。
- `/health` 的 `prewarm` 分別回報 Avatar、Edge、本機 LLM 與語音輸入是否成功；`null` 表示未選用或已關閉。
- 只對目前程序切換（不改寫管理者儲存的設定）：

  ```bash
  NOVA_AVATAR_PREWARM_ENABLED=0 uv run python -m nova_core.server.app
  NOVA_AVATAR_PREWARM_ENABLED=1 uv run python -m nova_core.server.app
  ```

在 RTX 4090 的冷啟動 A/B（每組僅兩次，非 P95 或 50 輪 soak 驗收）中，開啟預熱讓首輪首音約減半，但程序啟動至 ready 多約 4.6–4.8 秒，WebRTC 連線至 listening 少約 3.9–4.4 秒。首音改善必須連同增加的啟動成本一起看；預熱不能取代嘴型上下文與播放時序的同步修正，也不能以加長音訊緩衝代替。

### 可選輸出尺寸

```yaml
video:
  max_height: 1280
```

這會讓 1080×1920 角色輸出為 720×1280；`0` 保持素材尺寸。只縮小、不放大、不拉伸；嘴型貼回與轉場使用原始座標，之後才縮圖、合成與編碼。它減少輸出像素也降低畫面解析度，不會加速 UNet／VAE，也不會提高模型產生的嘴部細節。

### TensorRT 安裝與驗證

需要 NVIDIA CUDA GPU，並先完成 MuseTalk 環境與權重。套件固定為 `tensorrt-cu12==10.16.1.11` 與 `onnx==1.17.0`，沿用現有 Torch／cu124，不安裝 CUDA 13 變體；安裝只動專案 `.venv`，無須系統 TensorRT 或 root 權限。CUDA 12 套件選擇與 driver 需求見 NVIDIA 的 [Python 安裝文件](https://docs.nvidia.com/deeplearning/tensorrt/10.x.x/installing-tensorrt/install-pip.html)與[先決條件](https://docs.nvidia.com/deeplearning/tensorrt/10.x.x/installing-tensorrt/prerequisites.html)。

```bash
bash avatar/scripts/setup-tensorrt.sh
uv run python avatar/scripts/verify-musetalk-tensorrt.py
```

`setup-tensorrt.sh` 依序：

1. 以 `uv sync --inexact --extra vad --extra musetalk --extra tensorrt` 安裝固定依賴，保留手動編譯的 mmcv 與已安裝的辨識引擎。
2. 檢查 CUDA、TensorRT import 與 Builder。
3. 匯出目前權重的 UNet／完整 VAE（不引入近似解碼器），建立 batch 1–8 的動態 FP16 引擎。
4. 在 batch 1、4、8 各暖機五次、交替量測 PyTorch／TensorRT 各二十次；UNet 相對 L2 誤差須 ≤2%、VAE 樣本 PSNR 須 ≥35 dB，回退即失敗。
5. 只有目前設定的 batch 已量得加速、且引擎 SHA-256 與驗證結果相符時，才更新本機 `config/runtime_overrides.yaml`；保留其他設定，原檔備份在引擎目錄，備份與覆蓋檔權限皆為 600。

`verify-musetalk-tensorrt.py` 經正式 `prepare_avatar_model` 載入兩個引擎，用目前角色的 latent 與實際 Whisper 特徵比較 UNet＋VAE＋CPU 像素交付，並檢查畫面 PSNR ≥35 dB、無執行回退。輸入為固定合成音訊，不需要麥克風、外部 TTS 或 LLM。

產物都在未納入 Git 的 `.local/tensorrt/musetalk/`：

| 產物 | 用途 |
| --- | --- |
| `unet-fp16.engine`、`vae-fp16.engine` | 正式推論引擎 |
| `comparison.json` | 各元件數值誤差、速度與環境版本 |
| `avatar-verification.json` | 正式載入與角色合併推論驗證 |
| `avatar-batch*-comparison.png` | 左 PyTorch、右 TensorRT 的臉部對照，只供離線檢查 |
| `*.onnx` | 建置中介模型，引擎完成後可移除 |

- 重驗不重建：`bash avatar/scripts/setup-tensorrt.sh --verify-only`，再跑 `verify-musetalk-tensorrt.py`。
- 預設最大 batch 為 8；`model.batch_size` 更大時需重建，例如 `bash avatar/scripts/setup-tensorrt.sh --batch-size 16`。其他選項見 `uv run python avatar/scripts/build-musetalk-tensorrt.py --help`。
- 以一般的 `scripts/start-all.sh`／`scripts/start-backend.sh` 啟動即套用，不需臨時 `--with` 環境。日誌中的 `Using optional TensorRT` 只表示引擎載入成功；仍應跑驗證，確認執行時沒有 `using original` 回退警告。
- 更換 GPU、模型權重或 TensorRT 版本後必須重建與重測；引擎不可跨機搬用（例如 Jetson Orin 引擎不能用在 RTX 4090）。
- adapter 保留原 PyTorch 模型供載入／執行失敗時回退，因此額外占用顯存，需與本機 LLM 共跑確認容量。RTX 4090 24 GB 同時載入兩個引擎與一個 9B 等級的本機 LLM 時，總顯存約 18.4 GB（含桌面等既有程序）；目前預設的 Gemma 4 E2B 較小，此數字需重新量測。
- 同一台 RTX 4090 上，batch 8 的 UNet＋完整 VAE＋CPU 像素交付約加速 2.5×（模型階段時間降低約 60%，輸出 PSNR 約 57 dB）；這不是整體 WebRTC FPS、首音延遲或 LLM 加速倍率。引擎與數值檢查也不能取代實際角色動態與 A/V 播放驗收。

回復 PyTorch：在 `config/runtime_overrides.yaml` 把兩個路徑設為空字串並重啟後端；控制台儲存其他設定時會保留這些部署欄位。

```yaml
model:
  musetalk:
    unet_engine_path: ""
    vae_engine_path: ""
```

更新已啟用 TensorRT 的環境（未使用 TensorRT 時略過該 extra；不要對此環境執行 `uv run --exact`，否則會移除手動安裝的 OpenMMLab 套件）：

```bash
uv sync --inexact --group dev --extra vad --extra musetalk --extra tensorrt
```

### 量測工具

| 指令 | 量測內容 |
| --- | --- |
| `uv run python avatar/scripts/benchmark-compositor.py --output logs/x86-compositor.json` | CPU 綠幕合成微基準：交替量測目前實作與固定 Git 基準，並檢查輸出像素一致；`--baseline-ref` 會載入該版本的程式，只能給部署者信任的本機版本 |
| `uv run python scripts/benchmark-prewarm.py --client-role stage --output <報告.json>` | 預熱開／關冷啟動 A/B；要求後端與所選 llama-server 都尚未啟動，工具只啟停自己建立的程序，報告只存純量 |
| `uv run python scripts/run_voice_soak.py --client-role stage --turns 6 ...` | 實際 WebRTC／STT／LLM／TTS 會話；`--client-role` 可選 `stage`、`console`，少於 50 輪的報告會把完整 soak gate 標為未通過 |
| `uv run python scripts/measure_first_audio.py` | 首音延遲（舞台身分、真實 WebRTC，需先關閉舞台頁），列出感知首音、首音與伺服器接受 Prompt 起算等起點及各段時間 |

目標機 A/B 應固定角色、解析度、背景、模型、聲音與問題集，分別記錄首音延遲 P50／P95、PCM 完整性與釋放間隔、嘴型配對／凍結、CPU／GPU 負載與顯存。合成或模型的微基準加速不能直接當成整體 FPS 或首音改善倍率；收音、辨識、生成與播放的重疊時間也不能相加。這些工具不涵蓋瀏覽器喇叭播放與人物口型的人工視聽驗收。
