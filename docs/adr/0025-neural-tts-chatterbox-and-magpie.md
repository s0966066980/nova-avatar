<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 採隔離環境與語系語音覆寫導入 Chatterbox 與 NVIDIA MagpieTTS 本機神經語音

在保留既有 `MeloTTS`、`Edge TTS`、`Google Cloud TTS` 與四語系架構（`zh-TW`、`en-US`、`ja-JP`、`ko-KR`，見 [ADR-0017](0017-session-owned-stage-language.md)）的前提下，將 MIT 授權的 `resemble-ai/chatterbox` 與 **NVIDIA MagpieTTS Multilingual 357M**（`NVIDIA/NeMo-Speech.cpp` C ABI）納入本機高品質神經語音選項（先前嘗試之 `BlueMagpie-TTS` 因載入延遲與跨段音色不一致已於 2026-12-22 完整移除），並強制遵守以下架構與營運邊界：

1. **獨立引擎註冊與模型變體範圍**：將 `chatterbox` 與 `magpietts` 註冊為獨立 TTS 引擎：全站四語系主引擎可選 `edgetts` / `googletts` / `melotts` / `chatterbox`（`multilingual` V3）/ `magpietts`（NVIDIA MagpieTTS Multilingual 357M）；單語系低延遲變體 `Chatterbox-Turbo`（`en-US`）維持掛載於對應語系的**語系語音覆寫**槽位。本階段維持既有四個**舞台語系**。
2. **語系語音覆寫與不靜默降級**：全站主引擎僅允許四語系完整引擎（`edgetts` / `googletts` / `melotts` / `chatterbox` / `magpietts`）；單語系變體（`Chatterbox-Turbo` 僅限 `en-US`）只能掛載於對應語系的**語系語音覆寫**槽位。控制台切換前須由後端完成環境與權重就緒驗證；執行期異常依既有失敗契約收尾，不靜默換成其他引擎或聲線。
3. **跨語系自訂參考聲線**：於**管理者驗證邊界**內提供控制台上傳與管理 3–10 秒已授權參考 WAV（存放於 `models/tts/voices/`），由後端統一正規化為 24 kHz 單聲道 PCM16，供 Chatterbox 零樣本複製與跨語系共用；公開舞台端僅下拉選用，不開放訪客上傳。
4. **隔離虛擬環境、開機背景預熱與 Jetson Orin 記憶體退場**：因 MuseTalk 直接安裝於主 `.venv`（鎖定 `torch==2.11.0`、`diffusers==0.30.2`、`transformers==4.46.0`、`numpy<2`），比照 `MeloTTS`（`.venv-melotts`）將 Chatterbox 置於獨立 `.venv-neural-tts` 常駐 worker 子行程，NVIDIA MagpieTTS 亦以獨立子行程透過 `libnemo_speech_tts.so` C ABI 隔離執行。伺服器於數字人與 LLM 啟動完成後，針對目前設定已啟用的 Neural TTS（主引擎或 `locale_overrides`）執行**非阻塞開機背景預熱**；具備 TRT FP16 引擎的變體（`Chatterbox-Multilingual` V3）在 CUDA 上採用輕量部分權重載入以縮短冷啟動並避免記憶體尖峰；切換引擎或停用時立即卸載並釋放 CUDA 快取，且所有 worker 皆於 OS 層將 FD-1 stdout 重導向至 stderr，確保 C++/TensorRT 輸出不污染 JSON-lines/PCM IPC 通道。
5. **維持 `BaseTTS` 片段契約與實機連續性邊界**：所有引擎統一實作於現有 `BaseTTS` 片段契約之下（接收**可播回覆片段**、輸出 16 kHz / 20 ms PCM 幀至 `TurnPCMEmitter`、遵守**片段播放柵欄**與 `flush_talk` **輪次隔離**），並針對 Jetson Orin 與 MuseTalk 共享 GPU 的實機特性維持以下邊界：
   - **`LocaleRoutingTTS` 預取保留**：啟用**語系語音覆寫**時，`LocaleRoutingTTS`（`src/tts/router.py`）必須透過有界預取與 gated sink 預先合成後續片段，不得退化為逐段等待播完才合成的序列迴圈。
   - **Chatterbox 預設單次子句合成**：Chatterbox 句內 token-chunk 串流因 S3Gen Flow 缺乏增量快取而每次重算整段 prefix（$O(N^2)$ 計算量），在與 MuseTalk 並行推理時易發生 WebRTC 緩衝斷糧；因此預設改為單句／子句一次完整 S3Gen 合成並以片段級預取維持**回覆播放連續性**（保留 `NOVA_CHATTERBOX_TOKEN_STREAM=1` 供離線實驗）。
   - **MagpieTTS 尾段底噪抑制與淡出**：NanoCodec 尾段殘留底噪（`0.0002–0.015`）高於 `1e-4` 會使 MuseTalk 延遲觸發閉口收場；`MagpieTTS` 專屬傳入 `MAGPIETTS_ACTIVITY_THRESHOLD = 0.004`、`MAGPIETTS_TRAILING_PAUSE_SECONDS = 0.04` 與 `MAGPIETTS_TRAILING_FADE_SECONDS = 0.02`，於保留句中自然停頓的前提下將最末尾音歸零。

## Considered Options

- **導入 `microsoft/VibeVoice`**：`VibeVoice-Realtime-0.5B` 僅正式支援英文且不保證中文穩定；`VibeVoice-1.5B` / `7B` 雖支援中英文但缺日／韓四語系、顯存需求高（~7–19 GB）且非低延遲對話設計，加上微軟曾調整部分程式碼與權重存取，維護與商用風險較高。
- **導入 `hexgrad/Kokoro-82M`（`v1.0` / `v1.1-zh`）**：雖為 82M 超輕量 Apache-2.0 模型，但 **`v1.0` 官方語音包缺乏韓文 `ko-KR`**、`v1.1-zh` 僅供中英雙語且為中國大陸普通話語料、不支援零樣本自訂參考聲線複製，且前端依賴 **GPL-3.0 授權的 `espeak-ng`**，因此未納入導入。
- **保留 `OpenFormosa/BlueMagpie-TTS`**：雖為繁中語料，但實機測試載入時間過長、依賴鏈龐大（`barbet` / `speechbrain`）且同一句話跨片段容易產生聲線飄移；因已具備表現大幅領先的 **NVIDIA MagpieTTS Multilingual 357M**（~60 ms 首音延遲、繁中免 OpenCC 直出且聲線穩定）與 **Chatterbox Multilingual V3**（自訂參考聲線複製），故已完整移除 BlueMagpie-TTS。
- **直接安裝進主 `.venv`**：將 `chatterbox-tts` 直接裝入根環境會與 MuseTalk 鎖定的 `transformers==4.46.0`、`diffusers==0.30.2` 與 `numpy<2` 產生依賴衝突風險。
- **允許單語系引擎作為全站主引擎**：將 `Chatterbox-Turbo` 設為全域唯一引擎會導致切換至其他**舞台語系**時無法發聲，或被迫靜默退回其他引擎而破壞語音一致性。

## Phase 1 與 V3 升級驗證結果

- **`.venv-neural-tts` 隔離環境（Jetson Orin `aarch64`，`torch==2.11.0+cu130`、`transformers==5.2.0`、`chatterbox-tts==0.1.7`）**：`ChatterboxMultilingualTTS`（23 語）、`ChatterboxTurboTTS`、`resemble-perth==1.1.0` 匯入與 CUDA 推論皆通過驗證（`scripts/ops/setup-neural-tts.sh`）。
- **Chatterbox Multilingual 升級 V3（2026-12-22）**：
  - 將 `Chatterbox-Multilingual` 單一權重從 V2 升級為官方 **V3（`t3_mtl23ls_v3.safetensors`）**並重建 Orin T3 TRT FP16 引擎（`t3_prefill_fp16.engine` `980.6 MB`、`t3_decode_fp16.engine` `983.3 MB`）。
  - 於 `chatterbox_worker.py` `zh` token 前端加入 `OpenCC("t2s")` 字形正規化（僅轉字形不改用詞），`faster-whisper` 轉寫繁體句型達 100% 正確還原。

## Phase 1 / Phase 2 實機整合：`NVIDIA MagpieTTS Multilingual 357M`（2026-12-22）

已於本機 Jetson Orin `aarch64` 完成 **NVIDIA `magpie_tts_multilingual_357m`（`v2607`，`q8_0` GGUF `332 MB` + `NanoCodec` `f16` GGUF `75.2 MiB`）** 源碼編譯（`cuda-tts` preset + `-DCMAKE_CUDA_ARCHITECTURES=87 -DNEMO_SPEECH_TTS_WITH_ZH=ON -DNEMO_SPEECH_TTS_WITH_JA=ON`）與 Phase 2 系統整合：

- **Orin 實機基準數據（`nemo-speech bench tts -n 3`，voice `Aria`，22.05 kHz，Peak RSS `1731.4 MB`）**：
  - `cuda:0`（CUDA Graph 串流）：載入 `683–724 ms`；`zh-TW` TTFA **`60.3 ms`** / 總耗時 **`501.6 ms`**（**RTF `0.104` / `9.63×` 即時**）；`en-US` TTFA `55.3 ms`（RTF `0.110`）；`ja-JP` TTFA `48.6 ms`（RTF `0.104`）；`ko-KR` TTFA `53.2 ms`（RTF `0.118`）。
  - `cpu`（Pure CPU）：載入 `429–434 ms`；四語系皆維持 **`1.02×–1.14×` 即時（RTF `0.880–0.977`）**。
- **`magpietts` 系統整合與 Chatterbox V3 最佳化**：
  - 透過隔離常駐子行程 [`scripts/workers/magpietts_worker.py`](../../scripts/workers/magpietts_worker.py) 與 [`src/tts/engines/magpie.py`](../../src/tts/engines/magpie.py) 完成全套路由、預熱、取消與 Web 控制台整合（含 [`scripts/ops/setup-magpie-tts.sh`](../../scripts/ops/setup-magpie-tts.sh)），並通過 `TurnPCMEmitter` 尾段靜音淡出將末幀峰值抑制至 `0.0`。
  - Chatterbox V3 透過 T3 解碼 CUDA Graph + GPU 原生採樣（[`scripts/workers/chatterbox_trt.py`](../../scripts/workers/chatterbox_trt.py)）與 S3Gen TRT `CFM=6` + 頭尾靜音淡出入（[`scripts/workers/chatterbox_worker.py`](../../scripts/workers/chatterbox_worker.py)），暖機合成達 `RTF 0.520–0.570` 並通過 Whisper 轉寫檢核。
