<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 各場舞台對話獨立擁有語系，控制台保存新對話預設

不同舞台需要同時使用中文或英文，因此舞台語系由各場對話獨立擁有，一次同步舞台介面、語音辨識、回覆文字及回覆語音；控制台保存新對話預設及中英文各自的預設聲音。舞台切換語系立即停止目前回答，依既有提交契約保留已播回覆、已顯示看板及先前對話，不翻譯舊內容，也不改變其他場對話。

此決策補充 [ADR 0015](0015-console-owned-assistant-profile.md)：助手身分與 Prompt 仍由控制台集中管理，但舞台目前使用的語系不能只由服務共用的 `assistant_profile.output_locale` 決定。直接重用現有全域 profile 或語音設定套用流程，會清空其他場對話或要求全部斷線，無法滿足已確認的隔離與即時切換需求。

此決策已於 2026-10-27 實作。控制台可選自己的對話或某個已連線舞台操作，新對話預設另外保存；切換失敗維持原語系，同頁斷線重連沿用所選語系，新 session 導致記憶清空時明確提示。即時收音使用各場獨立的 Silero 模型，避免跨場 RNN 狀態污染與並行推論崩潰。完整行為與驗收案例見[功能規格](../../.scratch/stage-language/spec.md)。

## 2026-12-09 修訂：擴充為中英日韓四語系

自 2026-12-09 起，**舞台語系**由原本的繁體中文（`zh-TW`）與英文（`en-US`）雙語擴充為四種標準語系，並以 `src/config/locale.py` 作為前後端一致的語系註冊表單一真實來源：

- `zh-TW`（繁體中文）
- `en-US`（English）
- `ja-JP`（日本語）
- `ko-KR`（한국어）

本次擴充維持既有「各場對話獨立擁有語系、控制台保存新對話預設與各語系預設聲音」之架構邊界，並同步涵蓋以下行為：

1. **TTS 雙引擎四語系自動切換**：`edgetts` 與 `googletts` 依當前**舞台語系**自動選用對應預設聲線；`ConversationConfig` 與 `runtime_overrides.yaml` 持久化保存 `voice_zh_tw`、`voice_en_us`、`voice_ja_jp`、`voice_ko_kr`，同時補齊 Edge TTS 與 Google Cloud TTS 之日／韓精選與備援聲線清單。
2. **Whisper STT 目標語言同步**：切換**舞台語系**時同步設定 `faster-whisper` 目標語言（`zh` / `en` / `ja` / `ko`），提升四語短句辨識率。
3. **LLM、知識庫與舞台 UI 四語支援**：依當前**舞台語系**注入語言指令、首句短句限制、看板標題、格式恢復語句、看板口語護欄與**嚴格依據拒答模式**預設話術（即使檢索到中文知識庫文件仍以舞台語系作答，管理者自訂**舞台歡迎詞**維持原樣輸出）；`web/stage.html`、`web/src/stageLocale.js` 與控制台 `SettingsPanel.vue` 以資料驅動清單完整支援四語選擇與試聽。
