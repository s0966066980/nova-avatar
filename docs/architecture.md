<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# Nova Avatar 系統架構（Jetson AGX Orin 版）

本文說明 `jetson-orin` 分支的整體架構、一段對話如何流過各個元件，以及原始碼的對應位置。
用語以 [CONTEXT.md](../CONTEXT.md) 的定義為準，各項設計決定的理由見 [ADR](adr/)。

## 一句話概述

瀏覽器透過 WebRTC 把麥克風音訊送到後端；後端依序完成語音端點偵測、語音轉文字、
模型回答、語音合成與數位人渲染，再把影音、字幕和看板送回瀏覽器。
**整個對話輪次由伺服器單獨編排**（[ADR-0003](adr/0003-server-owned-conversation-turns.md)），
前端只負責收音、播放和顯示。

## 資料流

```mermaid
flowchart LR
    subgraph Browser["瀏覽器"]
        Mic["麥克風 / 文字與附件"]
        Console["Web 控制台<br/>/ (:8010 單一入口；開發 :3000)"]
        Stage["獨立舞台<br/>/stage.html"]
    end

    subgraph Backend["後端 (aiohttp + aiortc, port 8010)"]
        RTC["WebRTC 音軌與事件通道"]
        Session["VoiceTurnSession<br/>輪次編排與輪次隔離"]
        VAD["Silero VAD<br/>發話邊界"]
        STT["STT<br/>faster-whisper"]
        Gate["語音輸入品質閘門"]
        LLM["LLM 服務<br/>回覆規則與回覆協定"]
        TTS["TTS<br/>MagpieTTS / MeloTTS / Edge TTS / Google Cloud TTS"]
        Avatar["數位人渲染<br/>MuseTalk 即時嘴型"]
        Scene["演播場景合成<br/>綠幕色鍵去背與背景"]
    end

    subgraph Local["本機與外部選用服務"]
        Llama["llama.cpp<br/>CUDA llama-server"]
        Knowledge["本機知識庫 (選用)<br/>Haystack + Qdrant + CPU 嵌入"]
        Weather["中央氣象署 API (選用)<br/>兩階段輕量天氣閘門"]
        OCR["附件分析<br/>PDF 轉頁、OCR、視覺模型"]
    end

    Mic --> RTC
    RTC --> VAD --> STT --> Gate --> Session
    Session --> LLM
    LLM <--> Llama
    LLM -. 檢索輔助回答 .-> Knowledge
    LLM -. 天氣查詢 .-> Weather
    LLM -. 對話附件 .-> OCR
    LLM --> TTS --> Avatar --> Scene --> RTC
    Session -. 發話狀態事件 .-> RTC
    RTC --> Console
    RTC --> Stage
```

重點：

1. **使用者發話串流**：免按對話可收音期間，瀏覽器持續送出麥克風音軌，
   由伺服器上的 Silero 判定發話邊界（[ADR-0002](adr/0002-server-side-streaming-silero-vad.md)）。
2. **語音輸入品質閘門**：依有效發話時長、音量與可用信心分數，丟棄無效音訊或不可靠的轉寫；
   被丟棄的輸入不建立使用者訊息、不呼叫模型、也不寫入對話歷史。
3. **發話狀態事件**：數位人開始或停止輸出回覆語音時，由伺服器主動推送，
   作為**收音暫停**與恢復的依據（[ADR-0001](adr/0001-push-avatar-speaking-state-over-webrtc.md)）。
4. **預設不保留麥克風原始音訊**：對話麥克風串流僅作即時辨識使用（[ADR-0004](adr/0004-do-not-retain-microphone-audio-by-default.md)）。
5. **`:8010` 單一入口與單一活躍舞台**：正式 Server 模式僅透過 `:8010` 提供靜態 `web/dist`、HTTP API 與 WebRTC；`max_session: 1` 搭配跨裝置接管通知防止搶線，會話由 `session_guard` 保護（[ADR-0020](adr/0020-single-active-stage-takeover-and-session-guard.md)）。

## 對話輪次的生命週期

```mermaid
sequenceDiagram
    participant U as 使用者
    participant S as 伺服器輪次編排
    participant M as STT / LLM / TTS
    participant A as 數位人
    U->>S: 使用者發話串流
    S->>S: Silero 判定說完，開始對話輪次
    S->>M: 辨識文字，再產生模型回覆
    M-->>S: 可播回覆片段
    S->>A: 回覆語音與嘴型影格
    A-->>U: 以音訊主時鐘播放
    S->>S: 輪次提交，寫入已播回覆
```

- **同一時間只有一個輪次**。使用者按下麥克風可**插話**，先結束目前回覆再開始新發話。
- **輪次隔離**：取消確認後，尚未播放的舊輪次資料在每個輸出邊界都被丟棄，不產生殘留雜音。
- **音訊主時鐘**：以回覆音訊時間軸作為數位人播放進度的權威。
  嘴型推理落後時可以丟幀或短暫重複，但不拖慢語音（[ADR-0007](adr/0007-stream-replies-with-turn-isolation-and-audio-clock.md)）。
- **輪次提交**：輪次結束時，才把使用者發話與**已播回覆**寫入對話歷史，
  作為控制台靜態紀錄的唯一依據（[ADR-0010](adr/0010-console-rest-state-follows-turn-commit.md)）。

### 回覆模式

**回覆語音串流是唯一的回覆模式**：模型尚未寫完時，已形成**完整語意邊界**的**可播回覆片段**就持續交給語音合成。回覆背壓控制延遲預算：待合成或待播放內容滿載時先讓模型串流等待，持續滿載才在完整語意邊界終止。舊有的非串流模式（`reply_streaming.enabled: false`）已移除。

### 回答的呈現

同一個 LLM 依**回覆規則**決定直接口述，或「口語摘要＋看板回覆」。模型輸出的
**回覆協定**（模式標記與看板 JSON）由後端解析，語音、字幕與對話歷史只使用口語文字，
看板項目另行顯示。詳見 [對話模型、角色與回覆規則](llm-reply-rules.md)。

## 語音合成引擎

| 引擎 | 執行位置 | 說明 | 授權／限制 |
| --- | --- | --- | --- |
| `magpietts`（NVIDIA MagpieTTS） | 本機 GPU／C ABI（隔離 worker） | 357M 多語系串流合成（`NeMo-Speech.cpp`） | NVIDIA Open Model License |
| `melotts`（MeloTTS） | 本機離線（`.venv-melotts` worker） | 四語系本機離線合成 | MIT |
| `edgetts`（Edge TTS） | 雲端微軟端點 | 免金鑰、支援 `EdgeConnectionPool` 連線重用與四語系預設聲線 | `edge-tts` LGPLv3；線上服務條款僅限內部 POC（商用 Blocking） |
| `googletts`（Google Cloud TTS） | 雲端 GCP REST v1（opt-in） | 伺服器端 `config/google_tts.env` Service Account JSON + JWT 換取 Token（本地額度護欄已於 2026-12-07 移除，見 [ADR-0021](adr/0021-allow-credentialed-cloud-tts-with-free-tier-cap.md)） | 須自備 GCP 專案與憑證並遵守 Google Cloud 條款 |

透過 `src/tts/router.py`（`LocaleRoutingTTS`）支援在設定中為特定舞台語系覆寫主引擎，執行期錯誤不靜默降級。

## 數位人呈現

Nova Avatar 僅採用 **MuseTalk 即時嘴型**渲染：以音訊即時生成嘴型影格；Jetson 上搭配 FP16 TensorRT UNet 與 FP16 TensorRT TAESD 輕量解碼（[ADR-0026](adr/0026-musetalk-trt-taesd-and-on-demand-vae.md)），段落邊界以嘴型連續控制與回答收尾穩定處理。詳見 [即時生成測試](realtime-avatar.md)。

- 可切換 **MuseTalk 權重**：隨安裝提供的原始權重（`weights_id == ""`）或存放於 `models/musetalk/weights/<id>/` 的自訂權重，搭配本機每權重 TensorRT UNet 快取（[ADR-0027](adr/0027-musetalk-weights-trt-cache-and-anime-face-detector.md)）。
- 製作人物素材時可選擇**臉部偵測器**：預設 `s3fd`，或明確下載後才可用的選用動漫臉偵測器 `anime`（授權狀態未確認，不納入商業審查設定檔）。
- **延遲套用設定**：WebRTC 連線中修改資源類設定（MuseTalk 權重、數位人引擎、對話模型、收音設定、語音辨識）時，寫入 `config/pending_settings.json` 並回傳 HTTP `202`，待最後連線斷開或重啟時自動套用。

MuseTalk 綠幕角色可在伺服器端做**綠幕色鍵去背**，再放到共用的**舞台背景**，
講話中也能切換背景（[ADR-0014](adr/0014-compose-green-screen-avatars-on-server.md)）。
控制台預覽與獨立舞台共同呈現同一個**演播場景**。

## 選用功能

| 功能 | 說明 | 文件 |
| --- | --- | --- |
| 知識庫檢索 | 內嵌 Haystack + Qdrant 本機磁碟向量儲存與按需啟動之純 CPU `Owned llama-server --embedding`（`-ngl 0`），只提供檢索片段並支援嚴格依據拒答模式（[ADR-0022](adr/0022-use-embedded-haystack-qdrant-knowledge.md)） | [knowledge.md](knowledge.md) |
| 中央氣象署天氣查詢 | 以兩階段輕量閘門查詢台灣即時天氣與預報，一般對話 0 ms 額外延遲（[ADR-0019](adr/0019-single-role-weather-tool-on-jetson.md)） | [CONTEXT.md](../CONTEXT.md) |
| 對話附件 | 使用者可在一場對話附上 PDF 或圖片供分析與追問，本機 OCR，不自動成為永久知識庫（[ADR-0018](adr/0018-session-owned-conversation-attachments.md)） | [conversation-attachments.md](conversation-attachments.md) |
| 舞台語系 | 每場舞台對話各自選擇繁體中文（`zh-TW`）、English（`en-US`）、日本語（`ja-JP`）或 한국어（`ko-KR`），同步涵蓋介面、Whisper STT 目標語言、LLM 回覆與 TTS 預設聲線（[ADR-0017](adr/0017-session-owned-stage-language.md)） | [CONTEXT.md](../CONTEXT.md) |
| 人物靠近偵測（LibreYOLO GTR） | 內建 MIT 授權人物分割與公尺深度推論，無人時跳過深度估測並於靠近時觸發迎賓與四語選擇（[ADR-0018](adr/0018-libreyolo-proximity-sensing.md)） | [setup-and-tensorrt-guide.md](setup-and-tensorrt-guide.md) |
| 固定朗讀 | 不載入 LLM、VAD、ASR，專用於流暢度與口型驗證 | [fixed-read-aloud.md](fixed-read-aloud.md) |

## 原始碼對照

| 路徑 | 職責 |
| --- | --- |
| `src/server/` | aiohttp 服務、`session_guard.py`、`deferred_settings.py`、`voice_session.py`（單輪次會話）、`routes/`（WebRTC、聊天、設定、知識庫、附件、天氣、靠近偵測、影片錄製、語音驗證、健康檢查） |
| `src/server/reply_streaming/` | 回覆語音串流：片段切分、重試、輪次狀態與電路斷路器 |
| `src/vad/` | Silero 串流端點偵測與切句 |
| `src/asr/` | 語音轉文字引擎：`whisper.py`（faster-whisper，CUDA 四語同步） |
| `src/llm/` | LLM 服務、Owned llama-server 啟動與預熱、回覆規則、回覆協定解析、看板分流、歷史與 Context 用量 |
| `src/tts/` | TTS 工廠、`router.py`（`LocaleRoutingTTS`）、`pcm_emitter.py`、`edge_connection.py`、`google_auth.py`（JWT OAuth2）與 `engines/`（`_neural_common.py`、`edge.py`、`google.py`、`melo.py`、`magpie.py`） |
| `src/avatars/` | 數位人引擎工廠與目錄；`musetalk/`（含嘴型連續控制、可切換權重、臉部偵測器、TAESD 與 TensorRT 加速） |
| `src/scene/` | 共用舞台背景，在數位人渲染執行緒之外解碼 |
| `src/knowledge/` | 內嵌 Haystack + Qdrant 檢索服務、文件解析、EmbeddingSupervisor 與逐角色知識庫範圍設定 |
| `src/vision/` | 內建 MIT LibreYOLO（GTR）人物分割／公尺深度推論（`gtr/`）與靠近打招呼狀態機（`proximity.py`） |
| `src/weather/` | 中央氣象署天氣查詢與兩階段關鍵字／LLM 路由 |
| `src/config/` | 設定載入、出廠預設與 `runtime_overrides.yaml` 執行期覆蓋持久化 |
| `web/` | Vue 3 + Vite 控制台（`App.vue`、`SettingsPanel.vue`、`KnowledgeWorkbench.vue`、`KnowledgeSettings.vue`、`ProximityPreviewPanel.vue`）與 `stage.html` 獨立舞台 |
| `config/` | **出廠預設設定**（`config_commercial.yaml`、`config_jetson*.yaml`）、執行期覆蓋（`runtime_overrides.yaml`、`knowledge_settings.yaml`）與憑證範本（`cwa.env.example`、`google_tts.env.example`、`llm.env.example`） |
| `scripts/` | 依生命週期分組：`dev/`（`start-server.sh`、`start-jetson.sh`、`start-all.sh`、`start-backend.sh`、`start-frontend.sh`）、`ops/`（`create_ssl_certs.sh`、`check-integration.py`、`check-cuda.py`、`download_musetalk_weights.sh`、`build_musetalk_tensorrt.py`、`run_voice_soak.py`、`replay_voice_baseline.py`、`prune-trash.py`、`setup-melotts.sh`、`setup-magpie-tts.sh`、`fix-jetson-wheel-tags.py`）與 `workers/`（`melotts_worker.py`、`magpietts_worker.py`、`yolo_proximity_worker.py`） |
| `data/` | 角色素材（`avatars/`）、背景（`backgrounds/`）與本機知識庫／Qdrant 索引（`knowledge/`，不入 Git） |

## 啟動與設定的層次

Jetson AGX Orin 本機啟動統一透過 `bash scripts/dev/start-jetson.sh`（開發雙埠或 `--prod` 單一入口），保留 **Owned llama-server**（`:8080` 對話 LLM 與 `:11437` 按需純 CPU **嵌入模型**）與內嵌 Haystack + Qdrant 知識庫：

1. **出廠預設設定**：`config/config_commercial.yaml`（Phase A 商用審查基線）、`config/config_jetson.yaml`（一般）、`config/config_jetson_read_aloud.yaml`、`config/config_jetson_realtime.yaml`。
2. **執行期覆蓋設定**：控制台保存的 `runtime_overrides.yaml` 與 `knowledge_settings.yaml`（預設寫入 `config/`，亦可透過 `NOVA_AVATAR_STATE_DIR` 覆寫，不入 Git）；`pending_settings.json` 則固定位於 `--config` 同目錄。`--read-aloud` 與 `--realtime` 會忽略 `runtime_overrides.yaml`（`NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED=0`）。
3. **伺服器端憑證隔離機密**：透過 `NOVA_AVATAR_SECRETS_DIR`（預設回退至 `config/`）讀取 `cwa.env`、`google_tts.env`、`google-tts-sa.json`、`llm.env`（不入 Git，且拒絕 symlink）。
4. **硬體綁定快取**：透過 `NOVA_AVATAR_CACHE_DIR` 存放 TensorRT `.engine` 與 `taesd/`。

模型的完整清單見 [models.md](models.md)。

## 服務與連接埠

| 服務 | 位址 | 說明 |
| --- | --- | --- |
| 正式單一入口 | `https://<orin-host>:8010/` 與 `/stage.html` | 控制台、獨立舞台、WebRTC 信令、HTTP API 與 `/health` |
| 開發期前端（僅 Vite） | `https://<orin-host>:3000/` | 僅於 `start-jetson.sh` 開發模式使用，正式部署不啟動 |
| llama.cpp（對話 LLM） | `http://127.0.0.1:8080/v1` | 由後端以 `Popen` 啟動並持有（**Owned llama-server**），正常關閉時一併停止 |
| llama.cpp（CPU 嵌入服務） | `http://127.0.0.1:11437/v1` | 選用，按需啟動之純 CPU `Owned llama-server --embedding`（`-ngl 0`），正常關閉時一併停止 |

HTTPS 是瀏覽器取得麥克風權限所需，憑證由 `scripts/ops/create_ssl_certs.sh` 產生。

## Jetson 資源邊界

- AGX Orin 的 CPU 與 GPU 共用記憶體；系統、WebRTC 媒體排程、解碼與推論共用同一批 CPU。
  `scripts/dev/start-jetson.sh` 預設把 OpenMP／OpenBLAS／MKL／OpenCV 執行緒限制為 1
  （可用 `NOVA_AVATAR_CPU_THREADS` 調整），避免小型運算爭用 CPU。
- Orin 的 `nvidia-smi` 無法回報可用顯存，llama.cpp 的 GPU 層數規劃以
  `torch.cuda.mem_get_info()` 作為 fallback。
- 影音解碼與 WebRTC 傳輸使用 CPU。
- 已知限制見 [Orin 建置與 CUDA 驗證](jetson-orin.md#本機驗證結果2026-09-30)：
  早期即時模式短測試的首音延遲未達原有 2.5 秒目標，1080×1920 背景合成也超過原有 30 ms 影格預算。後續已透過 FP16 TensorRT UNet 與 FP16 TensorRT TAESD 大幅降低即時推論延遲與記憶體佔用（[ADR-0026](adr/0026-musetalk-trt-taesd-and-on-demand-vae.md)），並移除預錄呈現，以即時 MuseTalk 作為唯一呈現路徑（[ADR-0027](adr/0027-musetalk-weights-trt-cache-and-anime-face-detector.md)）。
