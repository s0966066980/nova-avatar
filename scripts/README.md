<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# scripts

跨層的安裝、啟動、設定、量測與 CI 腳本。只屬於單一層的腳本放在該層的 `scripts/`
（`services/tts/scripts/`、`services/llm/scripts/`、`avatar/scripts/`）。

## 用途

- 一律從專案根目錄以 `bash scripts/<name>.sh` 或 `uv run python scripts/<name>.py` 執行。
- 不放業務邏輯；腳本呼叫各層的公開介面。

## 安裝與啟動

| 腳本 | 用途 |
| --- | --- |
| `setup-env.sh` | 以 uv 建立 Python 環境，安裝 MuseTalk／OpenMMLab 與前端依賴；可重跑 |
| `create_ssl_certs.sh` | 建立 HTTPS 憑證到 `ssl_certs/`（有 mkcert 時用本機 CA，否則自簽；已有憑證會保留） |
| `start-all.sh` | 建置前端、必要時先啟動 RAGFlow，再啟動後端；`Ctrl+C` 停止 |
| `start-backend.sh`、`start-frontend.sh` | 分開啟動後端／建置或開發前端（`--dev`） |
| `start-kiosk.sh` | 以全螢幕瀏覽器開啟場域舞台（`?kiosk=1`） |
| `process-control.sh` | 啟動腳本共用的程序管理，只終止屬於本專案目錄的程序 |
| `musetalk_weights.py` | 下載並以 SHA-256 驗證 MuseTalk 權重（由 `avatar/scripts/download_musetalk_weights.sh` 呼叫） |

## 設定與遷移

| 腳本 | 用途 |
| --- | --- |
| `configure-admin.py` | 設定控制台管理者密碼，只存 scrypt hash 到 `config/admin.env` |
| `migrate-pc-conversations.py` | 套用 15／60／30 秒與 Whisper small／auto 的對話預設，先備份原設定 |

## 檢查與量測

| 腳本 | 用途 |
| --- | --- |
| `check-integration.py` | 離線的授權、品牌與整合稽核；`--smoke` 另測設定的 LLM 與 Edge TTS |
| `check-current-version.py` | 在本機執行目前版本測試基準並保存證據，見 [tests/README.md](../tests/README.md) |
| `generate_openapi.py` | 由 `contracts/` 產生（或 `--check` 驗證）OpenAPI 文件 |
| `ci_select_tests.py` | 依變更的檔案選出 CI 要跑的測試資料夾 |
| `measure_first_audio.py` | 以真實 WebRTC 量測首音延遲（需關閉舞台頁，只在場域主機執行） |
| `run_voice_soak.py`、`run_role_soak.py` | 語音回合與角色交接的真實 WebRTC 長跑，只保存數值不保存內容 |
| `replay_voice_baseline.py` | 決定性的語音回合重播，輸出不含內容的 SLO JSON |
| `benchmark-prewarm.py` | 比較預熱關閉／開啟的新後端程序 |

## 測試

`tests/` 內有啟動腳本、授權與 CI 選擇器的測試：

```bash
uv run --no-sync pytest tests
```
