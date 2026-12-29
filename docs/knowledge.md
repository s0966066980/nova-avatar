<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# 本機知識庫整合（Haystack + Qdrant）

Nova Avatar 使用內嵌的 **Haystack（`haystack-ai`）+ Qdrant（`qdrant-haystack`）** 本機磁碟向量儲存提供知識庫純檢索能力，並由 Nova 現有的 LLM、回覆規則、字幕、語音與看板流程產生及交付回答（見 [ADR-0022](adr/0022-use-embedded-haystack-qdrant-knowledge.md)）。系統不再需要獨立的 Docker Compose 或 RAGFlow 服務。

## 架構與執行邊界

- **本機向量儲存**：知識庫中繼資料、原始文件與 Qdrant 本機磁碟索引存放於 `data/knowledge/`（不進入 Git）。
- **CPU 嵌入服務（`Owned llama-server --embedding`）**：透過 `src/llm/llamacpp.find_llama_server` 解析本機 `llama-server`（例如 `.local/jetson/llama.cpp/build/bin/llama-server`），強制以 **`-ngl 0` 純 CPU 推論**監聽 loopback（預設 `127.0.0.1:11437`），避免搶佔對話 LLM 與 MuseTalk 的 GPU 顯存。
- **按需延遲啟動（Lazy Start）**：嵌入服務只在數位人實際啟用知識庫查詢，或管理者開啟控制台「知識庫工作台」進行索引／測試時啟動，並在 Nova Avatar 後端正常關閉時優雅停止。
- **設定與舊設定遷移**：執行期設定保存於未入版控的 `config/knowledge_settings.yaml`，包含逐角色的 `enabled`、`dataset_ids`（≤ 8）、`document_ids`（≤ 200）、`strict_grounding`（預設 `True`）、`refusal_message` 及全域 `embedding` 設定。若主機僅存舊版 `config/ragflow_settings.yaml`，首次載入會自動遷移 `strict_grounding` 與 `refusal_message`，同時重設 `enabled: false` 並清空舊 RAGFlow UUID。

## 控制台操作：知識庫與工作台

控制台於「**設定 → 知識庫與擴充能力**」同一版面內以子分頁隔開數位人知識範圍與知識庫管理（支援即時切換且不重載頁面）：

1. **數位人知識範圍（子分頁）**：
   - 設定目前數位人是否啟用知識庫、勾選關聯的知識庫與文件範圍。
   - 設定**嚴格依據拒答模式（`strict_grounding`）**與自訂拒答話術（`refusal_message`）。
   - 切換至「知識庫工作台」分頁調整知識庫或文件後，範圍清單會自動同步更新。
2. **知識庫工作台（分頁 2）**：
   - 檢視本機知識庫引擎與嵌入服務（`127.0.0.1:11437`）狀態。
   - 建立、改名、刪除知識庫。
   - 上傳文件（支援 `.txt`、`.md`、`.pdf`、`.docx`，單檔上限 20 MB；`.pdf` 優先使用 `pypdfium2` 抽取文字層，`pypdf` 作為備援，不支援掃描版 OCR；`.docx` 使用 `python-docx`）或線上建立／編輯 `.txt`、`.md` 筆記文件。
   - 檢視唯讀文件切分片段（Chunks）並執行「測試檢索」驗證命中片段與分數。
   - 管理 `models/knowledge/` 中的 GGUF 嵌入模型（下載建議模型、切換啟用模型、重建單一或全部知識庫索引）。

## 嵌入模型與權重管理

嵌入 GGUF 模型檔存放於 `models/knowledge/`（不加入 Git）。系統內建建議清單包含：

| 模型 ID | 維度 | Pooling | 語言與定位 | 上游聲明摘要 |
| --- | --- | --- | --- | --- |
| `bge-m3`（預設） | 1024 | `cls` | 多語（中英混合推薦） | 上游 `BAAI/bge-m3` 模型卡標示 MIT；權重未在本 repo 獨立稽核 |
| `bge-small-zh-v1.5` | 512 | `cls` | 中文輕量快速 | 上游模型卡標示 MIT；權重未在本 repo 獨立稽核 |
| `qwen3-embedding-0.6b` | 1024 | `last` | 多語（中英高品質） | 上游模型卡標示 Apache-2.0；權重未在本 repo 獨立稽核 |
| `nomic-embed-text-v1.5` | 768 | `mean` | 英文為主 | 上游模型卡標示 Apache-2.0；權重未在本 repo 獨立稽核 |

管理者亦可將自備 `.gguf` 嵌入模型放入 `models/knowledge/` 並於工作台啟用。**切換嵌入模型後，須於工作台執行重建索引**，以確保向量維度與既有資料一致。

## 對話輪次檢索與嚴格依據拒答模式

- **檢索預算與片段上限**：對話輪次的檢索等待逾時預算預設為 **`2.0` 秒**（可由環境變數 `NOVA_KNOWLEDGE_RETRIEVAL_BUDGET_SECONDS` 覆寫）；每輪最多取 4 段、每段最多 800 字。檢索結果僅供本輪模型形成回答與控制台**檢索參考**預覽，不寫入對話記憶，也不得覆寫系統 Prompt 或回覆規則。
- **嚴格依據拒答模式（`strict_grounding`）**：預設為開啟（`True`）。當數位人啟用知識庫且已選取知識庫、未勾選**本輪參考附件**且非天氣查詢時，若檢索結果為 `empty`（無命中）或 `unavailable`（服務不可用／逾時），系統直接透過可播回覆通道輸出 `refusal_message`，並在 `rag_retrieval` 事件標記 `strict_refusal`，不交由一般 LLM 自由編造。
- **豁免情境**：勾選**本輪參考附件**的提問與天氣查詢不受知識庫無命中阻擋；若管理者將 `strict_grounding` 設為關閉，未命中或逾時時則沿用一般回答流程（同樣不得表示成有文件依據）。

## 授權提醒

`haystack-ai`、`qdrant-haystack`、`qdrant-client`（Apache-2.0）、`pypdfium2`（主，Apache-2.0 OR BSD-3-Clause）、`pypdf`（備援，BSD-3-Clause）、`python-docx`（MIT）、`llama.cpp`（MIT）及各嵌入模型權重與上傳文件皆保留各自授權，詳見 [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) 與 [商用交付合規檢查清單](commercial-release-checklist.md)。
