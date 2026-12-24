<!-- Copyright (c) 2026 HongXian0903 -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# 測試

本目錄與各層的 `tests/` 共同構成目前版本的測試基準。發行範圍與驗收規則定義在
[`current-version-baseline.json`](current-version-baseline.json)，說明（必要基準、`gpu` 與 `live` 標記、
本機完整執行方式）見下方〈[目前版本測試基準](#目前版本測試基準)〉。
本機基準以 `scripts/check-current-version.py` 在已準備好的 CUDA 環境執行；GitHub 的 GPU runner 另行設定中。

主要回歸（`not live`）維持離線、可重現、自足；每個測試模組必須屬於且只屬於一個產品領域，
未分類的模組會讓 collection 失敗。缺少 GPU 或必要依賴是失敗，不是可接受的 skip。

## 安裝

`uv sync --inexact --group dev --extra vad --extra musetalk`（見根目錄 [README](../README.md#安裝)）。

GitHub Actions 在 Python 3.10、3.11 各建一個 CPU 環境，安裝 `dev`、`ci` 群組及核心的 `vad` 額外依賴。MuseTalk 權重測試會讀取 `diffusers` 的 UNet 建構參數，檢查自訂設定是否超過原始模型規模。CI 與渲染層使用相同的 `diffusers` 版本，測試無須下載權重。

在 Ubuntu 24.04 重現 Python CI 時，先準備轉場影片測試需要的系統工具。Ubuntu 的 `ffmpeg` 套件同時提供 `ffmpeg` 和 `ffprobe`。

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends ffmpeg
ffmpeg -version
ffprobe -version
```

GitHub 的 Python 3.10 與 3.11 工作會在建立 Python 虛擬環境前執行上述步驟。轉場測試用 `ffmpeg` 建立及轉碼影片，並用 `ffprobe` 讀取媒體資訊。

## 套件說明

| 工具 | 用途 |
| --- | --- |
| `pytest`、`pytest-cov` | 測試與涵蓋率 |
| `ruff`、`pyright`、`import-linter` | 風格與安全規則、型別、層邊界（`lint-imports`） |

## 資料夾架構

```text
tests/                 橫跨整個 repo 的測試：授權與品牌稽核、依賴鎖、啟動腳本、ruff 安全規則、層邊界設定
core/tests/            需要核心設定或伺服器的測試，含大部分跨層測試
services/*/tests/      不需要核心的各層測試
avatar/tests/          渲染層測試
web/tests/             前端測試（node --test）
```

## 產品領域

| 標記 | 範圍 |
| --- | --- |
| `avatar` | MuseTalk 轉場、嘴型連續與渲染品質 |
| `conversation` | 回覆協定、串流、媒體隔離、播放與語音工作階段 |
| `governance` | 品牌、授權、打包與整合稽核契約 |
| `llm` | 模型請求、設定檔、本機知識庫檢索、正規化與本機 llama.cpp 生命週期 |
| `runtime` | 伺服器健康檢查、執行期設定與選用依賴契約 |
| `speech` | ASR、VAD、TTS 引擎與 Edge TTS 工作行程生命週期 |

`slow` 是手動維護的執行提示，不是完整的耗時預算；`live` 標示依賴本機環境的檢查
（已配置的模型、已安裝的 llama-server、本機 CPU 的實際時間預算）。執行標記是產品領域標記之外的補充。

## 常用指令

```bash
uv run --no-sync pytest                          # 預設：不含 gpu
uv run --no-sync pytest services/tts             # 只跑一層
uv run --no-sync pytest -v -ra -m "speech and not live"   # 單一產品領域
uv run --no-sync pytest -v -ra -m "not live"     # 主要 Python 回歸
NOVA_AVATAR_LIVE_LLM_CONTRACT=1 uv run --no-sync pytest -v -ra -m live   # 已配置模型與已安裝 binary 的檢查
```

## 合併原則

只有在模組擁有獨立的現行產品契約，或有特殊的執行邊界時，才保留獨立模組；小模組只有在斷言與歸屬仍清楚時才合併。
否則檔案路徑保持穩定，以免破壞連結。

每條規則只有一個負責的測試。位於其上的層（工作管理器、HTTP 路由）只保留自己多出來的部分：接線，
以及失敗對應的狀態或訊息。路由權限由 `test_route_access.py` 負責，它在真實應用程式上掃過所有路由；
其他模組只斷言自己的路由被宣告為 `ADMIN`。

共用的 fake 與 fixture 放在 `*_fakes.py` 與 `access_helpers.py` 輔助模組。測試模組不得 import 另一個測試模組，
所以合併或刪除其中一個不會破壞其他的。

## 測試放在哪裡

每個處理層自己擁有測試（ADR 0027）：`core/tests/`、`avatar/tests/`、
`services/stt/tests/`、`services/llm/tests/` 與 `services/tts/tests/`。測試只有在
除了 `nova_core.utils` 之外不需要核心任何東西時，才放進某一層的資料夾；凡是會建立
核心設定、驅動伺服器或串接多個層的測試（包含會載入核心設定的各層合約測試）都放在
`core/tests/`。本資料夾 `tests/` 只保留不屬於任何單一層的測試：品牌與授權稽核、
相依鎖定、啟動與權重腳本、ruff 安全規則，以及層級邊界設定。測試檔名在整個儲存庫內
保持唯一。`core/tests/` 依功能分子資料夾（`tts/`、`llm/`、`stt/`、`avatar/`、`roles/`、`stage/`、`server/`），
跨整個應用程式的規則測試（`test_route_access.py`、`test_contracts.py`）和共用的輔助模組（`*_fakes.py`、
`access_helpers.py`）留在 `core/tests/` 根目錄；子資料夾的歸屬不影響產品領域，領域由各測試檔的 `pytestmark` 決定。

每個測試模組用 `pytestmark = pytest.mark.<領域>` 自己宣告產品領域（`gpu`／`live`／`slow` 同樣標在模組或
測試函式上），沒有集中登記表：新增、搬移或刪除測試都不用改別的檔案。根目錄的 `conftest.py` 只負責
「沒宣告領域就讓 collection 失敗」，以及測試不得寫入 `data/` 的規則，所以適用於每個資料夾。測試資料夾沒有 `__init__.py`；`pyproject.toml`
的 `pythonpath` 把每個套件根目錄、測試資料夾與各層腳本資料夾放進 `sys.path`，所以
像 `llm_fakes` 這樣的輔助模組可在任何測試中直接以模組名稱匯入。
`uv run --no-sync pytest <資料夾>` 只執行單一資料夾。

研究與基準工具的結論記在工單後（本機 `.scratch/`，更早的在 git 歷史），決定套用完就連同它的測試一併刪除。

已過時的產品契約不必留成選用的 skip。仍支援的通用行為，用自足的 fixture 取代已退役模型的依賴。
刪除測試時，要記下現行契約或已接受的 ADR 作為理由；不要因為遷移、安全或聲明相關的測試含有舊名稱就刪掉。

## 目前版本測試基準

本版基準定義在 [`current-version-baseline.json`](current-version-baseline.json)，執行入口是
[`scripts/check-current-version.py`](../scripts/check-current-version.py)。這是已可在本機重現的基準；
GitHub GPU runner 尚未接上，現有 workflow 不能因為本機通過而宣稱已符合本版 CUDA-only 設計。

### 範圍來源

以目前 `pyproject.toml` 的版本、`config/config.yaml` 的出廠預設、README 的支援能力，以及已接受 ADR 的行為為依據。
基準會核對出廠設定與版本；改動這些值時需一併審查測試基準，不能容許「新舊預設都算通過」的過渡斷言一直留著。

| 類別 | 本版範圍 |
| --- | --- |
| 驗證環境 | Python 3.11、lock frozen、PyTorch 2.5.0+cu124、CUDA 12.4 與實際 NVIDIA GPU；Node 22 |
| 出廠預設 | MuseTalk、Whisper small、Silero、Edge TTS、llama.cpp／Gemma 4 E2B |
| 現行可選能力 | `models/llm/` 內的其他 GGUF、Google Cloud TTS、Ollama／已配置的 OpenAI-compatible 端點 |
| 對話能力 | 目前的回覆規則、看板、串流、輪次隔離、角色交接、控制台與舞台隔離 |
| 安全與維護 | 路由權限、來源與限制標示、資產回收、舊設定拒絕／安全遷移、依賴契約 |

Edge 的出廠設定不等於商用或離線場域的正式聲音選擇；各模型、聲音與服務的適用限制仍須依現有 notices
（`NOTICE`、[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md)）和實際用途處理。

### 必要基準

1. `uv lock --check` 與 `uv sync --frozen --check`；已安裝環境必須與選定 lock 群組一致。
2. 真實 CUDA tensor 運算，不只檢查套件名稱；沒有 CUDA 時直接失敗。
3. Ruff、Pyright、ESLint；保留各工具實際已啟用的範圍限制。
4. 品牌／來源聲明與離線整合稽核。
5. 六個產品領域的主要 Python 回歸，使用 `-m "not live"`，要求 **0 failure、0 skip**。
6. 前端測試使用 `CI=1`，缺 Chrome 必須失敗；要求 **0 failure、0 skip**。
7. 前端正式建置。

正式依賴 `npm audit --omit=dev` 仍是 advisory，結果會保存，尚未變更已決定前的阻擋政策。開發依賴審計問題另有紀錄，
安裝成功不代表安全審查完成。

不把固定案例總數當作成功定義：案例新增／刪除必須有行為與範圍理由。每次都保存 collection、JUnit、日誌、實際版本、
來源差異與 hash，供追查基準是否變動。

### 實機發行驗收

仍適用的真實環境檢查使用 `live` 標記，由主要回歸明確 deselect，不是執行後以 skip 當成通過。目前有真
`llama-server -h` 環境檢查、兩個已配置模型的看板契約，以及綠幕合成在本機 CPU 上的每幀時間預算；執行 live 時
缺少 binary 應失敗，模型路徑從設定取得（指令見〈常用指令〉的 `-m live` 一行）。

這些 live 檢查屬於當前版本，不足以取代實際選定模型的 CUDA 推理、WebRTC、插話／角色交接、感知首音延遲與視聽驗收。
這些發布門檻要另外保存實機證據，不能由本機主要基準的綠燈代替。

### `gpu` 標記與各層的 fake 引擎

需要 GPU、真實模型權重或本機模型伺服器的測試，統一標上 pytest marker `gpu`（在測試檔或測試函式上標
`@pytest.mark.gpu`，標記註冊在 `pyproject.toml`）。`pyproject.toml` 的 `addopts = '-m "not gpu"'` 讓預設的
`uv run --no-sync pytest`，以及 GitHub CI 的 pytest 步驟，都不執行它們；沒有 GPU、沒有模型權重的機器因此可以跑完整個
預設測試。目前標記的有兩個已配置模型的看板契約，以及真 `llama-server -h` 環境檢查，它們同時也是 `live`。

```bash
NOVA_AVATAR_LIVE_LLM_CONTRACT=1 uv run --no-sync pytest -m gpu   # 維護者在有 GPU 的機器執行
```

命令列的 `-m` 會取代 `addopts` 的選擇，所以 `-m gpu` 只跑這些測試，`-m "not live"` 仍不含它們（`gpu` 案例都屬於
`live`）。新增需要 GPU 或權重的測試時，直接在該測試（或整個模組的 `pytestmark`）標上 `gpu`，不要用 skip 當作通過。

核心的輪次、插話、角色交接與舞台閒置測試不依賴 GPU：它們經真正的 adapter 使用各層的 `fake` 引擎（STT
`asr.type: fake`、LLM `llm.engine: fake`、TTS `tts.type: fake`、數位人 `model.type: fake`），共用的測試輔助放在
`core/tests/session_fakes.py`（`FakeAvatar`、`fake_stt()`）、`core/tests/llm_fakes.py`、
`services/tts/tests/tts_fakes.py` 與 `core/tests/clock_fakes.py`。

### 本機執行

在 repository root 使用獨立環境，避免覆蓋場域正在使用的 `.venv`：

```bash
export UV_PROJECT_ENVIRONMENT="$PWD/.cache/ci-current-cu124"
uv lock --check
uv sync --frozen --python 3.11 --group dev --group ci --extra vad

# 已有 Node 22 時可直接執行；此命令也可明確選用 Node 22。
npm exec --yes --package=node@22 -- \
  uv run --no-sync python scripts/check-current-version.py
```

第一次需下載鎖定套件與 CUDA 函式庫。`playwright-core` 不附 Chrome，前端畫面測試需已安裝 Chrome，或透過
`CHROME_PATH` 指向可用執行檔。

逐步執行可加 `--stage environment|static|integration|python|web|build`，每次仍先核對來源、版本與 CUDA 前置，
再只執行指定階段；不把單階段成功當完整基準通過。也可用 `--output` 指定尚不存在的紀錄目錄，避免覆寫既有結果。

預設結果保存在本機的 `.scratch/current-version-baseline/<run>/`，含 `result.json`、`source-sha256.json`、
來源 HEAD／差異、各命令與日誌、Python JUnit 和 `sha256.json`。目前工作若尚未提交，以 HEAD 加 diff 及檔案 hash 表達，
不冒充乾淨 commit。

### 清理時必須保留的測試

- 舊模型名稱若只是 catalog／程序所有權的假資料，改為中性 fixture 名稱並保留行為驗證；不再把特定模型實體檔當依賴
  （例如層數檢查改用最小 GGUF fixture 驗證通用 `block_count` parser），也不列成 optional skip。
- 舊設定遷移／拒絕、適用來源 notices、Wav2Lip **Research / Non-commercial** 限制紀錄，以及現行 CPU 子元件的契約仍然相關；
  不能只按字串或檔案年齡刪除。
- 安全、資料安全、授權標示、設定遷移、供應鏈固定版本相關測試，綁定歷史 bug 修正的回歸測試，以及天氣關鍵字、
  數字讀法、corpus 路徑攻擊、SSRF 等參數表都保留；這些參數表的每一列都對應不同的規則、邊界或攻擊方式。
- 需要主機 binary 的檢查列為 `live` 前置，不混入自足主要回歸，也不用 mock 冒充可執行性；依硬體而定的時間預算同樣列
  `live`。缺少 ffmpeg、ruff、uv 是失敗，不是 skip。
- 預設值測試斷言「寫出的預設值必須等於 `StageConfig`」這類行為關係；YAML、TOML、prompt 片語只斷言行為相關的部分，
  版本號交給基準 JSON。
- 歷史測試結果原樣保留，包含舊模型 skip；它們是當時證據，不是本版允許清單。

已移除、不在本版範圍的引擎與元件（舊路由器、舊看板標記、LFM 2.5 路徑、reply_streaming 未接線元件、UltraLight、
ER-NeRF、TalkingGaussian、Wav2Lip、FunASR、BreezyVoice 與其參考音訊庫）連同測試一併刪除。Wav2Lip 的非商用限制紀錄保留在
[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) 與 `third_party/licenses/`；舊設定仍可載入，仍選 `funasr` 時改用
faster-whisper `small`、仍選 `breezyvoice` 時改用 Edge TTS 並提示，兩者都有測試涵蓋。
