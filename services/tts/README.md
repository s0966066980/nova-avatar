<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# nova-tts

語音合成處理層（ADR 0027）。Python 套件名稱是 `nova_tts`。

## 職責

- 把核心切好的可播回覆片段合成為 PCM，經 `SpeechChannel` 串流給核心；核心再把 PCM 交給數位人渲染，本層不持有渲染器。
- Edge 的重試與熔斷（`retry`、`edge_endpoint`）、預取與播放柵欄（`engines/prefetching`）。
- 聲音資產：Matcha 聲線模型（`voice_models`、`voice_preview`）與引擎、Edge 聲線清單（`voice_catalog`）。
- 聲線訓練（`training/`）：語料、逐字稿、自動辨識、訓練工作，以及訓練完成後把模型匯出成 ONNX 聲線模型（匯出到 `models/tts/`；控制台沒有下載或匯出給使用者的功能）。顯存是否足夠由本層的 `training.gpu_guard` 檢查；舞台是否連線由核心檢查。

## 安裝

根專案以 path 依賴引用本套件，`uv sync --inexact --group dev --extra vad --extra musetalk`（見根目錄 [README](../README.md#安裝)）會以 editable 方式一併安裝；不需要單獨安裝。單獨安裝：`uv pip install -e ./services/tts`。聲線訓練另需獨立的訓練環境（見下方〈在控制台訓練聲線模型〉與 `integrations/README.md`）。

## 套件說明

| 第三方依賴 | 用途 |
| --- | --- |
| `edge-tts` | Edge TTS（**Development only**，非公開端點） |
| `sherpa-onnx==2.0.1`、`onnxruntime` | Matcha 聲線模型的 CPU 合成 |
| `faster-whisper` | 聲線訓練語料的自動逐字稿與比對 |
| `aiohttp`、`requests`、`av`、`resampy`、`soundfile`、`numpy<2`、`opencc` | 傳輸與音訊處理 |

## 資料夾架構

```text
services/tts/
├── nova_tts/
│   ├── adapter.py、config_section.py   核心使用的入口與設定段落
│   ├── engines/       edge、matcha、fake，以及預取與播放柵欄
│   ├── voice_catalog.py、voice_models.py、voice_preview.py   引擎與 Edge 聲線清單、已存設定的遷移，以及聲線模型
│   ├── training/      聲線訓練：語料、逐字稿、訓練工作、匯出
│   └── retry.py、edge_*.py   Edge 重試與連線
├── scripts/           Matcha 訓練環境與基底權重
├── tests/             不需要核心的測試
└── pyproject.toml
```

## 對外介面

- `nova_tts.adapter.create_tts_service(settings)`：回傳 `nova_contracts.tts.TtsService`（語音、聲線模型試聽，以及 `VoiceTraining` 的語料與訓練工作）。
- `nova_tts.config_section`：本層擁有的設定段落（`TTSConfig`、`MatchaConfig` 的欄位與預設值），以及核心的設定載入器用來遷移、驗證與建立 `TtsEngineSettings`、`TtsVoice` 的函式。新增引擎參數只改這裡。
- 其餘模組是內部實作，核心不得 import（import-linter 契約 `tts-internals-private`）。
- 型別與 loopback HTTP 形狀（拆成行程後使用）在 [`nova_contracts.tts`](../../contracts/README.md)。

## 引擎

| 引擎 | `tts.type` | 備註 |
|---|---|---|
| Edge TTS | `edgetts` | 雲端服務；預設，可選 zh-TW 與 en-US 聲音 |
| Matcha（聲線模型） | `matcha` | CPU 的 sherpa-onnx 執行；聲線模型由聲線訓練產生，權重放在 `models/` 之下 |
| Google Cloud TTS | `googletts` | 雲端商用 API；建議於 `config/google_tts.env` 或 `NOVA_GOOGLE_TTS_CREDENTIALS` 設定 Service Account JSON（亦相容 `NOVA_GOOGLE_TTS_API_KEY`），並附本機額度護欄 |
| fake | `fake` | 只供測試與演練，輸出靜音 PCM，不出現在控制台 |

### 新增一個引擎

1. 在 `engines/` 新增引擎類別，並在 `engines/__init__.py` 與 `factory.py` 的 `_ENGINE_MAP` 登記。
2. 在 `config_section.py` 的 `ENGINE_META` 加一筆：`label`（要帶使用限制標示）、`module`（必須已安裝的套件）、`description`、`setup`，以及 `voice_source`，說明它的聲音從哪裡選：`VOICE_SOURCE_EDGE`（Edge 聲線名稱）或 `VOICE_SOURCE_MODEL`（聲線模型）。
3. 引擎自己的設定欄位加在同一檔的 `TTSConfig`（或另開一個設定段落）。
4. 控制台依後端回報的 `voice_source` 顯示聲音選擇器與儲存前檢查，不需要改前端；語系文字與授權標示（`THIRD_PARTY_NOTICES.md`）仍需自己補。

聲音來源是這兩種以外的新種類時，才需要同時擴充前端的 `web/src/voiceSelection.js`。

聲線、權重與雲端服務的授權各自獨立，不假設與根目錄的 Apache-2.0 相同；見 [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md) 與下方〈[聲線模型](#聲線模型)〉。

## Google Cloud TTS 憑證與額度護欄

- **伺服器端憑證隔離**：優先讀取 Service Account JSON（`NOVA_GOOGLE_TTS_CREDENTIALS`、`GOOGLE_APPLICATION_CREDENTIALS` 或 `config/google_tts.env`，拒絕任何符號連結，以 RS256 JWT 換取並快取 OAuth2 Bearer token）；向下相容 `NOVA_GOOGLE_TTS_API_KEY` / `GOOGLE_TTS_API_KEY` 與選用 ADC。憑證永不傳給瀏覽器或寫入 `runtime_overrides.yaml`。
- **設定方式**：執行 `uv run python services/tts/scripts/configure-google-tts.py`（可選擇 Service Account JSON 路徑或 API 金鑰），原子寫入 `config/google_tts.env`（`chmod 600`）。
- **雲端語音額度護欄**：帳本持久化於 `data/tts_quota/google_tts_usage.json`（`fcntl` 檔鎖與原子替換），依聲線階級追蹤每月字元數（`standard`/`wavenet` 4M、`neural2`/`polyglot`/`chirp3-hd`/`studio`/`unknown` 1M、`instant-custom` 0），於美國太平洋時間每月 1 日 00:00 自動歸零；達 80% 發出預警、達 95% 硬性停用該階級，並支援手動階級鎖定、向上 `used_offset` 校正與當月超額許可（跨月自動關閉）。
- **動態聲線清單與語速**：憑證就緒時請求 Google `/v1/voices`（300 秒快取，離線或未設定時回退靜態 `zh-TW`/`en-US` 清單），並於每個設定檔支援 `speaking_rate`（`0.25`–`4.0`）。

## 聲線模型

Matcha 是**可選**的 TTS 引擎，出廠預設仍是 Edge TTS。它用 sherpa-onnx 在 CPU 上執行 Matcha-TTS 的 ONNX 模型，不佔用 GPU。引擎的聲音單位是**聲線模型**：一組固定一種聲音的權重，同時負責 zh-TW 和 en-US（設計依據：ADR 0025）。

聲線模型不進 git，也不會自動下載。每台機器都要手動複製，複製後用下方的 SHA-256 核對。`sherpa-onnx` 已是主要依賴，執行 `uv sync` 就會安裝，不必另外處理。

### 使用限制

沒有任何聲線模型可以商用。系統只標示使用限制，不會阻擋使用。

| 聲線模型 | 標示 | 原因 |
| --- | --- | --- |
| `zh-tw-hsiaochen-edge` | **Development only** | 以 Microsoft Edge `zh-TW-HsiaoChenNeural` 的輸出蒸餾而成。Microsoft Services Agreement §14(s)(iv) 禁止以 AI 服務的資料訓練任何 AI，不分商用或非商用。只能在開發機上試用，不要上場域，也不要散佈。 |
| 從 base 模型 `dengcunqin/matcha_tts_zh_en_20251010` 微調的聲線模型 | **Research / Non-commercial** | ModelScope 標示 Apache-2.0，但沒有說明訓練資料，可能含限非商用的 Baker 資料集。 |

base 模型本身沒有使用限制標示檔，因此**不會**出現在聲線模型清單中，只作為第二階段的訓練起點。各元件的授權見 [第三方聲明](../../THIRD_PARTY_NOTICES.md#matcha-voice-models)。

### 目錄結構

每個聲線模型放在 `models/tts/<id>/`，目錄名稱就是聲線模型的 ID（英數字開頭，只含英數字、`.`、`_`、`-`，最多 80 字）。設定只記錄 ID，不記錄路徑。

```text
models/tts/zh-tw-hsiaochen-edge/
├── voice.json                 必要：使用限制標示
├── model.onnx                 必要：聲學模型
├── vocos-16khz-univ.onnx      必要：聲碼器，輸出 16 kHz
├── lexicon.txt                必要：發音詞典
├── tokens.txt                 必要
├── phone-zh.fst               選用：電話號碼正規化
├── date-zh.fst                選用：日期正規化
├── number-zh.fst              選用：數字正規化
└── NOTICE-NON-COMMERCIAL.txt  舊說明，系統不讀取
```

缺少任何必要檔案、沒有 `voice.json`，或 `voice.json` 格式不正確的目錄都不會列出，原因會寫進日誌（`Voice model <id> not listed: …`）。隱藏目錄和放在 `models/tts/` 底下的檔案會略過。

### `voice.json` 格式

UTF-8 編碼的 JSON 物件，四個欄位都必填，而且不能是空值：

| 欄位 | 內容 |
| --- | --- |
| `name` | 介面上顯示的名稱 |
| `usage` | 使用限制，只能是 `Development only` 或 `Research / Non-commercial` |
| `languages` | 這個聲線模型會說的語言，非空的字串陣列 |
| `source` | 權重來源 |

`zh-tw-hsiaochen-edge` 的 `voice.json`：

```json
{
  "name": "曉臻（Edge 蒸餾）",
  "usage": "Development only",
  "languages": ["zh-TW", "en-US"],
  "source": "Matcha-TTS fine-tuned from dengcunqin/matcha_tts_zh_en_20251010 on audio distilled from Microsoft Edge zh-TW-HsiaoChenNeural; see NOTICE-NON-COMMERCIAL.txt"
}
```

格式由 `services/tts/nova_tts/voice_models.py` 驗證。目錄裡舊的 `NOTICE-NON-COMMERCIAL.txt` 寫的是 Research / Non-commercial，比實際限制寬鬆；`source` 雖然指向它，使用限制一律以 `voice.json` 的 `Development only` 為準。

### 手動複製

1. 在來源機器上確認目錄完整，並計算雜湊：

   ```bash
   cd models/tts/zh-tw-hsiaochen-edge && sha256sum -- *
   ```

2. 把整個目錄複製到新機器專案根目錄下的 `models/tts/`，例如：

   ```bash
   rsync -a models/tts/zh-tw-hsiaochen-edge/ \
     <新機器>:<專案根目錄>/models/tts/zh-tw-hsiaochen-edge/
   ```

3. 在新機器上執行 `sha256sum -- *`，逐一比對下表。任何一個不符就重新複製，不要使用。
4. 如果來源目錄沒有 `voice.json`，照上一節的內容建立（逐字相同時雜湊會與下表一致）。
5. 重新啟動後端，到數位人設定檔「聲音」把引擎選為 Matcha，再從清單選擇聲線模型。

設定檔指到的聲線模型不存在（例如目錄被刪除或改名）時，選擇仍會保留：角色組合與設定檔編輯器顯示「（未安裝的聲線模型）」，儲存設定檔、套用與試聽會被拒絕並指出缺少的聲線模型 ID，對話中每個片段也以同樣的訊息失敗；絕不改用其他聲音。把聲線模型複製回 `models/tts/` 即可恢復，不需要重新選擇。

### `zh-tw-hsiaochen-edge` 檔案清單

在開發機上計算的 SHA-256：

| 檔案 | SHA-256 | 大小（bytes） |
| --- | --- | --- |
| `model.onnx` | `19dd78e384e27ab1f6d19528cf5a1b2db5e5b714ad85af3342b25a7eb5a6d8c9` | 75311333 |
| `vocos-16khz-univ.onnx` | `b599142a1fb8ff03de3e84ac35ff537c619e56f4267a6fe894851a42844acf9e` | 53882848 |
| `lexicon.txt` | `fbe09e2608f09cb7d0ec21a00a157c90d8a6204cc8366e064bf7b57a8a42a949` | 7357488 |
| `tokens.txt` | `77fee8e5e5dd96b3547119e6159292c648e99e065c54c97777722e3ce710b9a4` | 21146 |
| `phone-zh.fst` | `1ac2b6fa56b1442320c4de7db08353bab8963a2b57f365eebcdd3a2d3562f8d7` | 88630 |
| `date-zh.fst` | `eb8aa079ae3cb81d8f4404992f39d61a0cb990947512b5b8d1e54d1f6980e718` | 59154 |
| `number-zh.fst` | `743f402181fcfebf76cc2f0546b71fa26476e626fbe4e460fb7b4c3a7a8bd5bd` | 64482 |
| `voice.json` | `a2b88d89ce1f18870660783072a6f32ddd56c75e8670f35df11a1df95da0b538` | 277 |
| `NOTICE-NON-COMMERCIAL.txt` | `f36cb03910d1b9ca354f5d40c9ab3a19c807983bef1d7e04b7194a0f34343420` | 350 |

`vocos-16khz-univ.onnx`、`tokens.txt` 和三個 `.fst` 檔，跟 base 模型目錄裡的同名檔案完全相同。

### 品質與效能

參考評比（CPU、4 條執行緒、沒有載入 MuseTalk）：`zh-tw-hsiaochen-edge` 的暖機首音 P50 0.050 s、P95 0.067 s；中文 CER 13.2%、英文 WER 5.6%；500 句中沒有出現有問題的輸出。此品質已接受，不另設門檻。CPU 執行緒數是全域伺服器設定，預設 4。

### 在控制台訓練聲線模型

設定的「聲線訓練」可以用 Edge 測試用老師，或你自己上傳的錄音，訓練新的聲線模型（設計依據：ADR 0026）。訓練在獨立的子程序中執行，用的是 `.local/matcha-train/` 的 Python，不是主程式的 `.venv`。

**事前準備**

```bash
bash services/tts/scripts/setup-matcha-train.sh
```

腳本建立 `.local/matcha-train/`（Python 3.10；預設 torch 2.5.0+cu124，沒有 GPU 時用 `MATCHA_TRAIN_TORCH=cpu`），並從 ModelScope 下載約 75 MB 的底模權重，核對 SHA-256 後放進 `.local/matcha-base/`。重複執行不會重裝，雜湊不符時會停下而不覆蓋。訓練還需要 `models/tts/matcha-icefall-zh-en/` 的詞典、tokens、聲碼器與規則 FST（見上方目錄結構）。

**語料來源與使用限制標示**

| 語料來源 | 訓練出的聲線模型 |
|---|---|
| 測試用老師（Edge）：用 Edge 朗讀聲音合成內建句庫或你上傳的文字檔 | Development only |
| 上傳錄音，宣告「開發用，未取得授權」 | Development only |
| 上傳錄音，宣告「自己錄的」或「有書面授權」 | Research / Non-commercial |

標示取底模與語料來源中最嚴格的一個，語料經過任何處理都不會降級。系統只記錄你的來源宣告，不會驗證說話者是否同意或授權文件是否存在，這部分由你負責。使用 Edge 測試用老師前，介面會顯示 Microsoft Services Agreement §14(s)(iv) 的條文，勾選確認後才能開始；確認時間和當時顯示的條文會寫進語料資料夾。

**檔案放在哪裡**

- 語料：`data/tts/training/<名稱>/`（音檔、逐字稿、校對狀態、來源宣告）。
- 訓練完成的聲線模型：`models/tts/<id>/`，含 `voice.json`，之後就出現在聲線模型清單。
- **控制台沒有任何下載或匯出功能**。要搬到別台機器，請依上方「手動複製」自行複製整個目錄；`voice.json` 的標示會一起帶過去。

**開始訓練前的檢查**

訓練前檢查會逐項列出能不能開始，不能開始時按鈕停用並說明原因：管理者登入、沒有舞台連線、剩餘顯存不低於門檻（預設 8 GB，設定 `matcha.training_min_free_vram_gb`）、訓練環境與底模已就緒、沒有其他訓練工作、Edge 條文已確認（僅 Edge 語料）、逐字稿全部確認、聲線模型名稱有效且不重名。**讀不到顯存時一律視為不足**。語料少於約 15 分鐘只會提醒，不會阻擋。

自動產生逐字稿用 faster-whisper。有舞台連線、剩餘顯存不足或讀不到顯存時，會改用 CPU 並在介面說明原因，不會靜默切換。

**取消與失敗**

- 可以隨時取消；取消後訓練進度不保留、GPU 顯存立即釋放、語料保留。
- 離開訓練畫面不會中止訓練；重啟伺服器時，進行中的工作會被標為失敗。
- Edge 合成途中失敗時，已合成的句子保留，下次可以續做。

**尚未在實機驗證**：真實 GPU 上的顯存峰值與耗時、取消後顯存是否回復，以及真實的 Edge 合成流程，還要在實機驗收時記錄。預估時間（快速測試約 4–5 分鐘、標準約 15–17 分鐘的合成加檢查）來自 CPU 冒煙測試，不是 GPU 訓練時間。

### 刪除訓練語料與聲線模型

訓練首頁的每份訓練語料與每個聲線模型都有「刪除」按鈕，要按兩次（先出現「確認刪除」）才會執行。

- 刪除不會直接抹除：訓練語料移到 `data/tts/training/.deleted/<名稱>-<隨機碼>/`，聲線模型移到 `models/tts/.deleted/<id>-<隨機碼>/`。這兩個隱藏資料夾不會被列出；要真正清掉或還原，請在主機上手動處理。
- 正在自動轉寫或正在訓練的語料、正在被訓練工作寫出的聲線模型不能刪除（回 409）。
- 仍被數位人設定檔或目前設定引用的聲線模型不能刪除（回 409），請先讓使用它的角色改用其他聲音。
- 兩個動作都是管理者專用路由（`DELETE /api/tts/corpora/{slug}`、`DELETE /api/speech/voice-models/{voice_id}`）。

## 依賴

`pyproject.toml` 宣告本層自己的第三方依賴，根專案以 path 依賴引用並共用根目錄的 `uv.lock`。本層 import `nova_core.utils`（日誌、路徑、音訊容器），但不宣告 `nova-core`，避免與核心對各層 adapter 的依賴形成循環。

## 測試

```bash
uv run --no-sync pytest services/tts
```

`services/tts/tests/` 放不需要核心的測試：聲線訓練各步驟、TTS 契約測試（`test_tts_contract.py`）、Edge 端點、聲線模型。需要核心設定或伺服器的測試（Matcha 引擎、Edge worker、聲線訓練路由）在 [`core/tests/`](../../core/README.md)。TTS 與訓練的假物件（`tts_fakes.py`、`edge_fakes.py`、`training_fakes.py`）放在本層的 `tests/`，核心的測試也會用到；它們是以 pytest 的 `pythonpath` 設定直接以模組名稱 import 的。

## 腳本

`services/tts/scripts/`：

| 腳本 | 用途 |
|---|---|
| `setup-matcha-train.sh` | 建立聲線訓練用的獨立 venv（`.local/matcha-train`）與基底權重 |
| `matcha_base_weights.py`、`matcha_train_env_check.py` | 上一支腳本呼叫的基底權重下載與環境檢查 |
