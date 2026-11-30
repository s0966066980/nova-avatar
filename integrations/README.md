<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# integrations

外部服務與獨立環境的部署檔。這裡的檔案不屬於任何 Python 套件，由各層的腳本引用。

| 路徑 | 內容 |
| --- | --- |
| `matcha-train/requirements.in`、`requirements.txt` | Matcha-TTS 訓練 venv 的直接依賴與鎖定清單（Linux x86_64、Python 3.10） |
| `matcha-train/matcha-tts.txt` | 上游 `matcha-tts` wheel 的固定版本與 hash（以 `--no-deps --require-hashes` 安裝） |
| `matcha-train/scripts/` | 在訓練 venv 中執行的訓練、ONNX 匯出、模型架構與詞典工具腳本 |

> 本機知識庫檢索已改為內嵌於 `services/llm/` 的 Haystack + Qdrant local（ADR 0029），不再需要外部 Docker 服務；嵌入服務與設定說明見 [`services/llm/README.md`](../services/llm/README.md)。

## Matcha 訓練環境

`integrations/matcha-train/` 是聲線訓練（Matcha-TTS 微調）用的獨立環境定義，
與主程式的 `.venv` 完全分開，也不會修改它。聲線模型與訓練功能本身見
[`services/tts/README.md`](../services/tts/README.md)。

建立環境：

```bash
bash services/tts/scripts/setup-matcha-train.sh
```

- 需要 `uv`。建立 `.local/matcha-train/venv`（Python 3.10）與基底權重
  `.local/matcha-base/pytorch_model_sherpa.bin`。可重跑：已存在且通過檢查的部分
  不重做；基底權重在固定 commit 下載並以 SHA-256 驗證，已有檔案但 hash 不符時
  中止而不覆寫。
- `MATCHA_TRAIN_TORCH=cu124`（預設，與主環境相同的 torch 2.5.0+cu124，用於訓練）
  或 `cpu`（只用 CPU 的 torch，用於檢查與測試）。最後一步在 CPU 上嚴格載入基底
  權重，並以假資料跑幾步訓練。
- 安裝順序：torch／torchaudio 2.5.0 依 GPU 版本從 PyTorch wheel index 另裝；
  `requirements.txt`；上游 `matcha-tts`（`matcha-tts.txt`）以
  `--no-deps --require-hashes` 安裝，因為它的 metadata 固定了訓練用不到的
  gradio 3.43.2、hydra-optuna-sweeper、jupyter 等套件。
- `requirements.txt` 由 `requirements.in` 以 `uv pip compile` 產生（指令見檔頭，
  Linux x86_64、Python 3.10，不輸出 torch／torchaudio）。

`scripts/` 由 TTS 層的訓練工作（`services/tts/nova_tts/training/jobs.py`）在訓練
venv 的子程序中執行：

| 腳本 | 用途 |
| --- | --- |
| `train_matcha.py` | 以訓練工作準備的 manifest（16 kHz 單聲道 WAV、token ID、文字）微調 Matcha-TTS；進度以 `epoch=E step=S/T loss=...` 輸出供工作解析。取消時收到 SIGTERM 即釋放 GPU |
| `export_matcha_onnx.py` | 把微調後的 checkpoint 匯出為 sherpa-onnx 聲線模型（含 metadata 的 `model.onnx`），並從唯讀的 `models/tts/matcha-icefall-zh-en/` 複製 vocoder、`tokens.txt` 與規則 FST；由訓練工作原子安裝到 `models/tts/<id>/` |
| `matcha_arch.py` | Matcha-TTS 架構（對應基底模型 `dengcunqin/matcha_tts_zh_en_20251010`）與 Vocos log-mel 特徵；checkpoint 一律以 `weights_only=True`、`strict=True` 載入 |
| `lexicon_utils.py` | 中英雙語詞典與音素工具，主程式與匯出腳本共用；只需標準函式庫，OpenCC 為選用 |

上游 `matcha-tts` 為 MIT 授權（Shivam Mehta）。模型與權重授權不同於本專案的
Apache-2.0：基底模型 `dengcunqin/matcha_tts_zh_en_20251010` 與由它微調的聲線模型為
**Research / Non-commercial**（訓練資料來源未載明），沒有任何聲線模型可供商業使用。
來源與授權界限見
[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md#matcha-voice-models)。
