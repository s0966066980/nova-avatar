<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# Nova Avatar API 申請與匯入教學

本指南整理 Nova Avatar 所有外部與選用 API（包含 **Google Cloud TTS**、**中央氣象署 CWA OpenData** 與 **LLM／嵌入服務**）的申請步驟、設定檔匯入方式與安全驗證流程。

> [!IMPORTANT]
> **秘密防漏原則**：所有憑證檔（`config/google_tts.env`、`config/google-tts-sa.json`、`config/cwa.env`、`config/llm.env`、`config/runtime_overrides.yaml`）皆已被 `.gitignore` 排除。請勿將任何 API Key、Service Account JSON 或私鑰提交至 Git，亦不可在瀏覽器端暴露伺服器憑證。

---

## API 與憑證總覽

| API／服務 | 性質 | 設定方式（優先順序由高至低） | 用途說明 |
| --- | --- | --- | --- |
| **Google Cloud TTS** | 選用（opt-in，商用可選） | 環境變數 `NOVA_GOOGLE_TTS_CREDENTIALS` / `GOOGLE_APPLICATION_CREDENTIALS` 或 `config/google_tts.env` | 四語系雲端語音合成（`zh-TW`／`en-US`／`ja-JP`／`ko-KR`）與 `/v1/voices` 聲線清單 |
| **中央氣象署 CWA OpenData** | 選用（內建天氣工具） | 環境變數 `NOVA_CWA_API_KEY`（或 `CWA_API_KEY`）或 `config/cwa.env` | 台灣各縣市／鄉鎮市區即時天氣與預報查詢 |
| **LLM 語言模型 API（本機或雲端 API）** | 預設本機免金鑰；雲端 opt-in | 環境變數（如 `NOVA_GEMINI_API_KEY`、`NOVA_GROQ_API_KEY`）或 `config/llm.env`（僅限伺服器端，見 [ADR-0023](adr/0023-allow-credentialed-cloud-llm-via-openai-api.md)）；端點與模型名稱保存於 `config/runtime_overrides.yaml` | 預設連接本機 `llama-server`（`config_jetson*.yaml`／`config_commercial.yaml`）或 Ollama（`config.yaml`），亦可切換 Gemini／Groq／OpenRouter／Cerebras／Mistral／DeepSeek／OpenAI／自訂端點 |
| **知識庫嵌入服務 API** | 預設本機免金鑰 | 本機按需啟動 `llama-server --embedding`；進階覆蓋可用 `NOVA_EMBEDDING_URL` 等環境變數 | 供 Haystack + Qdrant 計算文件與查詢向量 |
| **Edge TTS** | 出廠預設（僅限 POC） | 免金鑰（直接使用 `edge-tts` 套件） | 僅限內部 POC 評估，對外商用須改用 `MeloTTS`／`MagpieTTS`／Google Cloud TTS 等合規引擎 |

---

## 一、Google Cloud TTS API 申請與匯入

Nova Avatar 的 Google Cloud TTS 採 **伺服器端 Service Account JSON + JWT OAuth2** 驗證（見 [ADR-0021](adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)），**不支援**也不應使用公開瀏覽器 API Key（`AIza...`）。

### 步驟 1：建立 GCP 專案並啟用帳單與 API

1. 登入 [Google Cloud Console](https://console.cloud.google.com/)，建立新專案或選擇現有專案（記下 **專案 ID**，例如 `your-project-id`）。
2. 前往 **Billing（帳單）**，確認該專案已連結有效的 **Billing Account（帳單帳戶）**（Google Cloud TTS 需要啟用帳單才能呼叫，但每月享有官方免費額度：`Standard`／`WaveNet` 各 400 萬字元、`Neural2`／`Polyglot`／`Chirp 3: HD`／`Studio` 各 100 萬字元）。
3. 前往 **APIs & Services（API 和服務）→ Library（程式庫）**，搜尋並啟用：
   - **Cloud Text-to-Speech API**（`texttospeech.googleapis.com`）

### 步驟 2：建立 Service Account 與下載 JSON 金鑰

1. 前往 **IAM & Admin（IAM 與管理）→ Service Accounts（服務帳戶）**，點選 **Create Service Account**：
   - 輸入名稱（例如 `nova-avatar-tts`）並點選建立。
   - 僅需呼叫 Cloud Text-to-Speech API 時，不需授予寬泛的 Owner／Editor 權限。
2. 建立完成後點進該 Service Account，切換至 **Keys（金鑰）→ Add Key → Create new key**，選擇 **JSON** 格式並下載。

### 步驟 3：匯入憑證至 Nova Avatar 伺服器

1. 將下載的 JSON 檔案放到伺服器本機（建議路徑為 `config/google-tts-sa.json`，**禁止使用 symlink**）並鎖定權限：

```bash
chmod 600 config/google-tts-sa.json
```

2. 從範本建立設定檔 `config/google_tts.env`並鎖定權限：

```bash
cp config/google_tts.env.example config/google_tts.env
chmod 600 config/google_tts.env
```

3. 編輯 `config/google_tts.env`，填入 Service Account JSON 路徑（相對於專案根目錄或絕對路徑皆可）：

```env
NOVA_GOOGLE_TTS_CREDENTIALS=<path/to/google-tts-sa.json>
```

> [!TIP]
> 也可以不寫入 `config/google_tts.env`，改在啟動服務時以環境變數傳入 `NOVA_GOOGLE_TTS_CREDENTIALS` 或 `GOOGLE_APPLICATION_CREDENTIALS`（環境變數優先權高於 `config/google_tts.env`）。

### 步驟 4：在控制台驗證 Google Cloud TTS

1. 重新啟動後端服務後，開啟控制台 **設定 → 語音互動 → 語音合成（TTS）**。
2. 將「TTS 語音合成引擎」切換為 **Google Cloud TTS**：
   - 確認畫面上方顯示 **「伺服器端憑證已就緒」**。
   - 點擊 **「重新載入聲線」** 可從 `/v1/voices` 取得最新四語系清單（`zh-TW`、`en-US`、`ja-JP`、`ko-KR`）。
   - 分別選定各語系聲線，點擊「儲存並套用設定」完成試聽。

> [!TIP]
> 本機額度護欄與 BigQuery 帳單自動對帳已於 2026-12-07 移除（見 [ADR-0021](adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)）。用量監控與預算上限請直接於 **Google Cloud Console → Billing → Budgets & alerts** 設定。

---

## 二、中央氣象署 CWA OpenData API 申請與匯入

供對話過程中查詢台灣即時天氣與預報（預設一般對話為 0 ms 額外延遲，僅於判定為氣象意圖時呼叫）。

### 步驟 1：申請 CWA 會員授權碼

1. 前往 [中央氣象署開放資料平臺（CWA OpenData）](https://opendata.cwa.gov.tw/) 註冊並登入會員。
2. 進入會員中心取得個人 **API 授權碼**（格式通常為 `CWA-XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX`）。

### 步驟 2：匯入授權碼至 `config/cwa.env`

1. 從範本建立 `config/cwa.env` 並設定權限：

```bash
cp config/cwa.env.example config/cwa.env
chmod 600 config/cwa.env
```

2. 編輯 `config/cwa.env`，填入授權碼：

```env
NOVA_CWA_API_KEY=<your-cwa-api-key>
```

> 亦可改由環境變數 `NOVA_CWA_API_KEY`（或 `CWA_API_KEY`）提供。

### 步驟 3：在控制台啟用與測試

1. 開啟控制台 **設定 → 知識庫與擴充能力 → 場域氣象查詢**。
2. 啟用天氣工具、設定場域預設縣市與鄉鎮市區，點擊 **「測試查詢」** 確認回傳正常溫度與天氣現象，最後儲存設定。
3. **授權注意**：使用時須保留「交通部中央氣象署」來源標註，對外商業部署請依 OGDL v1.0、氣象法與 CWA 使用條款申請並使用正式授權金鑰。

---

## 三、LLM 語言模型與知識庫嵌入服務 API

### 1. 本機預設 LLM（Owned llama.cpp，免申請金鑰）

Jetson 與商業審查設定檔（`config/config_jetson.yaml`、`config/config_commercial.yaml`）預設由後端自動啟動管理本機 `llama-server`（`http://127.0.0.1:8080/v1`），不需要外部 API Key；`config/config.yaml` 預設使用本機 Ollama（`http://localhost:11434/v1`、`qwen3.5:4b`）。對外商業交付基線仍固定使用本機 `Gemma-4-E2B`。

### 2. 雲端 OpenAI 相容 LLM（opt-in，採伺服器端 `config/llm.env` 憑證隔離）

Nova Avatar 已將雲端對話後端整合於單一 OpenAI 相容端點與 8 組內建預設（見 [ADR-0023](adr/0023-allow-credentialed-cloud-llm-via-openai-api.md)）。**所有 API Key 僅能透過 OS 環境變數或伺服器本機 `config/llm.env` 設定（拒絕 symlink），控制台不提供瀏覽器金鑰輸入，也不會將雲端金鑰寫入 `config/runtime_overrides.yaml`。**

#### 常用雲端 LLM 與免費額度選擇指南

| 預設 ID | 供應商 | 免費額度 / 特色 | 推薦預設模型 | 對應環境變數 | 隱私與授權提醒 |
| --- | --- | --- | --- | --- | --- |
| `gemini` | **Google Gemini (AI Studio)** | 免信用卡免費層；長 Context 且支援圖片／PDF 多模態附件 | `gemini-2.5-flash`、`gemini-3-flash` | `NOVA_GEMINI_API_KEY` | 免費層提示詞可能用於改善 Google 產品與訓練模型；商用／隱私需求須使用付費計費帳號 |
| `groq` | **Groq** | 免信用卡免費層（推論極快、首字延遲最低）；約 30 RPM / 1,000 RPD，受嚴格 TPM 上限限制 | `llama-3.3-70b-versatile`、`llama-3.1-8b-instant` | `NOVA_GROQ_API_KEY` | 高併發或長上下文容易觸發 429 速率上限 |
| `openrouter` | **OpenRouter** | 提供多種 `:free` 模型（約 20 RPM / 50 RPD；累計儲值達 $10 可放寬至 1,000 RPD） | `openrouter/free`、`google/gemini-2.5-flash-lite:free` | `NOVA_OPENROUTER_API_KEY` | 聚合平台上游路由條件與資料政策隨具體模型提供方而異 |
| `cerebras` | **Cerebras** | 免信用卡免費層；每日約 1M tokens 池與嚴格 RPM 限制 | `llama3.1-8b`、`llama-3.3-70b` | `NOVA_CEREBRAS_API_KEY` | 模型選項較精簡 |
| `mistral` | **Mistral** | Experiment 免費試驗方案（需手機驗證） | `mistral-small-latest`、`open-mistral-nemo` | `NOVA_MISTRAL_API_KEY` | Experiment 免費方案資料可用於模型訓練 |
| `deepseek` | **DeepSeek** | 按量計費（儲值依餘額與動態並發計費，無永久免費層） | `deepseek-chat`、`deepseek-reasoner` | `NOVA_DEEPSEEK_API_KEY` | 須預先儲值並依場域規範評估跨境雲端資料政策 |
| `openai` | **OpenAI** | 按量計費（無永久免費層，企業／商用隱私條款明確） | `gpt-4o-mini`、`gpt-4.1-mini` | `NOVA_OPENAI_API_KEY` | 需有效付款帳戶與餘額 |
| `custom` | **自訂 (OpenAI 相容)** | 連接私有 vLLM／LiteLLM／LM Studio 或其他相容代理 | 自行填入 | `NOVA_LLM_API_KEY`（選填） | 請輸入完整含版本路徑的 Base URL（例如 `http://host:port/v1`） |

#### 步驟 1：申請金鑰

- **Google Gemini (AI Studio)**：登入 [Google AI Studio](https://aistudio.google.com/) → **Get API key** → **Create API key**。
- **Groq**：登入 [Groq Console](https://console.groq.com/) → **API Keys** → **Create API Key**。
- **OpenRouter**：登入 [OpenRouter](https://openrouter.ai/) → **Keys** → **Create Key**（免費額度測試可選 `:free` 模型或 `openrouter/free`）。
- **Cerebras / Mistral / DeepSeek / OpenAI**：至各官方開發者控制台建立對應 API Key。

#### 步驟 2：匯入伺服器端 `config/llm.env`

1. 從範本建立設定檔並鎖定權限：

```bash
cp config/llm.env.example config/llm.env
chmod 600 config/llm.env
```

2. 編輯 `config/llm.env`，依需求填入對應供應商變數（可同時填寫多組方便在控制台快速切換）：

```env
NOVA_GEMINI_API_KEY=<your-gemini-api-key>
NOVA_GROQ_API_KEY=<your-groq-api-key>
# NOVA_OPENROUTER_API_KEY=...
# NOVA_CEREBRAS_API_KEY=...
# NOVA_MISTRAL_API_KEY=...
# NOVA_DEEPSEEK_API_KEY=...
# NOVA_OPENAI_API_KEY=...
# NOVA_LLM_API_KEY=...   # 供自訂端點或通用 fallback
```

> [!TIP]
> 載入優先順序為：**OS 環境變數 ＞ `config/llm.env`**。設定完成後不需填寫至任何 YAML。

#### 步驟 3：在控制台選擇並驗證切換

1. 開啟控制台 **設定 → 對話功能 → 模型與後端**。
2. 在後端選項卡片點選 **「雲端 API（OpenAI 相容）」**，選擇預設供應商（如 `Google Gemini (AI Studio)` 或 `Groq`）。
3. 確認「伺服器端金鑰狀態」顯示 **「已就緒」**，從推薦／遠端模型清單點選或手動輸入模型 ID（如 `gemini-2.5-flash`），點選右上角 **「套用模型」**。
4. 後端將即時發送一次極短連線探測驗證金鑰與模型有效後完成切換；若遇 `401/403`（金鑰無效）、`404`（模型 ID 錯誤）或 `429`（免費額度／速率達上限），會即時提示對應錯誤且保留原運作設定。

### 3. 知識庫嵌入服務（預設本機純 CPU，可選外部端點）

- **預設模式**：後端依需求自動啟動純 CPU `Owned llama-server --embedding`（`http://127.0.0.1:11437/v1`，`-ngl 0`），可直接在控制台 **設定 → 知識庫與擴充能力 → 知識庫工作台** 下載並切換 GGUF 嵌入模型，免申請外部金鑰。
- **外部嵌入 API（選用）**：若要改用外部 OpenAI 相容 `/v1/embeddings` 服務，請於啟動後端前設定以下環境變數（設定後控制台將鎖定本機模型切換以避免衝突）：

```bash
export NOVA_EMBEDDING_URL="https://your-embedding-endpoint/v1"
export NOVA_EMBEDDING_MODEL="your-model-name"
export NOVA_EMBEDDING_DIM="1024"
export NOVA_EMBEDDING_POOLING="cls"
export NOVA_EMBEDDING_API_KEY="your-embedding-api-key"
```

---

## 四、網路與管理邊界保護

內建應用程式層管理者密碼（`NOVA_ADMIN_PASSWORD`／`NOVA_ADMIN_SESSION_SECRET`）已移除；當服務暴露於非信任區網、Tailscale 或對外網路時，請透過 **區網隔離（防火牆／VPN）或反向代理驗證** 保護控制台與管理端點（`/api/settings`、`/api/knowledge/*` 等），並保留訪客舞台 `/stage.html` 之必要存取路徑。

---

## 五、驗證設定與秘密防漏檢查

完成所有 API 匯入後，請依序執行：

1. **檢查 Git 追蹤檔案無任何憑證或金鑰外洩**：

```bash
uv run python scripts/ops/check-integration.py
```

2. **檢查各 `.env` 與金鑰檔權限皆為僅擁有者可讀寫（`600`）**：

```bash
ls -la config/*.env config/*.json 2>/dev/null
```

---

## 常見問題排查

- **Google Cloud TTS 顯示 `credentials file not found`**：確認 `config/google_tts.env` 中的 `NOVA_GOOGLE_TTS_CREDENTIALS` 指向真實存在的 JSON 檔案路徑（不可為 symlink，且不可誤填 `AIza...` 字串）。
- **想檢視 Google Cloud TTS 本月實際用量或設定上限**：請前往 GCP **Billing → Reports**（篩選 `Cloud Text-to-Speech API`）或 **Budgets & alerts** 設定通知與預算；本機已不再內建額度帳本與 BigQuery 同步。
