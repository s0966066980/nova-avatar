# Third-Party Notices

Nova Avatar is distributed under the Apache License 2.0 as described in the
root [`LICENSE`](LICENSE). That project license does not replace the licenses or
usage restrictions of the components listed below.

## Linly-Talker-Stream

- Role: upstream project from which Nova Avatar was originally derived
- License: Apache-2.0
- Copyright: Kedreamix
- Source: <https://github.com/Kedreamix/Linly-Talker-Stream>

Modified inherited files carry a prominent `Modified by HongXian0903, 2026`
notice. See the root [`NOTICE`](NOTICE) for the retained attribution.

## LiveTalking

- Role: real-time avatar and WebRTC architecture reference and adapted code
- License: Apache-2.0
- Source: <https://github.com/lipku/LiveTalking>

Applicable source files retain their LiveTalking attribution.

## MuseTalk

- Role: lip-sync avatar engine and Phase A prerecorded-presentation container
- Code license: MIT
- Copyright: Copyright (c) 2024 Tencent Music Entertainment Group
- Source: <https://github.com/TMElyralab/MuseTalk>
- Local license copy: [`third_party/licenses/MuseTalk-LICENSE.txt`](third_party/licenses/MuseTalk-LICENSE.txt)

The MuseTalk code license permits commercial use, but bundled models and
dependencies (`musetalkV15/unet.pth`, derived TensorRT engines, `models/sd-vae/`,
`dwpose`, `s3fd`, `models/face-parse-bisent/`) retain their own licenses and are
**not audited** in this repository. Phase A commercial deployments default to
prerecorded presentation (`presentation_modes.<avatar_id>: prerecorded`) to
avoid runtime lip-sync weight inference; verify every model, weight, and
recorded avatar portrait/voice release before commercial distribution.

## Wav2Lip

- Role: formerly an optional lip-sync avatar engine; **removed on 2026-12-07**
  and no longer bundled
- Usage classification: **Research / Non-commercial**
- Permitted upstream uses: research, academic, and personal use
- Commercial use: **not permitted** for the upstream open-source code or models
- Source: <https://github.com/Rudrabha/Wav2Lip>
- Local restriction notice: [`third_party/licenses/Wav2Lip-NON-COMMERCIAL-NOTICE.txt`](third_party/licenses/Wav2Lip-NON-COMMERCIAL-NOTICE.txt)

Earlier revisions in the Git history contain the `src/avatars/wav2lip/`
integration; it and the upstream open-source weights must not be included in or
used for a commercial Nova Avatar distribution. The restriction notice is kept
for those revisions and for any copy that still carries them.

## Whisper

- Role: speech and audio feature component
- License: MIT
- Copyright: Copyright (c) 2022 OpenAI
- Source: <https://github.com/openai/whisper>

## Silero VAD

- Role: server-side streaming voice activity detection (`src/vad/engines/silero.py`)
- Source: <https://github.com/snakers4/silero-vad>
- Package metadata: `silero-vad` 6.2.1 PyPI classifier declares **MIT License**
- Audit note: the installed `silero_vad` wheel bundles `.jit` / `.onnx` model
  weights without a separate `LICENSE` file in the wheel directory, and the
  weights and training-data provenance have **not** been independently audited in
  this repository. Review upstream `snakers4/silero-vad` license and weight
  terms before external commercial packaging.

## FunASR (removed STT)

- Role: formerly an optional automatic speech recognition backend (`funasr`);
  **removed on 2026-12-07** and no longer integrated. `faster-whisper` is the
  only STT engine.
- Source: <https://github.com/modelscope/FunASR>
- License: earlier revisions in the Git history referenced FunASR; verify the
  exact FunASR release and model license before redistributing any historical
  revision that still includes it.

## Conversation PDF and image analysis

- pypdfium2 role: local PDF text extraction and page rendering; validated release: 5.14.0
- Binding license: Apache-2.0 OR BSD-3-Clause; documentation: CC-BY-4.0
- Source: <https://github.com/pypdfium2-team/pypdfium2>
- Bundled PDFium and native dependencies retain their own notices. The tested
  Linux ARM64 wheel's license bundle is preserved under
  [`third_party/licenses/pypdfium2-5.14.0/`](third_party/licenses/pypdfium2-5.14.0/).
  Other platforms/builds must retain their corresponding wheel notices.
- Vision runtime: llama.cpp / libmtmd, <https://github.com/ggml-org/llama.cpp>.
  Runtime code licensing does not determine the model-weight license.
- Tested model/projector source: Google `gemma-4-E2B-it-qat-q4_0-gguf`, revision
  `675cff42a74c774d6cb76f76d8eacb49b48c9b93`.
  The official model card declares Apache-2.0. Preserve that model card, source,
  hashes and applicable notices when distributing weights.
- Model source: <https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf/tree/675cff42a74c774d6cb76f76d8eacb49b48c9b93>.
- Local OCR: Tesseract 5.3.4 with official `tessdata_fast` Traditional Chinese
  and English weights, Apache-2.0. Engine lineage is HP / Google; current
  upstream maintenance is community based. Complete training-data provenance
  was not audited and is not asserted to be exclusively from any region.
- OCR sources: <https://github.com/tesseract-ocr/tesseract> and
  <https://github.com/tesseract-ocr/tessdata_fast>.
- Tested Ubuntu package copyright/license notices and upstream license texts:
  [`third_party/licenses/tesseract/`](third_party/licenses/tesseract/).

## Local knowledge retrieval (Haystack, Qdrant, document parsers, and embedding service)

- `haystack-ai`: embedded indexing and dense-retrieval pipeline framework;
  license: Apache-2.0; source: <https://github.com/deepset-ai/haystack>
- `qdrant-haystack` and `qdrant-client`: local disk-backed vector store
  integration (`QdrantDocumentStore`); license: Apache-2.0; sources:
  <https://github.com/qdrant/qdrant-haystack>,
  <https://github.com/qdrant/qdrant-client>
- `pypdf`: text-layer PDF extraction for uploaded knowledge documents;
  license: BSD-3-Clause; source: <https://github.com/py-pdf/pypdf>
- `python-docx`: `.docx` text extraction for uploaded knowledge documents;
  license: MIT; source: <https://github.com/python-openxml/python-docx>
- Embedding server: the host's llama.cpp `llama-server` (`src/llm/llamacpp.py`),
  launched on demand CPU-only (`-ngl 0`) on loopback (`127.0.0.1:11437`)
  (MIT; <https://github.com/ggml-org/llama.cpp>)
- Embedding models (`models/knowledge/`):
  - `BGE-M3` (recommended multilingual embedding model): upstream model card
    declares MIT, <https://huggingface.co/BAAI/bge-m3>; quantized GGUF packaged
    via <https://huggingface.co/gpustack/bge-m3-GGUF>
  - `BGE-Small-ZH v1.5`: MIT (<https://huggingface.co/CompendiumLabs/bge-small-zh-v1.5-gguf>)
  - `Qwen3-Embedding-0.6B`: Apache-2.0 (<https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF>)
  - `Nomic-Embed-Text v1.5`: Apache-2.0 (<https://huggingface.co/nomic-ai/nomic-embed-text-v1.5-GGUF>)

Embedding model weights and uploaded documents are not bundled in the Nova
Avatar repository, and weight/training-data provenance is **not audited** in
this repository. Installed Python package metadata and licenses remain in the
Python environment; verify model cards and document rights before commercial
redistribution, as the root Apache-2.0 license does not relicense them.

## ER-NeRF, TalkingGaussian, and UltraLight

These avatar engines were **removed from this repository on 2026-12-07** and are
no longer bundled. Earlier revisions in the Git history still contain them with
their embedded notices; some TalkingGaussian submodules in those revisions
carry explicit non-commercial research/evaluation terms, which remain
controlling for those files.

## Optional TTS backends

Edge TTS, Google Cloud TTS, MeloTTS, Chatterbox, and BlueMagpie-TTS are the
integrated TTS backends. Verify the exact code, service, voice, model, and
contract terms before redistribution or commercial packaging.

- **Edge TTS (`edge-tts` >=7.4.2)**: package metadata classifier declares
  **LGPLv3**. It connects to Microsoft's online Edge read-aloud endpoint; online
  service and voice terms are **not cleared for external commercial sale**.
  Retain only for internal POC evaluation and replace before customer delivery
  (see [`docs/commercial-release-checklist.md`](docs/commercial-release-checklist.md)).
- **MeloTTS (`myshell-ai/MeloTTS`)**: **MIT License**. Runs inside an isolated
  `.venv-melotts` subprocess worker (`scripts/workers/melotts_worker.py`) for local
  offline ZH / EN / JP / KR speech synthesis.
- **Chatterbox (`resemble-ai/chatterbox`)**: **MIT License**
  (<https://github.com/resemble-ai/chatterbox>, `chatterbox-tts==0.1.7`,
  covering `multilingual` 500M and `turbo` 350M variants). Runs inside an isolated
  `.venv-neural-tts` (or fallback `.venv-chatterbox`) subprocess worker
  (`scripts/workers/chatterbox_worker.py`).
  - **Neural audio watermarking (`resemble-perth`)**: `chatterbox-tts` depends
    on and applies **Perth (`resemble-perth==1.1.0`, MIT License,
    <https://github.com/resemble-ai/Perth>)** imperceptible neural watermarking
    to generated audio by default. Retain the upstream MIT notice and verify
    watermark compliance/disclosure requirements for your deployment.
  - **Model weights & custom reference voices**: Model weights and custom
    reference voice WAVs stored under `models/tts/voices/` are **not audited**
    for training-data provenance or voice-rights clearance in this repository.
    Operators must hold explicit written consent and rights for every reference
    voice used.
- **BlueMagpie-TTS (`OpenFormosa/BlueMagpie-TTS`)**: **Apache-2.0 License**
  (<https://github.com/OpenFormosa/BlueMagpie-TTS>, `bluemagpie-tts==0.1.0`,
  covering `OpenFormosa/BlueMagpie-TTS` V1 and `OpenFormosa/BlueMagpie-TTS-v2`;
  supporting dependencies `OpenFormosa/Barbet` and `speechbrain` also declare
  Apache-2.0). Runs inside an isolated `.venv-neural-tts` (or fallback
  `.venv-bluemagpie`) subprocess worker (`scripts/workers/bluemagpie_worker.py`)
  for `zh-TW` speech synthesis.
  - **Hugging Face Acceptable Use Policy (AUP) & voice authorization notice**:
    `OpenFormosa/BlueMagpie-TTS` V1 and `OpenFormosa/BlueMagpie-TTS-v2`
    (`gated=auto`, requiring accepted Hugging Face model gate terms and
    `HF_TOKEN` for download) are governed by the Hugging Face Acceptable Use
    Policy and prohibit unauthorized voice cloning, impersonation, or deceptive
    speech synthesis. Operators must obtain explicit speaker authorization for
    every custom reference voice in `models/tts/voices/`.
  - **Research-only speaker restriction (`hung_yi_lee`)**: The upstream
    demonstration speaker vector `hung_yi_lee` is strictly **research-only /
    non-commercial demonstration** and must **not** be shipped, selectable, or
    used as a commercial default voice in Nova Avatar (blocked as a reserved
    voice ID in `src/tts/voice_store.py` and
    `scripts/workers/bluemagpie_worker.py`).

## Built-in vision / proximity backend (`src/vision/gtr/`)

- **LibreYOLO (`LibreYOLO/libreyolo`)**: **MIT License** (`src/vision/gtr/LICENSE`).
  The minimal GTR inference subset (`src/vision/gtr/`) is vendored for local
  `LibreGTRs-seg.pt` person segmentation and `LibreGTRs-depth.pt` monocular
  metric-depth estimation (`1 / depth_map` conversion) in
  `scripts/workers/yolo_proximity_worker.py` (see
  [`docs/adr/0018-libreyolo-proximity-sensing.md`](docs/adr/0018-libreyolo-proximity-sensing.md)).
- **GTR (`Intellindust-AI-Lab/GTR`)**: **MIT License** (`src/vision/gtr/NOTICE`),
  retaining upstream **Apache-2.0** (`src/vision/gtr/LICENSE-APACHE.md`) notices
  for Depth-Anything-V2, D-FINE, RT-DETR, DETR, and RF-DETR derived components.

## External open data APIs

### CWA OpenData (`src/weather/`)

- Source: Central Weather Administration (交通部中央氣象署),
  <https://opendata.cwa.gov.tw/>
- Role: optional real-time weather observation and forecast lookup using an
  operator-supplied API key (`NOVA_CWA_API_KEY` in `config/cwa.env`).
- Terms and audit note: external government open-data service (not bundled
  software weights). Retain required source attribution (`交通部中央氣象署`),
  ensure the commercial operator obtains its own production API key, and review
  applicable Taiwan Government Open Data License (OGDL v1.0), Meteorological
  Act, and CWA OpenData usage terms before commercial deployment. Set
  `weather.enabled: false` if weather lookup is not needed.

## Models, weights, and datasets

### Optional TAESD decoder

- Source and model: <https://huggingface.co/madebyollin/taesd>
- Upstream license: MIT, copyright (c) 2023 Ollin Boer Bohan
- License text: <https://github.com/madebyollin/taesd/blob/main/LICENSE>
- Role: explicitly selected approximate Stable Diffusion VAE decoder for the
  optional MuseTalk real-time profile. Original avatar encoding remains in use.
- The model is downloaded locally, not bundled. TAESD is approximate and changes
  face detail; it is not a numerically equivalent replacement for the full VAE.

Model weights and datasets are not relicensed by Nova Avatar. A usable code
license does not imply that associated weights, training data, voices, or
generated assets have the same permissions. Distributors are responsible for
reviewing the exact artifacts they ship.
