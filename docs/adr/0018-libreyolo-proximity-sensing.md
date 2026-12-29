<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# ADR 0018: 採用內建 MIT 授權 LibreYOLO GTR 進行人物靠近與公尺深度偵測

- **日期**: 2026-12-10
- **相關模組**: `src/vision/gtr/`, `src/vision/proximity.py`, `scripts/workers/yolo_proximity_worker.py`

## 背景與問題

人物靠近自動打招呼功能原先規劃透過隔離 `.venv-yolo` 虛擬環境與 `scripts/docker/setup-yolo.sh` 執行外部 `ultralytics`（`yolo26n-seg.pt` + `yolo26n-depth.pt`）。但 `ultralytics` 採用 **AGPL-3.0** 授權，與本專案根授權 Apache-2.0 及商業部署目標衝突，且必須額外維護 `.venv-yolo` 隔離環境，大幅增加 Jetson 部署複雜度。

## 決策

改為將 MIT 授權的 **LibreYOLO** 中僅與 GTR（Gated Token Recurrence）實例分割與單目深度推論相關的最小子集直接分類內建至專案 [`src/vision/gtr/`](../../src/vision/gtr/)，完全移除 `ultralytics` 與 `.venv-yolo`：

1. **全 MIT 授權組合**：
   - 人物實例分割：`LibreGTRs-seg.pt`（COCO class 0 `person`，640×640）
   - 單目公尺深度：`LibreGTRs-depth.pt`（640×640，僅在偵測到人物時才執行深度推論）
2. **Inverse-Depth 公尺還原契約**：
   - `LibreGTRDepthModel` 原始訓練目標為公尺深度（metres），LibreYOLO 依統一深度介面將輸出轉換為相對逆深度（`1 / depth`）。
   - [`src/vision/gtr/runtime.py`](../../src/vision/gtr/runtime.py) 的 `postprocess_depth_meters` 將其透過 `1.0 / np.clip(inv_depth, 1e-4, None)` 還原回公尺，再針對每個 `person` 遮罩取有限正值像素的中位數作為距離估測。
3. **保留子行程 Worker 隔離**：
   - 雖然已使用主環境 Python（`sys.executable`），仍保留獨立子行程 [`yolo_proximity_worker.py`](../../scripts/workers/yolo_proximity_worker.py) 執行 OpenCV 攝影機擷取與 GPU 推論，避免 USB 攝影機異常或重連影響主 WebRTC / MuseTalk 服務。
4. **效能最佳化（Chunked GLA + 最新幀排空）**：
   - [`src/vision/gtr/attention.py`](../../src/vision/gtr/attention.py) 在未安裝 `fla` 時改用純 PyTorch 向量化 `chunked_gla(chunk_size=64)`，將 640×640 12 層線性注意力從 1,600 步逐 token 迴圈降至 25 個 chunk 並行計算（數值誤差 `< 1e-5`，加速約 10 倍）。
   - `yolo_proximity_worker.py` 透過 `_LatestFrameReader` 背景執行緒與 `CAP_PROP_BUFFERSIZE=1` 持續排空攝影機舊影格，消除 V4L2 ring buffer 堆積造成的 1–2 秒畫面延遲，並將控制台預覽輪詢縮短為 `200 ms`。

## 權衡與影響

- **優點**：程式碼與權重均為 MIT（含上游保留的 Apache-2.0 元件），無 AGPL-3.0 風險；主環境直接可用，不需額外建置 `.venv-yolo`（原 Docker 部署層已於 2026-12-14 停用，見 [ADR-0024](0024-jetson-docker-deployment.md)）。
- **代價**：需在專案內維護 `src/vision/gtr/`（約 16 個精簡推論模組）並於 [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md) 保留 LibreYOLO、GTR 與相關 Apache-2.0 上游元件歸屬聲明；`LibreGTRs-depth` 公尺估測精度受單目深度模型與攝影機視角特性影響，必要時可在控制台調整 `trigger_distance_m` 與 `leave_distance_m`。
