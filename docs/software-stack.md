<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# Nova Avatar Software Stack

Updated: 2026-12-29

Nova Avatar is a real-time conversational digital-human application: browser
microphone input travels over WebRTC to server-owned turn orchestration, then
VAD, STT, LLM, TTS, Avatar rendering, and WebRTC playback. A component being
selectable does not make its code, model, voice, service, or weights part of
the root Apache-2.0 grant.

## Nova Avatar core

| Area | Current implementation |
| --- | --- |
| Transport and API | `aiohttp`, `aiortc`, `av`, WebRTC media/event channels |
| Conversation control | Server-owned active turn, interruption, generation fencing, playback commit |
| Speech boundaries | Server-side Silero VAD (`silero-vad` 6.2.1; package classifier is MIT, bundled `.jit`/`.onnx` weights are not independently audited — review upstream terms before commercial sale) |
| Web Console | Vue 3, Vite, Bootstrap, browser media APIs |
| Configuration | YAML config plus persisted runtime settings |

## Selectable engines

| Layer | Engine | Project status | Distribution boundary |
| --- | --- | --- | --- |
| STT | faster-whisper | Supported (`small` MIT in commercial profile; sole STT engine — legacy FunASR was removed on 2026-12-07) | Whisper weights (`openai/whisper-small`) and `faster-whisper` are MIT; retain OpenAI MIT notices. |
| LLM | llama.cpp / Ollama | Supported local OpenAI-compatible endpoints (`llamacpp` + `Gemma-4-E2B` in commercial profile) | `Gemma-4-E2B` (+ `mmproj`) declares Apache-2.0 at pinned revision. Exclude `LFM2.5` (revenue-capped) and `qwen3.5` (un-audited) from commercial baseline. |
| TTS | Edge TTS | **Internal POC only** (**Blocking** for external commercial sale) | `edge-tts` is LGPLv3 and Microsoft online service/voice terms are NOT cleared for commercial sale. Must replace before customer delivery. |
| TTS | NVIDIA MagpieTTS (`magpietts`) | Supported optional local 4-locale engine (`ADR-0025`) | `NVIDIA/NeMo-Speech.cpp` runtime is Apache-2.0; model & NanoCodec weights use **NVIDIA Open Model License** (not Apache-2.0/MIT; not independently audited in this repo). |
| TTS | MeloTTS (`melotts`) | Supported optional local offline 4-locale engine (`.venv-melotts`) | `myshell-ai/MeloTTS` is MIT. |
| TTS | Google Cloud TTS (`googletts`) | Optional opt-in cloud TTS (`ADR-0021`; local quota guard & BigQuery sync removed 2026-12-07) | External GCP service (`texttospeech.googleapis.com`) using server-side Service Account JSON (`config/google_tts.env`). Subject to Google Cloud service terms and operator billing/contract. |
| Avatar | MuseTalk (real-time, original weights `""`) | Supported commercial baseline (sole avatar engine) | Code is MIT; MuseTalk weights (`unet.pth`, derived TensorRT engines, custom weights, `sd-vae`, `s3fd`, `face-parse-bisent`) are un-audited. MUST review weights and replace dev `musetalk_1` (`user_upload`, placeholder `musetalk_avatar1` in `config_commercial.yaml`) with owned-rights avatar assets before commercial sale. |
| Face detector (avatar import) | `s3fd` (default) / `deepghs/anime_face_detection` (optional opt-in) | `s3fd` default; anime detector excluded from commercial profile | Anime face detector (`face_detect_v1.4_s/model.onnx`) is downloaded only with `--anime-face`. **License status: unconfirmed** (Ultralytics YOLO export / AGPL-3.0 concern); resolve before commercial distribution. |
| Avatar | Wav2Lip | **Removed (2026-12-07)** / **Research / Non-commercial** | Removed from this branch; do not re-introduce its integration or upstream weights in a commercial Nova Avatar distribution. |
| Avatar | ER-NeRF, TalkingGaussian, UltraLight | **Removed (2026-12-07)** | Removed from this branch; historical revisions retain their embedded notices and require separate review. |
| Scene | Server-side green-screen compositor (`src/scene/`) | Supported for MuseTalk green-screen avatars | Background images, videos, GIFs, and source footage need their own rights review. |
| Vision / Proximity | LibreYOLO GTR (`src/vision/gtr/`) | Optional, disabled by default (`ADR-0018`) | Vendored MIT inference subset (retaining Apache-2.0 notices for upstream derived components); `LibreGTRs-seg.pt` and `LibreGTRs-depth.pt` reside in `models/yolo/`. |
| Retrieval | Embedded Haystack (`haystack-ai`) + local Qdrant (`qdrant-haystack`) with CPU `llama-server` embedding | Optional, disabled by default | Haystack and Qdrant are Apache-2.0, `pypdfium2` (primary) is Apache-2.0 OR BSD-3-Clause, `pypdf` (fallback) is BSD-3-Clause, `python-docx` is MIT; `BGE-M3` and other `models/knowledge/` GGUF weights require separate rights review before commercial delivery. See [knowledge.md](knowledge.md). |
| Weather | CWA OpenData (`src/weather/`) | Optional external Taiwan open-data API | External service (`https://opendata.cwa.gov.tw/`), not bundled weights. Requires `交通部中央氣象署` attribution, operator-owned production API key, and OGDL/CWA terms review. |

## External runtime requirements

- Python 3.11 and `uv` for backend dependencies. The Jetson build uses 3.11;
  `pyproject.toml` accepts `>=3.10,<3.12`.
- Node.js and npm for the Vue Console.
- FFmpeg for media processing.
- A browser and HTTPS certificates where browser media permissions require a
  secure origin.
- NVIDIA driver/CUDA-compatible runtime where the selected Avatar or ML engine
  needs it. CUDA requirements differ by engine.
- An Ollama or llama.cpp endpoint when the configured LLM uses one.

## Commercial review profile

[`config/config_commercial.yaml`](../config/config_commercial.yaml) aligns with the
Jetson AGX Orin commercial review baseline: real-time `model.type: musetalk`
(original weights `weights: ""`, no anime face detector), `faster-whisper small`
(MIT), `Silero VAD`, and local `llamacpp` running `Gemma-4-E2B`
(`gemma-4-E2B_q4_0-it`, Apache-2.0). Revenue-capped (`LFM2.5`), unaudited
(`qwen3.5`), unconfirmed (`deepghs/anime_face_detection`), and non-commercial
(`Wav2Lip`) components are excluded. Start it with:

```bash
bash scripts/dev/start-server.sh config/config_commercial.yaml
# Or for dual-port development mode:
# bash scripts/dev/start-all.sh config/config_commercial.yaml
```

Distinguish **內部 POC 試用 (Internal POC)** from **對外商業銷售 (External Commercial Sale)**:
- **Internal POC**: may temporarily use `Edge TTS` and test character assets for
  latency and workflow validation.
- **External Commercial Sale (Blocking)**: before customer delivery, the deployer
  **must** (1) replace `Edge TTS` with a commercially cleared TTS engine, (2) replace
  dev `musetalk_1` (`user_upload`) with owned-rights avatar assets with signed
  portrait/voice releases, (3) audit MuseTalk weights and exclude unconfirmed
  optional weights such as `deepghs/anime_face_detection`, and (4) complete all
  checks in [docs/commercial-release-checklist.md](commercial-release-checklist.md).

See also [docs/models.md](models.md), [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md),
and the [source attribution audit](source-attribution-audit.md).
