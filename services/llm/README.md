<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# nova-llm

回答模型處理層（ADR 0027）。Python 套件名稱是 `nova_llm`，內含 `knowledge`（內嵌 Haystack + Qdrant 本機知識庫檢索，ADR 0029）與 `web_search`（有界的網頁搜尋）兩個子套件。

## 職責

- 依對話內容產生回覆：只送出口語文字增量與結構化事件（看板等），片段切分由核心負責。
- 交接判斷（`handoff`，誰來回答這一輪）、天氣工具（`tools/weather*`）、AI 招呼生成（`greeting`）。
- 本機 llama.cpp 伺服器的生命週期（`llamacpp`）、各模型旁的描述檔（`model_profile`，宣告看圖用的投影權重配對，見根目錄 [README](../../README.md#3-角色組合對話附件與網頁搜尋)）、回覆規則與提示詞（`rules`、`prompts`）。
- 檢索與網頁證據：本機知識庫以 Haystack + Qdrant local 只做純檢索（ADR 0029）；網頁搜尋在回答前有時間上限（ADR 0024）。
- 官方網站（`knowledge/site`）：角色開啟網頁搜尋並填了官方網站時，預先讀取該網域的頁面（最多 120 頁、只讀與首頁同語言的文字頁、遵守 `robots.txt`），切段嵌入後與知識庫一起檢索，不經搜尋引擎。副本存在 `data/knowledge/sites/`，每 6 小時更新，只重算有變動的段落。首次建立約需 2–4 分鐘（CPU 嵌入）：約 35 秒後即可依頁面標題查到內容，之後逐步改用全文；頁面還沒讀完時，場域問題回覆暫時無法查詢。官方網站空白時，改讀「允許讀取的網域」。

輪次狀態（對話紀錄的持有、角色組成、舞台）由核心持有；本層只持有自己的資產，每個請求帶齊它需要的內容。

## 安裝

在專案根目錄依[安裝步驟](../../README.md#安裝步驟)建置環境，根專案會以可編輯模式安裝本套件。下列指令皆從專案根目錄執行。單獨安裝：`uv pip install -e ./services/llm`。

## 套件說明

| 第三方依賴 | 用途 |
| --- | --- |
| `openai` | OpenAI 相容端點（llama.cpp、Ollama、其他服務）的呼叫 |
| `haystack-ai`、`qdrant-haystack` | 內嵌知識庫索引與本機 Qdrant 向量檢索 |
| `pypdf`、`python-docx` | 知識庫上傳文件解析（`.pdf` 文字層與 `.docx`） |
| `aiohttp`、`requests` | 天氣與網頁讀取 |
| `ddgs==9.14.4` | 免金鑰網頁搜尋（僅限開發與研究；商用改用 Brave Search API，見 [根目錄 README](../../README.md#3-角色組合對話附件與網頁搜尋)） |
| `opencc` | 繁簡轉換 |

## 資料夾架構

```text
services/llm/
├── nova_llm/
│   ├── adapter.py、config_section.py   核心使用的入口與設定段落
│   ├── engines/       openai（含 llama.cpp、Ollama）與測試用 fake
│   ├── llamacpp.py、endpoints.py、model_profile.py   本機模型伺服器與端點
│   ├── router.py、handoff.py           角色路由與交接判斷
│   ├── follow_ups.py                   回答後的延伸詢問
│   ├── rules.py、prompts.py、response_protocol.py   回覆規則與口語／看板協定
│   ├── history.py、context_usage.py    對話歷史與 Context 用量
│   ├── knowledge/     Haystack + Qdrant 本機知識庫與檢索管線
│   ├── web_search/    有界網頁搜尋（ddgs 與 Brave Search API）
│   └── tools/         天氣工具
├── scripts/           本機嵌入服務與外部金鑰設定腳本
├── tests/             不需要核心的測試
└── pyproject.toml
```

## 對外介面

- `nova_llm.adapter.create_llm_service()`：回傳 `nova_contracts.llm.LlmService`（`reply`、`review_fragment`、`route_handoff`、`generate_greeting`、`suggest_follow_ups`、`weather_tool` 等）。
- `nova_llm.config_section`：核心的設定載入器用它遷移、驗證與匯出 `llm` 設定段落，並建立 `LlmSettings`、`LlmSession`。
- 其餘模組是內部實作，核心不得 import（import-linter 契約 `llm-internals-private`）。
- 型別與 loopback HTTP 形狀（拆成行程後使用）在 [`nova_contracts.llm`](../../contracts/README.md)。

## 引擎

| 引擎 | 選用方式 | 備註 |
|---|---|---|
| 遠端或本機端點 | `llm.engine` 空白或 `openai-compatible`（預設） | 本機使用 llama.cpp 或 Ollama。雲端 Claude 使用 Messages；OpenAI GPT、Gemini、NIM 與自訂端點使用串流 Chat Completions |
| fake | `llm.engine: fake` | 只供測試，回傳固定的口語文字增量與看板事件，完全離線；不是端點，不出現在控制台 |

模型、權重與雲端服務的授權各自獨立，不假設與根目錄的 Apache-2.0 相同；見 [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md)。

### 雲端與自訂端點

| 控制台選項 | 端點 ID | 選用的主機環境變數 |
| --- | --- | --- |
| Anthropic Claude | `anthropic-claude` | `ANTHROPIC_API_KEY` |
| OpenAI GPT | `openai-gpt` | `OPENAI_API_KEY` |
| Google AI Studio Gemini | `google-gemini` | `GEMINI_API_KEY` |
| NVIDIA API Catalog 託管 NIM | `nvidia-nim` | `NVIDIA_API_KEY` |

控制台金鑰保存在 git 忽略的 `config/llm_cloud.env`，以檔案權限限制為僅擁有者可讀寫，服務重啟後沿用。主機設定的金鑰優先。同一端點 ID 改了服務網址後，舊金鑰與知識庫外送設定不會傳給新網址。

要加入自訂 OpenAI 相容服務，部署者將端點加入目前部署使用的設定檔，再重啟服務讓控制台讀取更新的清單。例如：

```yaml
llm:
  endpoints:
    my-gateway: {provider: openai, base_url: https://llm.example/v1}
```

保留現有本機端點的項目。自訂服務須支援串流 Chat Completions，若有認證可在控制台設定 Bearer 金鑰，或在主機為該端點指定 `api_key: ${REMOTE_LLM_KEY}`。模型清單依端點實作而定，無法列舉時可直接輸入模型 ID。

## 依賴

`pyproject.toml` 宣告本層自己的第三方依賴，根專案以 path 依賴引用並共用根目錄的 `uv.lock`。本層 import `nova_core.utils`（日誌、路徑、計時），但不宣告 `nova-core`，避免與核心對各層 adapter 的依賴形成循環。

## 測試

```bash
uv run --no-sync pytest services/llm
```

`services/llm/tests/` 只放不需要核心的測試（回覆協定、交接、首句規則、本機知識庫索引與檢索管線）。需要核心設定或伺服器的測試（LLM 契約、知識庫路由、網頁搜尋、天氣、端點、問候）在 [`core/tests/`](../../core/README.md)，其中需要真實模型或本機伺服器者帶 `gpu` marker，預設排除。

## 腳本

`services/llm/scripts/`：

| 腳本 | 用途 |
|---|---|
| `knowledge_embedding.sh` | 啟動只用 CPU 的 llama.cpp BGE-M3 嵌入服務，綁定 `127.0.0.1:11437`（`NOVA_EMBEDDING_*` 可調整路徑、埠、模型與執行緒數） |
| `configure-cwa.py` | 寫入中央氣象署金鑰到 `config/cwa.env` |
| `configure-brave.py` | 寫入 Brave Search API 金鑰到 `config/brave.env`；設定後網頁搜尋只用該付費 API |
