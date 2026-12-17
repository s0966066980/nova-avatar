<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# config

設定檔與本機機密。後端啟動時載入 `config.yaml`，再以 `runtime_overrides.yaml`（控制台儲存的設定）
覆蓋；**以 `runtime_overrides.yaml` 的值為實際生效值**。

## 用途

- 這裡只放設定，不放程式。機密與使用者資料檔不進 git。
- 設定載入與驗證在 `core/nova_core/config/`；各層擁有自己的設定段落（`*/config_section.py`）。

## 檔案

| 檔案 | 進 git | 用途 |
| --- | --- | --- |
| `config.yaml` | 是 | 出廠預設：服務埠、SSL、允許的主機名稱、Avatar、VAD、STT、LLM 端點、TTS、字幕與回覆串流設定 |
| `config_musetalk.yaml`、`config_commercial.yaml` | 是 | 引擎專用與商業審查設定檔（商業審查設定檔只列授權可散布的元件） |
| `avatar_profiles.defaults.yaml` | 是 | 首次啟動建立主角色的預設 |
| `prompt_en.txt` | 是 | 英文系統提示詞範本 |
| `runtime_overrides.yaml` | **否** | 控制台儲存的設定，優先於 `config.yaml` |
| `avatar_profiles.yaml`（及 `.bak` 備份） | **否** | 數位人設定檔與角色組合 |
| `admin.env` | **否** | 管理者密碼的 scrypt hash，權限 0600；以 `scripts/configure-admin.py` 寫入 |
| `cwa.env` | **否** | 中央氣象署金鑰（`NOVA_CWA_API_KEY`）；以 `services/llm/scripts/configure-cwa.py` 寫入 |
| `brave.env` | **否** | Brave Search API 金鑰（`NOVA_BRAVE_API_KEY`）；以 `services/llm/scripts/configure-brave.py` 寫入 |
| `google_tts.env` | **否** | Google Cloud TTS 的憑證路徑（`NOVA_GOOGLE_TTS_CREDENTIALS`）或 API key，權限 0600；範本為 `google_tts.env.example`，以 `services/tts/scripts/configure-google-tts.py` 寫入 |
| `google-tts-sa.json` | **否** | Google Cloud TTS 的 service account 金鑰，權限 0600 |
| `knowledge_settings.yaml` | **否** | 各數位人的知識庫檢索範圍設定 |
| `pending_settings.json` | **否** | 等所有連線中斷後才套用的資源變更 |

另有 `data/tts_quota/google_tts_usage.json`（不在 `config/`，同樣不進 git）：Google TTS 每月字元用量帳本，用來擋住超額。

機密檔皆可用環境變數取代（見各檔註解與根目錄 [README](../README.md#首次設定)）。

## 注意

- 用 `git check-ignore -v config/<檔案>` 確認機密檔已被忽略，推送前再看一次 `git status`。
- 可用的 LLM 端點只能在 `config.yaml` 的 `llm.endpoints` 編輯，控制台只能選端點名稱。
- 切換 Avatar、STT 或 TTS 引擎前，先中斷目前的 WebRTC 會話。

## 測試

```bash
uv run --no-sync pytest core/tests -k config
uv run --no-sync python scripts/check-integration.py
```
