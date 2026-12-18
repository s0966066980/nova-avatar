<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 採隔離環境與語系語音覆寫導入 Chatterbox 與 BlueMagpie-TTS 本機神經語音

在保留既有 `MeloTTS`、`Edge TTS`、`Google Cloud TTS` 與四語系架構（`zh-TW`、`en-US`、`ja-JP`、`ko-KR`，見 [ADR-0017](0017-session-owned-stage-language.md)）的前提下，將 MIT 授權的 `resemble-ai/chatterbox` 與 Apache-2.0 授權的 `OpenFormosa/BlueMagpie-TTS` 納入本機高品質神經語音選項，並強制遵守以下架構與營運邊界：

1. **獨立引擎註冊與模型變體範圍**：將 `chatterbox` 與 `bluemagpie` 註冊為兩個獨立 TTS 引擎，納入四個變體供測試對比：`Chatterbox-Multilingual`（四語系）、`Chatterbox-Turbo`（`en-US` 低延遲）、`BlueMagpie-TTS` V1（`zh-TW` 台灣國語與中英夾雜）與 `BlueMagpie-TTS-v2`（`zh-TW` 比較用）。本階段維持既有四個**舞台語系**，不將臺語擴充為第五語系。
2. **語系語音覆寫與不靜默降級**：全站主引擎僅允許四語系完整引擎（`edgetts` / `googletts` / `melotts` / `chatterbox`）；單語系引擎或變體（`bluemagpie` V1/V2 僅限 `zh-TW`、`Chatterbox-Turbo` 僅限 `en-US`）只能掛載於對應語系的**語系語音覆寫**槽位。控制台切換前須由後端完成環境與權重就緒驗證；執行期異常依既有失敗契約收尾，不靜默換成其他引擎或聲線。
3. **跨引擎共用自訂參考聲線**：於**管理者驗證邊界**內提供控制台上傳與管理 3–10 秒已授權參考 WAV（存放於 `models/tts/voices/`），由後端統一正規化並按需為 BlueMagpie 自動預抽 192 維語者向量，讓同一份**自訂參考聲線**可跨 Chatterbox 與 BlueMagpie 共用；公開舞台端僅下拉選用，不開放訪客上傳。研究示範用之 `hung_yi_lee` 語者向量不列為商業預設聲線。
4. **隔離虛擬環境與 Jetson Orin 記憶體退場**：因 MuseTalk 直接安裝於主 `.venv`（鎖定 `torch==2.11.0`、`diffusers==0.30.2`、`transformers==4.46.0`、`numpy<2`），比照 `MeloTTS`（`.venv-melotts`）改採獨立隔離環境與懶載入常駐 worker 子行程；優先嘗試共用單一 `.venv-neural-tts`，僅於 `aarch64` 套件或 wheel 確實衝突時再拆分。每個 worker 同時僅常駐目前啟用組合所需模型，切換變體或停用時立即卸載並釋放 CUDA 快取。
5. **維持 `BaseTTS` 片段契約**：四個變體統一實作於現有 `BaseTTS` 片段契約之下（接收**可播回覆片段**、輸出 16 kHz / 20 ms PCM 幀至 `TurnPCMEmitter`、遵守**片段播放柵欄**與 `flush_talk` **輪次隔離**），其中 BlueMagpie 於單一片段內利用 `generate_streaming()` 降低**感知首音延遲**。
6. **兩階段推動（先驗收再整合）**：Phase 1 先於 Jetson Orin `aarch64` 執行獨立環境安裝與**模型替換驗收** PoC（量測安裝相容性、記憶體峰值、RTF、首音延遲與音質）；Phase 2 依實測數據決定保留變體並實作完整整合。

## Considered Options

- **導入 `microsoft/VibeVoice`**：`VibeVoice-Realtime-0.5B` 僅正式支援英文且不保證中文穩定；`VibeVoice-1.5B` / `7B` 雖支援中英文但缺日／韓四語系、顯存需求高（~7–19 GB）且非低延遲對話設計，加上微軟曾因防濫用考量調整／下架部分 TTS 程式碼與權重存取，維護與商用風險較高。
- **直接安裝進主 `.venv`**：將 `chatterbox-tts` 或 `BlueMagpie-TTS` 直接裝入根環境會與 MuseTalk 鎖定的 `transformers==4.46.0`、`diffusers==0.30.2` 與 `numpy<2` 產生依賴衝突風險。
- **允許單語系引擎作為全站主引擎**：將 `bluemagpie` 或 `Chatterbox-Turbo` 設為全域唯一引擎會導致切換至其他**舞台語系**時無法發聲，或被迫靜默退回其他引擎而破壞語音一致性。

## Phase 1 實機環境驗證結果（2026-12-18）

已於 Jetson Orin `aarch64`（`Linux 6.8.12-1029-tegra aarch64`，GPU compute capability 8.7，Python `3.11.16`，`uv 0.12.21`）完成單一虛擬環境（`.venv-neural-tts`）依賴解析與匯入驗證（`scripts/ops/setup-neural-tts.sh` 安裝耗時 `17s`，`--split` 保留作雙環境備援）：

- **關鍵共存套件版本**：`torch==2.11.0+cu130`（`torch.cuda.is_available() == True`、`device == "Orin"`）、`torchaudio==2.11.0+cu130`、`numpy==1.26.4`、`transformers==5.2.0`、`diffusers==0.29.0`、`resemble-perth==1.1.0`、`speechbrain==1.1.2`、`barbet==0.1.0`、`chatterbox-tts==0.1.7`（`--no-deps`）與 `bluemagpie-tts==0.1.0`（`--no-deps`，由 Git 安裝，未上 PyPI）。
- **匯入與相依檢查**：`ChatterboxMultilingualTTS`（23 語）、`ChatterboxTurboTTS`、`BlueMagpieModel`、`extract_speaker_centroid`、`perth`、`barbet`、`speechbrain` 皆匯入成功；`uv pip check` 對 `bluemagpie-tts` / `barbet` / `speechbrain` / `transformers==5.2.0` 回報 0 衝突，僅 `chatterbox-tts` 存在 3 項預期之 `--no-deps` 覆寫（改用 `torch==2.11.0+cu130`、`torchaudio==2.11.0+cu130` 並略過示範相依 `gradio==6.8.0`）。
- **Hugging Face 權重存取邊界**：`OpenFormosa/BlueMagpie-TTS-v2` 經 Hugging Face API 驗證為 `gated=auto`，下載權重前須先完成模型授權同意並設定 `HF_TOKEN`。

## Phase 2 實作狀態與待驗證項目

- **已完成系統整合**：`LocaleRoutingTTS`（`src/tts/router.py`）、語系覆寫規則與設定（`src/config/{locale,schema,loader,overrides}.py`）、跨引擎自訂參考聲線儲存與向量預抽（`src/tts/voice_store.py`、`models/tts/voices/`，封鎖保留研究聲線 `hung_yi_lee`）、隔離 worker 與引擎（`scripts/workers/{chatterbox,bluemagpie}_worker.py`、`src/tts/engines/{chatterbox,bluemagpie}.py`），以及控制台設定與試聽 UI 均已實作並通過離線單元與整合測試。
- **待權重與 `HF_TOKEN` 到位後執行**：因未於本次環境下載 ~20+ GB 模型權重且未注入 `HF_TOKEN`，實機 GPU **RTF**（Real-Time Factor）、VRAM/RSS 峰值、首音 chunk 延遲及跨引擎參考聲線試聽基準（`scripts/ops/bench_neural_tts.py --save-wav`）仍待權重與 `HF_TOKEN` 備妥後補測。
