<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# ADR-0027: MuseTalk 可切換權重、每權重 TRT 快取、動漫臉偵測器隔離與移除預錄呈現

- **Status**: accepted
- **Date**: 2026-12-28

在 Jetson AGX Orin 上，隨著 FP16 TensorRT UNet 與 FP16 TensorRT TAESD 已將即時 MuseTalk 推論壓至遠低於 25 FPS 預算（[ADR-0026](0026-musetalk-trt-taesd-and-on-demand-vae.md)），本專案正式停用並移除預錄呈現（[ADR-0016](0016-separate-prerecorded-presentation-and-asset-production.md)），改以即時 MuseTalk 作為唯一呈現路徑，同時導入可切換 **MuseTalk 權重**、每權重本機 TensorRT UNet 快取、嚴格隔離的選用動漫**臉部偵測器**，以及連線中延遲套用設定（deferred settings）。

## Decisions

### 1. 可切換 MuseTalk 權重與回收桶

- 自訂 UNet 權重存放於 `models/musetalk/weights/<id>/`，與隨安裝提供的原始權重（`weights_id == ""`）共用同一份人物素材與推理引擎。
- 控制台支援列出、切換、上傳（`config` ≤ 1 MiB、`unet` ≤ 8 GiB，須通過架構與容量上限檢查）、移至回收桶（`.deleted/`）、還原與永久刪除。
- 原始權重（`""`）、目前啟用中或排隊待套用（pending）的權重禁止刪除（回傳 HTTP `409`）。

### 2. 本機每權重 TensorRT UNet 引擎快取（保留 ADR-0026 最佳化）

- 啟用自訂權重（`weights_id != ""`）時，**必須略過**原始 `unet_engine_path`（其內烘入原始官方權重），改為先檢查本機快取 `.local/jetson/weights/<id>/musetalk-unet-fp16.engine`：
  - 若存在：載入該 TRT UNet 引擎，並將 `fallback_loader` 指向該自訂權重對應的 PyTorch FP16 UNet。
  - 若不存在：直接載入該自訂權重的 PyTorch FP16 UNet。
- 解碼器回退鏈一律維持 [ADR-0026](0026-musetalk-trt-taesd-and-on-demand-vae.md) 契約：`tiny_vae_engine_path`（TRT TAESD FP16）→ `tiny_vae_path`（PyTorch TAESD）→ SD-VAE。
- `scripts/ops/build_musetalk_tensorrt.py` 支援 `--weights <id>`，將對應權重的 FP16 TRT UNet 建置至 `.local/jetson/weights/<id>/musetalk-unet-fp16.engine`。
- 永久刪除回收桶內的權重時，一併刪除 `.local/jetson/weights/<id>/`。

### 3. 選用動漫臉偵測器（`deepghs/anime_face_detection`）嚴格隔離

- 管理者製作 MuseTalk 人物素材時可選擇 `s3fd`（預設）或 `anime`；選擇會寫入該人物素材的 `avator_info.json`，要更換必須重新製作。
- 動漫臉模型固定為 `deepghs/anime_face_detection` 之 `face_detect_v1.4_s/model.onnx`，revision `784dc4c0bb692351ddcdbe6131a050b17d3025d5`，SHA-256 `403b5bc93b6ff789b7d183418df4a1364049bac00c24acd927604a7ff6891483`。
- 僅透過明確指定 `bash scripts/ops/download_musetalk_weights.sh --anime-face` 下載，不隨安裝附帶。
- 排除於商業審查設定檔 `config/config_commercial.yaml` 之外，並於 [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md) 標記為 `License status: unconfirmed`（商業交付前須完成授權確認）。

### 4. 延遲套用設定（Deferred Settings）

- 新增 `src/server/deferred_settings.py`，以 `config/pending_settings.json` 持久化待套用變更（由 `.gitignore` 既有 `config/*.json` 規則排除於 Git 外）。
- 以下 5 個資源端點加上 `@defer_when_connected`：`MuseTalk 權重`、`數位人引擎`、`對話模型`、`收音設定`、`語音辨識`。
- 仍有活躍 WebRTC 會話（`state.avatar_streams`）時，變更會先寫入待套用清單並回傳 HTTP `202`（含 `pending: true`、`pending_settings` 與 `data`），於最後一條 WebRTC 連線斷開或後端重新啟動時自動套用。
- `GET /api/settings` 公開 `pending_settings`，控制台設定面板顯示待套用提示橫幅，且阻擋刪除處於待套用狀態的權重。

### 5. 完整移除預錄呈現

- 移除預錄呈現前後端模組、路由、面板、播放器、測試與操作文件 `docs/prerecorded-avatars.md`，並將 [ADR-0016](0016-separate-prerecorded-presentation-and-asset-production.md) 狀態標記為 `retired`。
- 商業審查設定檔 `config/config_commercial.yaml` 與 `scripts/ops/check-integration.py` 改以即時 MuseTalk（原始權重 `weights: ""`、不使用動漫臉偵測器）作為審查基線。
- `src/config/loader.py` 靜默忽略舊設定遺留的 `model.presentation_modes` 欄位以維持升級相容。
- 後端啟動時自動清理遺留的 `data/avatars/*/prerecorded/` 真實目錄，略過 symlink 與 `.deleted/`。

## Considered Options

- **保留預錄呈現與即時 MuseTalk 雙軌維護**：雙軌帶來播放器、時鐘同步軌、離線錄製與設定切換的額外複雜度；在 ADR-0026 已證明 Orin 即時推論遠低於 40 ms/幀預算後，維持預錄雙軌的收益已不足以抵銷維護成本。
- **切換自訂權重時沿用原始 `unet_engine_path`**：該 TensorRT 引擎已烘入原始官方權重參數，沿用會導致切換失效、輸出錯誤嘴型，因此自訂權重必須依 ID 使用專屬引擎快取或回退至對應 PyTorch FP16 UNet。
- **在一般安裝流程自動下載 `deepghs/anime_face_detection`**：該模型卡標示 MIT 但檔案外觀類似 Ultralytics YOLO 匯出（AGPL-3.0 疑慮未釐清），故採嚴格 opt-in 下載並排除於商業審查設定檔。
- **WebRTC 連線中立即熱重載資源**：即時中斷重載會造成正在通話的訪客或管理者斷線與資源競爭，因此改由 `deferred_settings.py` 持久化並延後至無活躍連線或重啟時套用。

## Consequences

- 即時 MuseTalk 成為單一呈現路徑，程式碼、測試與文件不再維護預錄播放器與離線說話素材製作流程。
- 使用自訂 MuseTalk 權重時，首次若尚未建置對應 `.local/jetson/weights/<id>/musetalk-unet-fp16.engine`，會以該權重的 PyTorch FP16 UNet 運行；執行 `build_musetalk_tensorrt.py --weights <id>` 後即可取得 TensorRT 加速。
- 動漫臉偵測器在模型未下載時會停用並說明原因；商業部署前不得在未確認授權下啟用。
- 舊部署升級時遺留的 `model.presentation_modes` 與真實 `data/avatars/*/prerecorded/` 目錄可平滑處理而不中斷啟動。
