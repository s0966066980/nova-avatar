<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 允許具備伺服器端憑證隔離與免費額度護欄之 opt-in 雲端 TTS 引擎

本決策取代 [ADR-0006](0006-support-only-keyless-speech-engines.md)（`supersedes ADR-0006`）。

系統仍維持**預設／離線免憑證基線**（`Matcha` 本機語音合成、`faster-whisper` 本機語音轉文字與 `Silero VAD`），在開箱或離線部署時不依賴任何外部 API 金鑰或雲端訂閱。在此前提下，允許將 **Google Cloud Text-to-Speech (TTS)** 納入可選（opt-in）的即時對話語音引擎支援目錄，並強制遵守以下邊界：

1. **伺服器端憑證隔離**：Service Account JSON 檔案路徑僅能由伺服器端環境變數（`NOVA_GOOGLE_TTS_CREDENTIALS`、`GOOGLE_APPLICATION_CREDENTIALS`）或未進版控之伺服器設定檔（`config/google_tts.env`，拒絕 symlink）讀取；絕不經由瀏覽器輸入、回傳或保存於 `config/runtime_overrides.yaml`，且不寫入日誌或狀態端點。
2. **本機雲端語音額度護欄**：由本機持久化帳本依聲線模型階級追蹤當月已用字元數（依 US Pacific 每月 1 日歸零），於接近免費額度上限時提前預警，並在觸及保留安全餘量上限前依模型階級硬性停用；僅當管理者明確開啟當月超額許可時才允許突破免費上限，且跨月重置時自動恢復禁用。
3. **執行期對話限定與商用責任**：僅導入於即時對話執行期 TTS（含控制台試聽與舞台歡迎詞），不接入離線蒸餾訓練教師聲線。若用於對外商業部署，營運主體須自行使用合法簽約之 Google Cloud 專案與帳單帳戶；`Edge TTS` 仍維持嚴禁商用之限制。

## Revision (2026-12-07)

移除本機「雲端語音額度護欄」（`src/tts/google_quota.py`）、BigQuery 帳單對帳（`src/tts/google_billing.py`）與控制台額度設定卡片／警戒橫幅；Google Cloud TTS 仍維持 opt-in 支援與**伺服器端憑證隔離**（`config/google_tts.env` / 環境變數），計費與用量上限改由部署端直接於 Google Cloud Console 控管。

另註：上文原提及的 `Matcha` 並未內建於本分支；目前本機離線 TTS 引擎為 `MeloTTS` 與 `NVIDIA MagpieTTS`（見 [ADR-0025](0025-neural-tts-magpie.md)）。

## Considered Options

- **維持全面禁止任何需憑證雲端 TTS（沿用 ADR-0006）**：無法在需要雙語高自然度即時語音且本機 GPU／音質尚不敷需求時提供具商用授權路徑的官方雲端選項。
- **允許無額度護欄或可由前端傳入憑證的雲端 TTS**：容易在測試或誤設時產生未預期的 GCP 帳單計費，並擴大秘密外洩風險。
