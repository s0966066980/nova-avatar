<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# ADR-0026: MuseTalk TensorRT TAESD 與按需卸載閒置 PyTorch 權重

- **Status**: accepted
- **Date**: 2026-12-22

即時運行期啟用加速引擎時，不再預先載入或常駐閒置的 PyTorch UNet（FP16 約 `1.64 GB`）與 SD-VAE（FP16 約 `160 MB`），並將角色製作期的 SD-VAE 限制為短命 Encoder-only 生命週期（`latents.pt` 編碼完成即卸載）；同時新增獨立的 `tiny_vae_engine_path` 欄位導入 FP16 TensorRT TAESD（輸出 `[0, 1]` FP16 RGB，並在 GPU 端完成 `uint8 BGR` 後處理後才 D2H）。

## Considered Options

- **保留 GPU 常駐 PyTorch 模型作即時回退**：啟動時多讀 `3.2 GB` `unet.pth` 與 SD-VAE，常駐浪費約 `1.8 GB` PyTorch 顯存並拉高開機峰值 RSS 至約 `7.7 GB`，在 Orin 與本機 LLM／神經語音共跑下負擔過重。
- **將原 PyTorch 模型 `.to("cpu")` offload**：Jetson AGX Orin 為 64 GB 統一記憶體架構，CPU 與 GPU 共用同一塊實體記憶體，搬至 CPU 不會真正釋放系統 RAM。
- **複用 `vae_engine_path` 給 TAESD**：原 `vae_engine_path` 契約針對完整 SD-VAE（內含 `1 / 0.18215` unscale）；TAESD 直接接收已縮放 latent（`scaling_factor = 1.0`），混用會導致數值契約錯誤並遺失 TAESD PyTorch 第一順位回退路徑。
- **預設採用 INT8 TAESD**：TAESD 本身僅 `1.22M` 參數（FP16 引擎 `2.61 MB`），FP16 已將單幀推論壓至遠低於 25 FPS（`40 ms/f`）預算，無須預設冒唇齒量化失真風險；建置腳本仍保留選用 `--build-taesd-int8` 實驗對照。
- **把 `clamp/mul/round/uint8/BGR` 全數放進 ONNX**：可再省約 `0.2–0.3 ms/batch`，但在 TensorRT `STRONGLY_TYPED` 下 `Round`/`Cast(UINT8)` 跨版本與後續量化相容風險較高；因此引擎維持純 FP16 `[0, 1]` 輸出，在同一個 private CUDA stream 上以 PyTorch 完成 GPU 端 `uint8 BGR` 轉換，仍保有 4× D2H 傳輸減量。

## Consequences

- **回退階梯改為啟動期回退 + 推論期按需延遲載入（Lazy Reload Fallback）**：
  - Decoder 優先序：`tiny_vae_engine_path`（TRT TAESD FP16）→ `tiny_vae_path`（PyTorch TAESD）→ SD-VAE。
  - UNet 優先序：`unet_engine_path`（TRT UNet FP16）→ PyTorch UNet。
  - 推論中途若加速引擎失敗，先同步並釋放 TensorRT engine/context，再從磁碟按需載入回退模型（短暫停頓一次以維持服務不中斷，平時零冗餘記憶體）。
- **角色製作期 SD-VAE Encoder 短命化**：`builder.py` 與 `genavatar_musetalk.py` 不再借用未持有原生 SD-VAE 的 TAESD wrapper，也不再為匯入角色載入 UNet；載入 SD-VAE 後立即丟棄 `decoder`／`post_quant_conv`（FP16 約 `68.4 MB`），於 `latents.pt` 編碼迴圈結束、進入 `FaceParsing` 前立即 `release()` + `gc.collect()` + `torch.cuda.empty_cache()`。
- **保留離線與驗證契約**：`scripts/ops/check-cuda.py --models` 仍走無引擎完整 SD-VAE 路徑。
- **後續演進**：自訂 **MuseTalk 權重**的每權重 TensorRT UNet 引擎快取（`.local/jetson/weights/<id>/musetalk-unet-fp16.engine`）、選用動漫臉偵測器隔離與預錄呈現移除，見 [ADR-0027](0027-musetalk-weights-trt-cache-and-anime-face-detector.md)。
- **Orin 實測基線（2026-12-22，`musetalk_avatar`，`batch=8`）**：
  - TAESD FP16 引擎 `2.61 MB`（建置 `22.3 s`），解碼 `17.01 ms/batch=8`（`3.34 ms/batch=1`），較 PyTorch TAESD（`55.93 ms`）快 `3.29×`、較 SD-VAE（`580.34 ms`）快 `34.1×`。
  - 端到端 MuseTalk（UNet + Decoder）：`12.96 ms/f`（`77.1 FPS`，`p95 = 13.30 ms/f`，`batch=1 = 33.04 ms`），對 PyTorch TAESD `PSNR = 57.42 dB`、`SSIM = 0.99913`。
  - PyTorch CUDA 配置：`1881.4 MB → 76.3 MB`（減少 **`1805.1 MB`**）；啟動期峰值行程 RSS：`7679.1 MB → 4410.0 MB`（減少 **`3269.1 MB`**）；SD-VAE Encoder-only 釋放後回落至 `0.00 MB`。
