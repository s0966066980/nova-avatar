<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# nova-core

核心（ADR 0027）。Python 套件名稱是 `nova_core`。核心持有所有輪次狀態，把 STT、LLM、TTS、數位人渲染四個處理層接成一場對話，並提供舞台與控制台使用的 HTTP 介面。

## 職責

| 子套件 | 內容 |
|---|---|
| `nova_core.server` | aiohttp 路由（`routes/`，設定類路由在 `routes/settings/` 依功能分 `llm`、`speech`、`stage`、`avatar`）、語音會話（`voice_session`）、回答前的階段（`answer_stages/`）、執行期設定（`runtime_settings/`：`llm`、`stage`、`avatar`、`speech` 各一個模組，`__init__` 只組合快照並重新匯出）、回覆串流與切分（`reply_streaming/`）、對話與附件、全域狀態（`state`）、路由存取檢查（`access`，ADR 0038） |
| `nova_core.vad` | 伺服器端語音活動偵測（Silero） |
| `nova_core.profiles` | 角色（人設）、組成、交接判斷的核心端、媒體、知識範圍 |
| `nova_core.config` | `config/config.yaml` 的載入、驗證、執行期覆寫；各層的設定段落（`TTSConfig`、`ASRConfig`）定義並驗證於各層的 `config_section`，`config/schema.py` 只匯入與組合 |
| `nova_core.greetings` | 閒置招呼的排程與預寫文案 |
| `nova_core.utils` | 各層共用的小工具（路徑、日誌、原子寫入與回收桶 `files`、字素、計時）；它是葉節點，不得 import 任何處理層或核心的其他子套件 |

## 安裝

在專案根目錄依[安裝步驟](../README.md#安裝步驟)建置環境，根專案會以可編輯模式安裝本套件。下列指令皆從專案根目錄執行。單獨安裝：`uv pip install -e './core[vad]'`（`vad` extra 提供服務端 Silero VAD）。

## 套件說明

| 第三方依賴 | 用途 |
| --- | --- |
| `aiohttp`、`aiortc`、`av` | HTTP 伺服器、WebRTC 傳輸與影音編解碼 |
| `openai` | OpenAI 相容的 LLM 呼叫（經 `nova_llm` 使用） |
| `onnxruntime`、`silero-vad`（`vad` extra） | 服務端語音端點偵測 |
| `numpy<2`、`soundfile`、`opencv-python-headless`、`Pillow` | 音訊與影像處理 |
| `pypdfium2==5.14.0` | 附件 PDF 解析 |
| `PyYAML`、`pydantic`、`regex`、`requests` | 設定與工具 |

## 資料夾架構

```text
core/
├── nova_core/
│   ├── server/        aiohttp 應用、路由與存取控制（access.py）、WebRTC、voice_session（每場對話的輪次編排）
│   │   ├── routes/            各功能的 HTTP 路由
│   │   ├── runtime_settings/  控制台設定：語音、LLM、舞台、數位人各一個模組
│   │   ├── answer_stages/     回答前的階段（附件、檢索、訪客範圍、網頁搜尋、上下文）
│   │   └── reply_streaming/   串流回覆、字幕與播放提交
│   ├── config/        設定載入、驗證、runtime_overrides 與預設
│   ├── profiles/      數位人設定檔、角色組合、交接與知識範圍
│   ├── vad/           服務端 VAD
│   ├── greetings/     閒置招呼
│   └── utils/         各層共用的工具（日誌、路徑…）
├── tests/             需要核心設定或伺服器的測試（含跨層測試）
└── pyproject.toml
```

## 對外介面

- **HTTP**：沒有登入，連得到伺服器的人可使用所有路由；`nova_core/server/access.py` 只檢查 Host 名稱與同源（ADR 0038，見 `AGENTS.md` 的 Trust boundary）。
- **對話 API**：`GET /api/conversations` 和更新預設、套用場次設定、清空場次的路由仍由核心提供。控制台已移除場次設定表單。對話附件與舞台語系仍由各自介面操作。舊角色訓練與角色包路由已移除（ADR 0041）。
- **舞台提問**：舞台以 `voice-events` 資料通道送出 `{"type": "ask", "text": …}`；只接受使用中版本的四個問句與目前顯示的延伸詢問，其他文字一律拒絕。延伸詢問由 `nova_core/server/follow_ups.py` 在回答播放時準備，以 `follow_ups` 事件送出。
- **舞台不教操作**：知識庫中含有鍵入指令（`bash …`、`Ctrl+…`）的段落是寫給操作人員的，`answer_stages/visitor_scope.py` 不讓舞台使用；訪客問的正是這類內容時，固定回答請洽現場人員。控制台不受影響。延伸詢問也不從含腳本檔名的段落出題。
- **回答前的階段**：附件、知識庫與官方網站檢索、網頁搜尋是 `nova_core/server/answer_stages/` 下各自獨立的階段模組，`voice_session` 只照 `INPUT_STAGES`（路由前，可與路由並行）與 `ANSWER_STAGES`（也可與路由並行，但對外搜尋與播音要等路由確定角色）兩份清單執行。新增這類功能就寫一個階段模組並加進清單，拿掉就從清單移除；階段只透過 `StageContext` 取用 LLM 服務、角色設定、事件與計時，不直接碰 `VoiceTurnSession`。天氣仍由角色路由的計畫帶入，尚未改成階段。
- **啟動入口**：`uv run python core/nova_core/server/app.py --config config/config.yaml`（`scripts/start-backend.sh`、`scripts/start-all.sh` 都這樣啟動）。
- **對處理層**：核心只經由各層的 `adapter` 與 `config_section` 使用該層（import-linter 契約 `*-internals-private`），型別來自 [`nova_contracts`](../contracts/README.md)。
- **對處理層提供**：只有 `nova_core.utils`。處理層 import 它，但因此各層的 `pyproject.toml` 不宣告 `nova-core`（核心已依賴各層的 adapter，雙向宣告會形成循環）。

## 測試

```bash
uv run --no-sync pytest core
```

`core/tests/` 放所有需要核心的測試：路由、輪次、插話、交接、設定、對話附件，以及用核心的設定（`nova_core.config`）或伺服器（`nova_core.server`）驅動某個處理層的契約測試（例如 STT／LLM／TTS 的契約測試），因為處理層的測試不得 import 核心。這些測試共用的假物件在 `core/tests/*_fakes.py` 與 `access_helpers.py`。

`core/tests/` 依功能分成 `tts/`、`llm/`、`stt/`、`avatar/`、`roles/`、`stage/`、`server/` 子資料夾（說明見 [tests/README](../tests/README.md)）。`core/tests/test_contracts.py` 同時檢查 `contracts/` 的規則，因為其中一個案例用核心的 `TurnContext` 建立 envelope；`contracts/` 本身沒有獨立的 `tests/`。

整個 repo 的 pytest 設定（marker、路徑）在根目錄的 `pyproject.toml` 與 `conftest.py`；沒有 GPU 也能全部通過，需要 GPU 的測試帶 `gpu` marker，預設排除。
