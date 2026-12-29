<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# nova-tts

語音合成處理層（ADR 0027）。Python 套件名稱是 `nova_tts`。

## 職責

- 把核心切好的可播回覆片段合成為 PCM，經 `SpeechChannel` 串流給核心；核心再把 PCM 交給數位人渲染，本層不持有渲染器。
- Edge 的重試與端點切換（`engines/edge`、`edge_endpoint`）、預取與播放柵欄（`engines/prefetching`）。
- 發音替換（`pronunciation`）：送進引擎前，把中文聲線會唸錯的詞換成替代寫法；核心顯示的文字不變。
- 聲音資產：引擎與 Edge、Google Cloud 聲線清單（`voice_catalog`）。

## 安裝

在專案根目錄依[安裝步驟](../../README.md#安裝步驟)建置環境，根專案會以可編輯模式安裝本套件。下列指令皆從專案根目錄執行。單獨安裝：`uv pip install -e ./services/tts`。

## 套件說明

| 第三方依賴 | 用途 |
| --- | --- |
| `edge-tts` | Edge TTS（**Development only**，非公開端點） |
| `aiohttp`、`requests`、`av`、`resampy`、`numpy<2` | 傳輸與音訊處理 |

## 資料夾架構

```text
services/tts/
├── nova_tts/
│   ├── adapter.py、config_section.py   核心使用的入口與設定段落
│   ├── engines/       edge、google、fake，以及預取與播放柵欄
│   ├── pronunciation.py   發音替換規則的比對與替換
│   ├── voice_catalog.py   引擎與 Edge 聲線清單、已存設定的遷移
│   └── edge_*.py      Edge 端點與連線
├── scripts/           Google Cloud TTS 憑證設定
├── tests/             不需要核心的測試
└── pyproject.toml
```

## 對外介面

- `nova_tts.adapter.create_tts_service(settings)`：回傳 `nova_contracts.tts.TtsService`（語音合成）。
- `nova_tts.config_section`：本層擁有的設定段落（`TTSConfig` 的欄位與預設值），以及核心的設定載入器用來遷移、驗證與建立 `TtsEngineSettings`、`TtsVoice` 的函式。新增引擎參數只改這裡。
- 其餘模組是內部實作，核心不得 import（import-linter 契約 `tts-internals-private`）。
- 型別與 loopback HTTP 形狀（拆成行程後使用）在 [`nova_contracts.tts`](../../contracts/README.md)。

## 引擎

每場對話的語音合成通道會依目前角色的設定選擇引擎，並使用該角色對應目前對話語系的聲線。交接說明播完後才切換至目的角色的引擎與聲線。


| 引擎 | `tts.type` | 備註 |
|---|---|---|
| Edge TTS | `edgetts` | **Development only**；雲端服務，預設，可選 zh-TW、en-US、ja-JP 與 ko-KR 聲音 |
| Google Cloud TTS | `googletts` | 雲端商用 API；建議於 `config/google_tts.env` 或 `NOVA_GOOGLE_TTS_CREDENTIALS` 設定 Service Account JSON（亦相容 `NOVA_GOOGLE_TTS_API_KEY`）；用量由 Google Cloud 帳單計費 |
| fake | `fake` | 只供測試與演練，輸出靜音 PCM，不出現在控制台 |

### 新增一個引擎

1. 在 `engines/` 新增引擎類別，並在 `engines/__init__.py` 與 `factory.py` 的 `_ENGINE_MAP` 登記。
2. 在 `config_section.py` 的 `ENGINE_META` 加一筆：`label`（要帶使用限制標示）、`module`（必須已安裝的套件）、`description`、`setup`，以及 `voice_source`，說明它的聲音從哪裡選：`VOICE_SOURCE_EDGE`（Edge 聲線名稱）或 `VOICE_SOURCE_GOOGLE`（Google Cloud 聲線）。
3. 引擎自己的設定欄位加在同一檔的 `TTSConfig`（或另開一個設定段落）。
4. 引擎若能說每一種對話語系（`nova_contracts/locales.py`），把它列入 `voice_catalog.py` 的 `MULTILINGUAL_TTS_ENGINES`；否則舞台只能用繁體中文。控制台依後端回報的 `voice_source` 顯示聲音選擇器與儲存前檢查，不需要改前端；語系文字與授權標示（`THIRD_PARTY_NOTICES.md`）仍需自己補。

聲音來源是這兩種以外的新種類時，才需要同時擴充前端的 `web/src/voiceSelection.js`。

聲線、權重與雲端服務的授權各自獨立，不假設與根目錄的 Apache-2.0 相同；見 [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md)。

## 發音替換

管理者在控制台「數位人、AI 與知識設定」→「訪客互動與語音」維護「原文 → 替代寫法」，例如「主播 → 主擘」。所有數位人與引擎共用，存在 `config/runtime_overrides.yaml` 的 `pronunciations`。

- 照字面比對，重疊時最長的優先，結果不再套用其他規則；英文不分大小寫，只比對完整單字。
- 只用在中文聲線；儲存後從每場對話的下一個輪次生效，不必斷線。
- 控制台試聽單詞時照所寫的字合成，不套用規則。
- 同一個替代寫法在不同聲線的效果可能不同，更換聲線後請重新試聽。

## Google Cloud TTS 憑證與計費

- **伺服器端憑證隔離**：優先讀取 Service Account JSON（`NOVA_GOOGLE_TTS_CREDENTIALS`、`GOOGLE_APPLICATION_CREDENTIALS` 或 `config/google_tts.env`，拒絕任何符號連結，以 RS256 JWT 換取並快取 OAuth2 Bearer token）；向下相容 `NOVA_GOOGLE_TTS_API_KEY` / `GOOGLE_TTS_API_KEY` 與選用 ADC。憑證永不傳給瀏覽器或寫入 `runtime_overrides.yaml`。
- **設定方式**：執行 `uv run python services/tts/scripts/configure-google-tts.py`（可選擇 Service Account JSON 路徑或 API 金鑰），原子寫入 `config/google_tts.env`（`chmod 600`）。
- **計費**：專案不追蹤用量，也不設上限。請在 Google Cloud Console 設定預算、配額與帳單警示。
- **動態聲線清單與語速**：憑證就緒時請求 Google `/v1/voices`（300 秒快取，離線或未設定時回退靜態的四語清單），並於每個設定檔支援 `speaking_rate`（`0.25`–`4.0`）。

## 依賴

`pyproject.toml` 宣告本層自己的第三方依賴，根專案以 path 依賴引用並共用根目錄的 `uv.lock`。本層 import `nova_core.utils`（日誌、路徑、音訊容器），但不宣告 `nova-core`，避免與核心對各層 adapter 的依賴形成循環。

## 測試

```bash
uv run --no-sync pytest services/tts
```

`services/tts/tests/` 放不需要核心的測試：TTS 契約測試（`test_tts_contract.py`）、Edge 端點。需要核心設定或伺服器的測試（Edge worker）在 [`core/tests/`](../../core/README.md)。TTS 的假物件（`tts_fakes.py`、`edge_fakes.py`）放在本層的 `tests/`，核心的測試也會用到；它們是以 pytest 的 `pythonpath` 設定直接以模組名稱 import 的。

## 腳本

`services/tts/scripts/`：

| 腳本 | 用途 |
|---|---|
| `configure-google-tts.py` | 設定 Google Cloud TTS 伺服器端憑證 |
