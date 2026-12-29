<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: accepted
---

# 改採內嵌 Haystack + Qdrant 與 CPU llama-server 提供本機知識庫檢索

本決策取代 [ADR-0013](0013-use-ragflow-for-retrieval-only.md)（`supersedes ADR-0013`）。

Nova Avatar 要讓數位人依據管理者匯入的文件回答問題，同時維持單一執行期進程、可控記憶體預算與既有模型、回覆規則、字幕、語音及看板契約。系統不再依賴獨立 Docker Compose 部署的 RAGFlow v0.27.2 與外部容器資料庫（Elasticsearch、MySQL、MinIO、Valkey），改為在後端內嵌 **Haystack（`haystack-ai`）+ Qdrant（`qdrant-haystack`）** 本機磁碟向量儲存，並由後端受控的 `Owned llama-server --embedding` 提供純 CPU 向量嵌入，繼續保持「只提供檢索片段、不接管回答」的邊界。

## 核心設計與 Jetson Orin 資源邊界

1. **內嵌本機向量索引與文件解析**：
   - 知識庫檔案與 Qdrant 本機集合存放於 `data/knowledge/`，不需啟動 Docker daemon 或額外資料庫服務。
   - 透過控制台**知識庫工作台**管理知識庫、上傳 `.txt`／`.md`／`.pdf`（文字層，優先使用 `pypdfium2`、`pypdf` 作為備援，不支援掃描版 OCR）／`.docx`（使用 `python-docx`），單檔上限 20 MB，並支援線上 `.txt`／`.md` 筆記編輯與唯讀 Chunks 預覽。
2. **CPU `Owned llama-server --embedding`（`-ngl 0` 按需啟動）**：
   - 透過 `src/llm/llamacpp.find_llama_server` 解析本機 `llama-server`（例如 `.local/jetson/llama.cpp/build/bin/llama-server`），以 `--embedding` 監聽 loopback（預設 `127.0.0.1:11437`），**強制 `-ngl 0` 純 CPU 推論**，避免搶佔對話 LLM 與 MuseTalk 的 GPU 顯存與計算資源。
   - 採**按需延遲啟動（Lazy Start）**：僅在數位人實際啟用知識庫查詢或管理者開啟知識庫工作台、執行索引／重建／測試檢索時啟動，主程式關閉時同步優雅停止。
   - 嵌入模型 GGUF 權重存放於 `models/knowledge/`（如 `BGE-M3`、`BGE-Small-ZH v1.5`、`Qwen3-Embedding-0.6B`、`Nomic-Embed-Text v1.5` 或管理者本機放置之 GGUF）；更換嵌入模型後須重建受影響知識庫的索引。
3. **設定檔與舊設定遷移**：
   - 知識庫與數位人知識範圍設定改存於 `config/knowledge_settings.yaml`（列入 `.gitignore` 與 `scripts/ops/check-integration.py` 防追蹤檢查），保存逐角色 `enabled`、`dataset_ids`（≤ 8）、`document_ids`（≤ 200）、`strict_grounding`（預設 `True`）、`refusal_message` 及全域 `embedding` 設定。
   - 若僅存在舊版 `config/ragflow_settings.yaml`，首次載入自動遷移 `strict_grounding` 與 `refusal_message`，同時重設 `enabled: false` 並清空舊 RAGFlow UUID。
4. **對話輪次檢索預算與隔離邊界**：
   - 對話輪次檢索等待逾時預算設為 **`2.0` 秒**（可由環境變數 `NOVA_KNOWLEDGE_RETRIEVAL_BUDGET_SECONDS` 覆寫），避免 Jetson Orin CPU 向量化偶爾超過 300 ms 誤觸發拒答；每輪最多取 4 段、每段最多 800 字。
   - 檢索片段僅作為本輪 LLM 上下文與控制台**檢索參考**，不得寫入對話歷史、不得作為已播回覆或看板項目提交，也不得覆寫系統 Prompt 或回覆規則。
5. **保留逐角色 `strict_grounding` 確定性拒答契約**：
   - 保留每位數位人的 `strict_grounding`（預設 `True`）與 `refusal_message`。
   - 當數位人已啟用知識庫且掛載知識庫、`strict_grounding` 為開啟、本輪未勾選**本輪參考附件**且問題不屬於天氣查詢時，若檢索結果為 `empty`（無命中）或 `unavailable`（服務不可用／逾時），系統不得交由一般 LLM 自由生成，須直接透過可播回覆通道輸出 `refusal_message`，並於 `rag_retrieval` 事件附帶 `strict_refusal` 標記。
   - 勾選**本輪參考附件**之提問、天氣查詢，或管理者明確關閉 `strict_grounding` 的數位人維持既有機制。

## Considered Options

- **維持獨立 RAGFlow Docker Compose 服務（沿用 ADR-0013）**：額外容器群（RAGFlow、Elasticsearch、MySQL、MinIO、Valkey）與獨立 Ollama 程序大幅增加 Jetson Orin 記憶體負擔、建置時間與維運複雜度，且不利於控制台一體化管理文件與索引。
- **在同一個 GPU LLM 進程或共用顯存執行嵌入**：在 Jetson Orin 有限顯存下易與對話 LLM（Gemma-4-E2B）及 MuseTalk 爭用 GPU 資源，影響對話首音延遲與播放連續性。
- **改採無 `strict_grounding` 保護的開放式 LLM 兜底**：未命中企業知識庫時模型可能自由編造答案，不符合商用知識庫問答的合規要求。

## Consequences

- 移除 RAGFlow 與 Docker 執行期依賴後，知識庫索引、文件解析、嵌入服務生命週期與對話檢索皆由 Nova Avatar 後端統一擁有，大幅降低 Jetson Orin 常駐記憶體與部署難度。
- `haystack-ai`、`qdrant-haystack`、`pypdf`、`python-docx` 與 `models/knowledge/` 下之嵌入模型權重仍受各自上游授權規範（見 `THIRD_PARTY_NOTICES.md`），對外商用前須審閱實際採用的 GGUF 權重與文件授權。
- CPU 嵌入在初次冷啟動或大量文件索引時仍會佔用主機 CPU 與磁碟 I/O，應透過按需啟動、`-ngl 0` 與 `2.0s` 檢索預算控制其對即時語音對話的影響。
