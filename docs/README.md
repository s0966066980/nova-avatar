<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# Nova Avatar 文件索引（Jetson AGX Orin 版）

這份索引只涵蓋 `jetson-orin` 分支。專案總覽、安裝與啟動請先看根目錄的 [README](../README.md)。

## 先讀這些

| 文件 | 內容 |
| --- | --- |
| [architecture.md](architecture.md) | 系統架構、資料流、對話輪次與原始碼對照 |
| [models.md](models.md) | 使用的模型、本機可切換的模型與各自的授權依據 |
| [jetson-orin.md](jetson-orin.md) | Orin 的本機建置參考、CUDA 驗證、移植修正與驗證結果 |
| [setup-and-tensorrt-guide.md](setup-and-tensorrt-guide.md) | 全專案完整安裝步驟、選用動漫支援、各模組依賴與 TensorRT 建置教學 |
| [https-device-trust.md](https-device-trust.md) | 跨裝置多 SAN HTTPS 憑證產生與 Windows／macOS／iOS／Android 信任匯入 |
| [api-setup-guide.md](api-setup-guide.md) | 各項外部 API（Google Cloud TTS、CWA 氣象、雲端 LLM／嵌入服務）申請、憑證隔離與匯入教學 |
| [../CONTEXT.md](../CONTEXT.md) | 專案詞彙表，文件與程式碼使用的共通語言 |
| [implicit-rules.md](implicit-rules.md) | 散落在程式碼中的隱含工程規則與系統不變量 |

## 功能與操作

| 文件 | 內容 |
| --- | --- |
| [llm-reply-rules.md](llm-reply-rules.md) | 對話模型、助手角色與回覆規則 |
| [conversation-attachments.md](conversation-attachments.md) | 對話附件與舞台文字輸入 |
| [knowledge.md](knowledge.md) | 內嵌 Haystack + Qdrant 本機知識庫與嵌入管理 |

## 效能與診斷

| 文件 | 內容 |
| --- | --- |
| [realtime-avatar.md](realtime-avatar.md) | 數位人即時生成與 TensorRT UNet 診斷 |
| [fixed-read-aloud.md](fixed-read-aloud.md) | 固定文字朗讀與音畫同步 |
| [avatar-performance.md](avatar-performance.md) | 播放效能實驗 |

## 專案狀態與維護

| 文件 | 內容 |
| --- | --- |
| [project-status.md](project-status.md) | 專案基線與歷史驗證結果（基準為 RTX 4090，非 Jetson） |
| [software-stack.md](software-stack.md) | 軟體組合、可選引擎與授權邊界 |
| [commercial-release-checklist.md](commercial-release-checklist.md) | 商用交付前合規與授權檢查清單（內部 POC vs 對外商售阻礙項） |
| [current-project-workflow.md](current-project-workflow.md) | 開新工作項目、驗證與交付流程 |
| [source-attribution-audit.md](source-attribution-audit.md) | 來源標註稽核 |
| [../THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) | 第三方聲明 |
| [agents/](agents/) | 給編碼代理的 issue tracker、triage 標籤與詞彙表使用規則 |

## 架構決策紀錄（ADR）

| 編號 | 決定 |
| --- | --- |
| [0001](adr/0001-push-avatar-speaking-state-over-webrtc.md) | 透過 WebRTC 主動推送數字人發話狀態 |
| [0002](adr/0002-server-side-streaming-silero-vad.md) | 由後端串流 Silero 判定使用者發話邊界 |
| [0003](adr/0003-server-owned-conversation-turns.md) | 由伺服器編排完整對話輪次 |
| [0004](adr/0004-do-not-retain-microphone-audio-by-default.md) | 預設不持久儲存麥克風音訊 |
| [0005](adr/0005-use-faster-whisper-for-stt.md) | 使用 faster-whisper 執行語音轉文字 |
| [0006](adr/0006-support-only-keyless-speech-engines.md) | 只支援不需外部憑證的語音引擎（已被 ADR-0021 取代） |
| [0007](adr/0007-stream-replies-with-turn-isolation-and-audio-clock.md) | 以輪次隔離與音訊主時鐘串流數位人回覆 |
| [0008](adr/0008-use-visual-only-musetalk-mouth-continuity.md) | MuseTalk 段落邊界使用純視覺嘴型連續控制 |
| [0009](adr/0009-bounded-stage-caption-window.md) | 以完整可播回覆片段維持有界舞台字幕窗口 |
| [0010](adr/0010-console-rest-state-follows-turn-commit.md) | 控制台靜態紀錄以輪次提交的已播回覆為準 |
| [0011](adr/0011-separate-spoken-and-displayed-answer-commit.md) | 分開記錄已播語音與已顯示看板項目 |
| [0012](adr/0012-editable-rules-for-single-llm.md) | 以可編輯回覆規則指導單一 LLM |
| [0013](adr/0013-use-ragflow-for-retrieval-only.md) | 以獨立 RAGFlow 服務提供檢索，不接管回答（已被 ADR-0022 取代） |
| [0014](adr/0014-compose-green-screen-avatars-on-server.md) | 在後端合成綠幕數位人與演播場景背景 |
| [0015](adr/0015-console-owned-assistant-profile.md) | 由控制台集中管理助手身分與 Prompt |
| [0016](adr/0016-separate-prerecorded-presentation-and-asset-production.md) | 將預錄呈現與說話素材製作分離（已於 2026-12-28 停用，見 ADR-0027） |
| [0017](adr/0017-session-owned-stage-language.md) | 各場舞台對話獨立擁有語系，控制台保存新對話預設 |
| [0018（靠近偵測）](adr/0018-libreyolo-proximity-sensing.md) | 採用內建 MIT 授權 LibreYOLO GTR 進行人物靠近與公尺深度偵測（歷史重複編號） |
| [0018（對話附件）](adr/0018-session-owned-conversation-attachments.md) | 由各場對話持有分析附件 |
| [0019](adr/0019-single-role-weather-tool-on-jetson.md) | 在 Jetson Orin 以單一角色與兩階段輕量閘門整合中央氣象署氣候工具 |
| [0020](adr/0020-single-active-stage-takeover-and-session-guard.md) | `:8010` 單一入口、單一活躍舞台、跨裝置接管與會話識別保護 |
| [0021](adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md) | 允許具備伺服器端憑證隔離之 opt-in 雲端 TTS 引擎（本地額度護欄與 BigQuery 對帳已於 2026-12-07 移除） |
| [0022](adr/0022-use-embedded-haystack-qdrant-knowledge.md) | 改採內嵌 Haystack + Qdrant 與 CPU llama-server 提供本機知識庫檢索 |
| [0023](adr/0023-allow-credentialed-cloud-llm-via-openai-api.md) | 允許具備伺服器端憑證隔離之 opt-in 雲端 OpenAI 相容對話模型 |
| [0024](adr/0024-jetson-docker-deployment.md) | Jetson AGX Orin 採單一應用容器與生命週期分層之 Docker 部署標準（已於 2026-12-14 停用） |
| [0025](adr/0025-neural-tts-magpie.md) | 導入 NVIDIA MagpieTTS Multilingual 357M 本機神經語音（`NeMo-Speech.cpp` C ABI 串流整合，並已移除 BlueMagpie-TTS 與 Chatterbox） |
| [0026](adr/0026-musetalk-trt-taesd-and-on-demand-vae.md) | MuseTalk TensorRT TAESD 與按需卸載閒置 PyTorch 權重 |
| [0027](adr/0027-musetalk-weights-trt-cache-and-anime-face-detector.md) | MuseTalk 可切換權重、每權重 TRT 快取、動漫臉偵測器隔離與移除預錄呈現 |
| [0028](adr/0028-ai-generated-stage-welcome-and-recommended-prompts.md) | 舞台歡迎詞與訪客推薦提問獨立雙模式 AI 自動生成（已於 2026-12-29 精簡停用，改回極簡靜態表單） |
