<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

---
status: retired
---

> [!NOTE]
> **2026-12-14 已停用**：已移除專案內的 Docker / Compose 部署層（`Dockerfile`、`compose.yaml`、`scripts/docker/` 等），回復直接使用本機環境與 `bash scripts/dev/start-jetson.sh`（開發雙埠或 `--prod` 單一入口）啟動。

# Jetson AGX Orin 採單一應用容器與生命週期分層之 Docker 部署標準

為提升多台 Jetson AGX Orin（ARM64、L4T R39、SM 8.7）商業交付的可重現性與版本升級速度，並消除目標機端手動編譯 `CTranslate2`／`llama.cpp` 與環境漂移問題，`jetson-orin` 分支正式以 **Docker Compose 單一應用容器**作為標準正式部署路徑，逐步取代裸機 `systemd` 服務與本機環境安裝腳本，並遵循以下邊界：

1. **純 ARM64 Jetson 目標與預建映像交付**：`jetson-orin` 分支不再維護 x86_64 GPU 依賴與安裝路徑。由建置機透過 Multi-stage build 預先產出 ARM64 映像（`web-builder` 產出 `web/dist/`、`native-builder` 編譯 SM 8.7 `CTranslate2` 與 `llama-server`），再經私有 Registry 或離線 tarball 交付；目標 Orin 端零編譯，僅透過 `docker compose up -d` 啟停。
2. **單一應用容器並保留 Owned llama-server**：後端與 `llama-server` 執行檔共處同一容器，沿用既有 **Owned llama-server**（`:8080` 對話 LLM 與按需純 CPU `:11437` **嵌入模型**）及內嵌 Haystack + Qdrant 知識庫（見 ADR-0022），確保控制台動態切換 GGUF 模型、依統一記憶體動態估算 GPU 層數與按需回收記憶體的行為完全不變。
3. **雙映像目標（Core／Realtime）**：預設商業映像（`runtime-core`）聚焦**預錄呈現**與完整語音、LLM、知識庫、演播場景管線；MuseTalk 即時嘴型依賴另置於選用目標（`runtime-realtime`）。強綁定硬體與 TensorRT 版本的 `.engine` 快取檔一律外掛，不打包進映像。
4. **依生命週期分離映像與宿主資料根目錄**：程式碼、`web/dist/`、`.venv`、`llama-server` 與不可變的**出廠預設設定**（`config/config_*.yaml`）隨映像封裝；所有跨版本資產與部署狀態統一收斂至目標機單一宿主根目錄（如 `/srv/nova-avatar/`），明確切分為唯讀大型權重（`models/`、`llama/`）、硬體快取（`cache/`）、可讀寫資料（`data/`）、**執行期覆蓋設定**（`state/`：`runtime_overrides.yaml`、`knowledge_settings.yaml`）、**伺服器端憑證隔離**機密（`secrets/`，維持非 symlink 規則或以環境變數注入）與單機 HTTPS 憑證（`ssl_certs/`）。
5. **宿主網路與執行緒邊界**：因 WebRTC（`aiortc`）需動態 UDP ICE/DTLS/SRTP 媒體埠，單機 Jetson 正式容器固定採 `network_mode: host`、NVIDIA Container Runtime，並沿用 `OMP_NUM_THREADS=1` 等 CPU 執行緒限制與 `restart: unless-stopped`。

## Considered Options

- **維持裸機 `systemd`＋`scripts/setup-jetson.sh`**：每台新機皆須具備完整編譯鏈與數十分鐘現場編譯，且本機 `CTranslate2` rpath 與系統套件易隨時間漂移，不利多機交付與版本回滾。
- **將 `llama-server` 拆為獨立 Docker Compose 服務**：後端將失去 **Owned llama-server** 的程序所有權，無法在控制台直接切換 GGUF 模型或按需啟停 CPU 嵌入服務，並增加 Jetson 統一記憶體常駐負擔。
- **將模型權重或整個 `config/` 目錄直接打進映像／整包掛載**：模型（~30 GB）入映像會讓版本更新成本過高；整包掛載 `config/` 則會在升級映像時以舊宿主檔案覆蓋新版的**出廠預設設定**。
- **採 Docker Bridge NAT 轉發 WebRTC 埠**：需手動維護大範圍 UDP 埠映射與 ICE 位址宣告，在單機 Jetson 場域徒增連線除錯成本。

## Consequences

- 後端設定載入與持久化路徑須支援將**執行期覆蓋設定**與機密檔從 `config/` 分離至獨立掛載路徑，避免與映像內**出廠預設設定**互相覆蓋。
- `CTranslate2` 在 `native-builder` 內編譯時須改用容器內標準庫路徑（不再寫死開發者家目錄 `rpath`）。
- `jetson-orin` 分支清除 x86/cu124 分支後，與 `main` 分支若日後雙向合併需留意 `pyproject.toml` 與 `uv.lock` 差異；本決策不影響 `main` 分支既有紀錄。
- 模型與資產包透過獨立於映像的同步／離線安裝流程佈署，映像升級與回滾不再動到客戶資料與權重。
