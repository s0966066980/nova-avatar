<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 導入 NVIDIA MagpieTTS Multilingual 357M 本機神經語音

在保留既有 `MeloTTS`、`Edge TTS`、`Google Cloud TTS` 與四語系架構（`zh-TW`、`en-US`、`ja-JP`、`ko-KR`，見 [ADR-0017](0017-session-owned-stage-language.md)）的前提下，將 **NVIDIA MagpieTTS Multilingual 357M**（`NVIDIA/NeMo-Speech.cpp` C ABI）納入本機高品質超低延遲神經語音選項，並強制遵守以下架構與營運邊界：

1. **獨立四語系引擎註冊**：將 `magpietts` 註冊為獨立四語系 TTS 引擎（主引擎可選 `edgetts` / `googletts` / `melotts` / `magpietts`），維持既有四個**舞台語系**。
2. **語系語音覆寫與不靜默降級**：後端 `LocaleRoutingTTS`（`src/tts/router.py`）保留以四語系引擎混搭覆寫特定舞台語系的能力（`config.tts.locale_overrides`）；切換前須由後端完成環境與權重就緒驗證，執行期異常依既有失敗契約收尾，不靜默換成其他引擎或聲線。
3. **子行程隔離、開機背景預熱與尾段底噪抑制**：MagpieTTS 透過主環境啟動獨立常駐子行程 [`scripts/workers/magpietts_worker.py`](../../scripts/workers/magpietts_worker.py)，經由 `libnemo_speech_tts.so` C ABI 串流合成（避免 C++ 輸出污染 IPC，於 OS 層將 FD-1 stdout 重導向至 stderr）。伺服器啟動完成後對已啟用的 `magpietts` 執行非阻塞背景預熱，切換引擎或停用時立即卸載並釋放 CUDA 快取。NanoCodec 尾段殘留底噪（`0.0002–0.015`）高於 `1e-4` 會使 MuseTalk 延遲閉口，因此專屬傳入 `MAGPIETTS_ACTIVITY_THRESHOLD = 0.004`、`MAGPIETTS_TRAILING_PAUSE_SECONDS = 0.04` 與 `MAGPIETTS_TRAILING_FADE_SECONDS = 0.02`。
4. **維持 `BaseTTS` 片段契約**：統一接收**可播回覆片段**、輸出 16 kHz / 20 ms PCM 幀至 `TurnPCMEmitter`、遵守**片段播放柵欄**與 `flush_talk` **輪次隔離**。

## Considered Options

- **保留 `resemble-ai/chatterbox`（`multilingual` V3 / `turbo`）與自訂參考聲線**：於 2026-12-23 完整移除。雖具備零樣本聲音複製，但需維護獨立 `8.2 GB` `.venv-neural-tts`、約 `10.2 GB` 權重與 TensorRT 快取（合計約 `18.4 GB` 磁碟空間），暖機合成延遲（`RTF 0.520–0.570`）較 MagpieTTS 慢約 `5×` 且欠缺增量 KV 串流。移除後自訂參考聲線（`voice_store.py`／`/api/settings/tts/voices*`）變成零消費者功能，一併完整移除。
- **保留 `OpenFormosa/BlueMagpie-TTS`**：已於 2026-12-22 完整移除（載入時間過長、依賴鏈龐大且跨片段易產生聲線飄移）。
- **導入 `microsoft/VibeVoice`**：`VibeVoice-Realtime-0.5B` 僅正式支援英文，`1.5B` / `7B` 缺日／韓四語系且顯存需求高（~7–19 GB）。
- **導入 `hexgrad/Kokoro-82M`**：`v1.0` 缺乏韓文 `ko-KR`、`v1.1-zh` 僅中英雙語且為普通話語料，前端依賴 GPL-3.0 `espeak-ng`。

## 實機驗證基準（Jetson AGX Orin `aarch64`，2026-12-22）

已於本機完成 **NVIDIA `magpie_tts_multilingual_357m`（`v2607`，`q8_0` GGUF `332 MB` + `NanoCodec` `f16` GGUF `75.2 MiB`）** 源碼編譯（`cuda-tts` preset + `-DCMAKE_CUDA_ARCHITECTURES=87 -DNEMO_SPEECH_TTS_WITH_ZH=ON -DNEMO_SPEECH_TTS_WITH_JA=ON`）與整合：

- **`nemo-speech bench tts -n 3`（voice `Aria`，22.05 kHz，Peak RSS `1731.4 MB`）**：
  - `cuda:0`（CUDA Graph 串流）：載入 `683–724 ms`；`zh-TW` TTFA **`60.3 ms`** / 總耗時 **`501.6 ms`**（**RTF `0.104` / `9.63×` 即時**）；`en-US` TTFA `55.3 ms`（RTF `0.110`）；`ja-JP` TTFA `48.6 ms`（RTF `0.104`）；`ko-KR` TTFA `53.2 ms`（RTF `0.118`）。
  - `cpu`（Pure CPU）：載入 `429–434 ms`；四語系皆維持 **`1.02×–1.14×` 即時（RTF `0.880–0.977`）**。
- 透過 [`scripts/ops/setup-magpie-tts.sh`](../../scripts/ops/setup-magpie-tts.sh)、[`scripts/workers/magpietts_worker.py`](../../scripts/workers/magpietts_worker.py) 與 [`src/tts/engines/magpie.py`](../../src/tts/engines/magpie.py) 完成全套整合，並透過 `TurnPCMEmitter` 尾段靜音淡出將末幀峰值抑制至 `0.0`。
