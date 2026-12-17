<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 允許具備伺服器端憑證隔離之 opt-in 雲端 OpenAI 相容對話模型

系統仍維持**預設／離線免憑證對話基線**（本機 CUDA `llama-server` 搭配 `Gemma-4-E2B` 或本機 `Ollama`），確保開箱即可離線運作，並滿足 Phase A 商業審查設定檔的無外部 API 依賴要求。在此前提下，允許將具備 **OpenAI 相容 Chat Completions 介面**之雲端模型納入可選（opt-in）對話後端（`provider: openai`），並強制遵守以下邊界：

1. **單一 OpenAI 相容協定介面**：統一透過現有 OpenAI 相容引擎搭配內建預設供應商清單（如 Google Gemini AI Studio、Groq、OpenRouter、Cerebras、Mistral、DeepSeek、OpenAI）與自訂 Base URL 接入，不為各家供應商分別引入專屬 SDK。
2. **伺服器端憑證隔離**：所有雲端 LLM API 金鑰僅能由伺服器端作業系統環境變數或未進版控之伺服器設定檔（`config/llm.env`，拒絕 symlink，優先生效順序：`環境變數 > config/llm.env`）讀取。瀏覽器控制台僅顯示供應商預設選項與金鑰就緒狀態旗標，**絕不**提供 API Key 輸入欄位、**不**將雲端金鑰寫入 `config/runtime_overrides.yaml`，亦不在 API 快照或日誌中輸出任何金鑰片段。
3. **執行期與商用邊界隔離**：切換至雲端模型前須由後端完成連線探測驗證；執行期自動剝除 Ollama 專用請求體欄位且依端點能力支援串流用量回報，並在遭遇上游速率／額度限制（HTTP 429）或憑證異常（HTTP 401/403）時安全中止當輪對話、維持 WebRTC 連線與可切換回本機模型的能力。免費試驗方案（如免信用卡免費層）的資料隱私、速率上限與授權條款須由部署者依實際商用場景自行評估，不影響本機商業基線的合規狀態。

## Considered Options

- **維持執行時設定僅允許本機 `ollama` 與 `llamacpp`**：在需要長上下文理解、高階推理或多模態輔助且本機 GPU 算力受限時，無法直接切換至雲端免費額度或企業託管模型。
- **在控制台提供 API Key 輸入框並保存於 `runtime_overrides.yaml`**：雖能直接從瀏覽器貼上金鑰，但會擴大憑證於瀏覽器狀態與 YAML 覆蓋檔暴露的風險，並打破既有的伺服器端秘密隔離原則。
- **為各家雲端業者維護獨立 SDK 引擎**：增加相依套件體積與多套錯誤／串流維護成本，且不利於自訂代理與相容端點擴充。
