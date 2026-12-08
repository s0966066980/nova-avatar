<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# Jetson AGX Orin Docker Compose 正式部署指南

本文依據 [ADR-0024](adr/0024-jetson-docker-deployment.md) 說明 Nova Avatar 在 **NVIDIA Jetson AGX Orin**（ARM64、L4T R39、SM 8.7、CUDA 13）上的標準正式部署流程。領域詞彙以 [CONTEXT.md](../CONTEXT.md) 為準。

> [!IMPORTANT]
> 本文件確立 **Docker Compose 單一應用容器**為 `jetson-orin` 分支的正式部署標準。
> 既有裸機 `systemd --user`（`integrations/systemd/nova-avatar.service` 與 `scripts/jetson-service.sh`）已標示為棄用（Deprecated），僅留供既有機器平滑過渡。

---

## 1. 建置機與目標機職責分離

為達成「**目標機零編譯**」並避免跨機環境漂移，正式交付切分為兩種角色：

| 角色 | 職責 | 所需環境 | 不需具備 |
| --- | --- | --- | --- |
| **建置機（Build Orin）** | 透過 Multi-stage [Dockerfile](../Dockerfile) 建置前端 `web/dist/`、編譯 SM 8.7 `CTranslate2` 與 `llama-server`，輸出預建 ARM64 映像並推送至私有 Registry 或匯出離線 `.tar.gz` | Docker + BuildKit、Git、網路（拉取基礎映像與套件） | 客戶端機密憑證、客戶端資料 |
| **目標機（Target Orin）** | 載入預建映像、初始化 `/srv/nova-avatar/` 宿主目錄、放入模型權重與**伺服器端憑證隔離**機密，執行 `docker compose --env-file .env.docker up -d` | Docker Engine、Docker Compose v2、NVIDIA Container Runtime | `cmake`、`ninja`、`nvcc`、Node.js、`uv` 或原始碼編譯鏈 |

### 單容器與生命週期分層原則

- **單一應用容器保留 Owned llama-server**：後端與 `llama-server` 執行檔共處於 `nova-avatar` 容器內，沿用 `:8080` 對話 LLM 與 `:11437` 按需純 CPU **嵌入模型**（`-ngl 0`）以及內嵌 Haystack + Qdrant 知識庫（[ADR-0022](adr/0022-use-embedded-haystack-qdrant-knowledge.md)）。容器固定使用 `network_mode: host`、`runtime: nvidia`、`init: true`、`restart: unless-stopped` 與 `stop_grace_period: 30s`，確保 WebRTC（`aiortc`）動態 UDP ICE/DTLS/SRTP 媒體埠直通，且 `SIGTERM` 可正常關閉 **Owned llama-server** 子程序。
- **映像內不可變層**：程式碼、`web/dist/`、`.venv`、`llama-server` 與**出廠預設設定**（`config/config_*.yaml`）封裝於映像內；**切勿**將整個 `/app/config` 掛載覆蓋。
- **宿主外掛可變層**：大型權重、硬體快取、客戶資料、**執行期覆蓋設定**、**伺服器端憑證隔離**機密與單機 HTTPS 憑證統一收斂至宿主單一根目錄（預設 `/srv/nova-avatar/`）。

---

## 2. 雙映像目標建置與交付（建置機）

[Dockerfile](../Dockerfile) 提供兩個正式運行目標：

| 目標（`--target`） | 預設映像標籤 | 適用情境 | 說明 |
| --- | --- | --- | --- |
| `runtime-core`（預設） | `nova-avatar:jetson-core` | Phase A 商用基線（**預錄呈現**） | 包含前端 `web/dist/`、CUDA `CTranslate2`（`faster-whisper`）、Silero VAD、`Owned llama-server`、Haystack + Qdrant 知識庫與完整舞台／控制台 |
| `runtime-realtime`（選用） | `nova-avatar:jetson-realtime` | MuseTalk 即時嘴型 | 基於 `runtime-core` 追加 `--extra musetalk` 依賴；強綁定硬體與 TensorRT 版本的 `.engine` 快取一律外掛於 `cache/`，不打包進映像 |

### 使用 `scripts/docker-build-export.sh` 建置

```bash
# 1. 建置預設商用基線（預錄呈現）
bash scripts/docker-build-export.sh --target runtime-core --tag nova-avatar:jetson-core-v1.0.0

# 2. 若需 MuseTalk 即時嘴型，改建置 runtime-realtime
bash scripts/docker-build-export.sh --target runtime-realtime --tag nova-avatar:jetson-realtime-v1.0.0

# 可用 --jobs 控制 native-builder 編譯並行數（預設 8）
bash scripts/docker-build-export.sh --target runtime-core --jobs 4
```

### 交付方式 A：離線 Tarball（無網路／隔離機房）

```bash
# 建置機：建置並匯出壓縮檔
bash scripts/docker-build-export.sh \
  --target runtime-core \
  --tag nova-avatar:jetson-core-v1.0.0 \
  --export dist/nova-avatar-jetson-core-v1.0.0.tar.gz

# 將 .tar.gz、compose.yaml、.env.docker.example、scripts/docker-init-host.sh 複製至目標機

# 目標機：匯入映像
gunzip -c nova-avatar-jetson-core-v1.0.0.tar.gz | docker load
```

### 交付方式 B：私有 Container Registry

```bash
# 建置機：標記並推送
docker tag nova-avatar:jetson-core-v1.0.0 registry.example.com/nova/nova-avatar:jetson-core-v1.0.0
docker push registry.example.com/nova/nova-avatar:jetson-core-v1.0.0

# 目標機：拉取映像（或在 .env.docker 指定完整 Registry 標籤後執行 docker compose pull）
docker pull registry.example.com/nova/nova-avatar:jetson-core-v1.0.0
```

---

## 3. 目標機宿主目錄初始化與資產準備

### 3.1 初始化 `/srv/nova-avatar/`

在目標機執行 [scripts/docker-init-host.sh](../scripts/docker-init-host.sh)（可傳入自訂根目錄路徑，預設為 `/srv/nova-avatar`）：

```bash
sudo mkdir -p /srv/nova-avatar && sudo chown "$USER:$USER" /srv/nova-avatar
bash scripts/docker-init-host.sh /srv/nova-avatar
```

腳本會建立七個子目錄、將 `secrets/` 權限鎖定為 `700`，並輸出資產與憑證檢查清單：

| 宿主子目錄 | 容器掛載點 | 權限 | 生命週期與用途 |
| --- | --- | --- | --- |
| `models/` | `/app/models` | `ro` | 大型唯讀權重（`whisper-small/`、`knowledge/` 嵌入模型、`musetalk/` 等） |
| `llama/` | `/app/llama` | `ro` | GGUF 對話模型權重（如 `gemma-4-E2B_q4_0-it.gguf` 與 `mmproj`） |
| `cache/` | `/app/.cache/jetson` | `rw` | 硬體綁定快取（`NOVA_AVATAR_CACHE_DIR`，如 `musetalk-unet-fp16.engine`、`taesd/`） |
| `data/` | `/app/data` | `rw` | 數位人與預錄素材（`avatars/`）、舞台背景（`backgrounds/`）、Qdrant 向量索引（`knowledge/`） |
| `state/` | `/app/state` | `rw` | **執行期覆蓋設定**（`NOVA_AVATAR_STATE_DIR`：`runtime_overrides.yaml`、`knowledge_settings.yaml`） |
| `secrets/` | `/app/secrets` | `ro`（宿主 `700`） | **伺服器端憑證隔離**機密（`NOVA_AVATAR_SECRETS_DIR`，拒絕 symlink） |
| `ssl_certs/` | `/app/ssl_certs` | `ro` | 單機裝置信任 HTTPS 憑證（`localhost.crt`、`localhost.key`、`rootCA.crt`） |

### 3.2 同步模型權重、素材與 `.engine` 快取

- **對話 LLM 與視覺投影**：將 `.gguf` 檔案同步至 `/srv/nova-avatar/llama/`。
- **語音辨識與知識庫嵌入模型**：將 Whisper 模型放至 `/srv/nova-avatar/models/whisper-small/`；由於容器內 `/app/models` 以唯讀（`:ro`）掛載，選用的**嵌入模型**（如 `bge-m3` GGUF）必須預先於宿主機同步至 `/srv/nova-avatar/models/knowledge/`，不可於啟動後由控制台下載。
- **角色與預錄素材**：將角色與背景目錄同步至 `/srv/nova-avatar/data/avatars/` 與 `/srv/nova-avatar/data/backgrounds/`。
- **MuseTalk 與 TensorRT `.engine`（僅 `runtime-realtime`）**：將 MuseTalk 權重放至 `/srv/nova-avatar/models/musetalk/`；該目標機對應 TensorRT 版本建置的 `musetalk-unet-fp16.engine` 與 `taesd/` 放至 `/srv/nova-avatar/cache/`（避免跨不同 TensorRT／JetPack 版本共用 `.engine`）。

### 3.3 配置伺服器端憑證隔離機密

將實際用到的外部服務金鑰放至 `/srv/nova-avatar/secrets/`（權限建議目錄 `700`、檔案 `600`），**所有機密檔必須為一般檔案（regular file），系統會拒絕符號連結（symlink）**：

- `/srv/nova-avatar/secrets/cwa.env`（中央氣象署 API，範本見 `config/cwa.env.example`）
- `/srv/nova-avatar/secrets/google_tts.env` 與 `/srv/nova-avatar/secrets/google-tts-sa.json`（opt-in Google Cloud TTS，範本見 `config/google_tts.env.example`）
- `/srv/nova-avatar/secrets/llm.env`（opt-in 雲端對話模型，範本見 `config/llm.env.example`）

詳細申請與欄位格式見 [API 申請與匯入教學](api-setup-guide.md)。

### 3.4 準備單機 HTTPS 憑證

跨裝置開啟麥克風與 WebRTC 需使用受信任的 HTTPS 憑證。可在目標機或交付環境以 [scripts/create_ssl_certs.sh](../scripts/create_ssl_certs.sh) 產生多 SAN 憑證後放入 `/srv/nova-avatar/ssl_certs/`，並依 [https-device-trust.md](https-device-trust.md) 在客戶端裝置匯入 `rootCA.crt`。

---

## 4. 啟動、驗證與日常維運

```bash
# 1. 建立本機環境檔（不入 Git）
cp .env.docker.example .env.docker
# 依需求編輯 .env.docker（設定 NOVA_IMAGE、NOVA_CONFIG_FILE、NOVA_HOST_ROOT 等）

# 2. 檢查 Compose 設定展開是否正確
docker compose --env-file .env.docker config

# 3. 啟動容器
docker compose --env-file .env.docker up -d

# 4. 觀察啟動日誌與健康檢查
docker compose --env-file .env.docker logs -f nova-avatar
curl -sk https://127.0.0.1:8010/health
```

> 若需保護控制台（**管理者驗證邊界**），請於 `.env.docker` 或啟動環境提供 `NOVA_ADMIN_PASSWORD`。
> 容器啟動時 `scripts/docker-entrypoint.sh` 會驗證必要掛載目錄、`web/dist` 與 CUDA 推論自檢（除錯時可暫設 `NOVA_SKIP_CUDA_CHECK=1` 跳過），確認就緒後 `healthcheck` 會回報 `healthy`。

---

## 5. 映像升級與回滾流程

由於模型權重（`models/`、`llama/`）、客戶資料（`data/`）、**執行期覆蓋設定**（`state/`）與機密（`secrets/`）皆外掛於 `/srv/nova-avatar/`，升級與回滾皆不需重傳權重或覆蓋客戶設定：

### 升級至新版本

```bash
# 1. 載入新映像（離線 tarball 或 registry pull）
gunzip -c nova-avatar-jetson-core-v1.1.0.tar.gz | docker load
# 或：docker pull registry.example.com/nova/nova-avatar:jetson-core-v1.1.0

# 2. 更新 .env.docker 中的 NOVA_IMAGE 為新版本標籤，再重建容器
docker compose --env-file .env.docker up -d

# 3. 驗證健康端點回報 ready: true
curl -sk https://127.0.0.1:8010/health
```

### 快速回滾至前一版本

```bash
# 1. 將 .env.docker 中的 NOVA_IMAGE 改回前一穩定版本標籤（例如 nova-avatar:jetson-core-v1.0.0）
# 2. 重新套用 Compose（自動平滑停止舊容器並以舊映像啟動）
docker compose --env-file .env.docker up -d

# 3. 驗證健康端點與日誌
curl -sk https://127.0.0.1:8010/health
docker compose --env-file .env.docker logs --tail 100 nova-avatar
```

---

## 6. 本機開發環境遺留目錄清理指引

若此 Jetson 主機曾由舊版裸機移植或測試過其他環境，專案目錄內可能殘留舊虛擬環境與建置備份（`.dockerignore` 已預設排除，但仍會佔用磁碟空間）。確認不再需要後可於專案根目錄手動清理：

```bash
# 先檢視待清理之遺留目錄與空間佔用
du -sh .venv-x86-backup-* .venv-qwen-speech .cuda-toolkit 2>/dev/null || true

# 確認無誤後移除（請勿刪除正在使用中的 .venv、models/、llama/ 或 data/）
rm -rf .venv-x86-backup-* .venv-qwen-speech .cuda-toolkit
```

若機器原本透過已棄用的 `systemd --user` 常駐執行，切換至 Docker Compose 前請先停用舊服務避免 `:8010` 埠口衝突：

```bash
bash scripts/jetson-service.sh stop
bash scripts/jetson-service.sh uninstall
```
