# Third-Party Notices

Nova Avatar is distributed under the Apache License 2.0 as described in the
root [`LICENSE`](LICENSE). That project license does not replace the licenses or
usage restrictions of the components listed below.

## Software stack

The Nova Avatar software stack (updated 2026-11-28). Nova Avatar is a real-time
conversational avatar application: browser microphone audio travels over WebRTC
to server-side turn orchestration, passes through VAD, STT, LLM, TTS and avatar
rendering in turn, and is played back over WebRTC. That a component can be
selected does not mean its code, models, voices, services or weights fall under
the root Apache-2.0 license.

### Nova Avatar core

| Scope | Current implementation |
| --- | --- |
| Transport and API | `aiohttp`, `aiortc`, `av`, WebRTC media and event channels |
| Conversation control | Server-owned current turn, barge-in, generation isolation, playback commit |
| Speech boundary | Server-side Silero VAD |
| Web console and stage | Vue 3, Vite, Bootstrap, Bootstrap Icons (MIT), browser media APIs |
| Configuration | YAML configuration files plus persisted runtime settings |

### Optional engines

| Layer | Engine | Project status | Distribution boundary |
| --- | --- | --- | --- |
| STT | faster-whisper | Supported and the only STT engine; default `small`. Speech turns auto-detect only between Chinese and English, beam 1, audio kept in memory only | Review the selected Whisper model files. |
| LLM | llama.cpp | Supported; default Gemma 4 E2B (`gemma-4-E2B_q4_0-it`; attachment image analysis needs its mmproj), all layers on the GPU; any other GGUF placed in `models/llm/` is selectable | Gemma 4 is Apache-2.0 (see [Gemma 4 language model](#gemma-4-language-model)); review any other model yourself. |
| LLM | Ollama | Optional local OpenAI-compatible endpoint; not needed by default | Review the terms of the selected model and endpoint. |
| LLM | Anthropic Claude, OpenAI GPT, Google Gemini Developer API, NVIDIA hosted NIM, or an operator-configured OpenAI-compatible endpoint | Optional API-key integrations for streamed text generation | Provider terms, model terms and usage charges apply to the operator's account. Nova Avatar bundles no API key or cloud model weights. |
| TTS | Edge TTS | **Development only** | Still the development default. A non-public Microsoft endpoint with no formal commercial license, and it needs Internet access. Must not be used in a commercial deployment. |
| TTS | Google Cloud Text-to-Speech (`googletts` engine) | Optional paid cloud engine; needs server-side credentials ([details](#google-cloud-text-to-speech)) | **Paid API**: usage, billing and commercial terms follow the operator's Google Cloud Platform service agreement. |
| TTS | NVIDIA MagpieTTS Multilingual 357M (`magpietts` engine) | Optional local engine on an NVIDIA GPU; built and downloaded by the operator, not bundled ([details](#nvidia-magpietts)) | Runtime code is Apache-2.0; the weights are under the **NVIDIA Open Model License**. |
| Avatar | MuseTalk | Supported; the path recommended by the review profile | Code is MIT; models and dependencies carry their own terms. |
| Scene | Server-side green-screen compositing (`avatar/nova_render/scene/`) | Supported for MuseTalk green-screen avatars | Background images, videos, GIFs and source assets need a separate rights review. |
| Retrieval | Embedded Haystack (`haystack-ai`) with local Qdrant (`qdrant-haystack`) and CPU llama.cpp BGE-M3 embedding | Optional, disabled by default | Embedded in `services/llm/`; Haystack and Qdrant are Apache-2.0, `pypdf` is BSD-3-Clause, `python-docx` is MIT; review BGE-M3 and document rights. See [services/llm/README.md](services/llm/README.md). |

Not supported and not bundled: the ER-NeRF, TalkingGaussian and UltraLight
avatar engines and the LFM 2.5 model path; Wav2Lip (**Research /
Non-commercial**; earlier revisions that still contain it keep that
restriction).

Measured first-audio latency of this stack (Edge TTS, 2026-10-30): ordinary
speech turns P50 2.00 s, P95 2.22 s, from end of speech to the first audible
WebRTC reply frame sent.

### External runtime requirements

- Python 3.10–3.11 and `uv` (backend dependencies).
- Node.js and npm (Vue console).
- FFmpeg (media processing).
- A browser, and a secure origin (HTTPS certificate) for browser media permissions.
- An NVIDIA driver and a CUDA-compatible runtime, depending on the selected
  avatar or machine-learning engine; CUDA requirements differ per engine.
- The default LLM needs llama.cpp (`llama-server` with CUDA); the backend starts
  it itself and fails with an explanation when the model cannot fit entirely on
  the GPU. Ollama is needed only when the optional Ollama endpoint is selected.

### Commercial review profile

[`config/config_commercial.yaml`](config/config_commercial.yaml) is a complete,
ready-to-select configuration combining MuseTalk, faster-whisper, Silero, a local
OpenAI-compatible LLM endpoint and Edge TTS. Edge TTS is for development only and
must be replaced before a commercial deployment. Start it with:

```bash
bash scripts/start-all.sh config/config_commercial.yaml
```

The console still shows the ordinary runtime options. Before commercial
distribution, the deployer must verify every selected model, voice, service,
weight, dataset and optional engine against this file and the
[Source attribution audit](#source-attribution-audit) below.

## Source attribution audit

Classification of Nova Avatar's source roots (updated 2026-11-28). It does not
relicense any code, model, weight, voice, dataset or service; where applicable,
the root [`LICENSE`](LICENSE), [`NOTICE`](NOTICE) and this file govern.

### Classification

| Source root | Classification | Required handling | Current action |
| --- | --- | --- | --- |
| `core/nova_core/server/`, `core/nova_core/config/`, `services/llm/nova_llm/`, `services/tts/nova_tts/`, `core/nova_core/vad/`, `services/stt/nova_stt/`, `web/`, `scripts/` | Inherited and substantially modified Nova Avatar application code | Retain the applicable Linly-Talker-Stream / LiveTalking attribution and add a prominent modification notice. | Audit each file's header before changing it; never replace headers in bulk. |
| `avatar/nova_render/musetalk/` | Integration derived from MuseTalk plus Nova Avatar orchestration | Derived code retains the Tencent Music Entertainment Group copyright and MIT attribution. Models and dependencies need a separate review. | The local MuseTalk license copy is kept. The per-file provenance review is not yet complete. |
| `third_party/licenses/` | Third-party license notices | Keep as is; do not rename or rebrand. | Holds the MuseTalk MIT notice and the Wav2Lip non-commercial restriction record (for the removed integration). |
| `avatar/nova_render/scene/`, `services/llm/nova_llm/knowledge/` | Integration code independently authored by Nova Avatar | Use the Nova Avatar Apache-2.0 SPDX header. | All files carry the Nova Avatar header. |
| `tests/`, each layer's `tests/` and `scripts/`, each layer's `pyproject.toml` and `README.md`, and new Nova Avatar-specific files | Independently authored by Nova Avatar unless a file states another source | Use the Nova Avatar Apache-2.0 SPDX header only after confirming no third-party source was copied. Moved or modified inherited files keep their upstream notices. | New audit, workflow, software-stack, profile, layer manifest and README files use Nova Avatar attribution. |

### Processing-layer folders

The former `src/` tree was moved with `git mv`, headers unchanged, into one
folder per processing layer (ADR 0027):

| Former path | Current path |
| --- | --- |
| `src/server`, `src/vad`, `src/profiles`, `src/config`, `src/greetings`, `src/utils` | `core/nova_core/` |
| `src/asr` | `services/stt/nova_stt/` |
| `src/llm`, `src/web_search` | `services/llm/nova_llm/` (`knowledge/`, `web_search/`) |
| `src/tts` | `services/tts/nova_tts/` |
| `src/avatars`, `src/scene` | `avatar/nova_render/` (`musetalk/`, `scene/`) |

A classification recorded under a former path applies to those files at their
current path.

### Evidence and boundaries

- `NOTICE` retains the Kedreamix, Linly-Talker-Stream and LiveTalking attribution.
- This file records the MuseTalk MIT boundary and the Wav2Lip non-commercial
  restriction; the Wav2Lip integration itself was removed on 2026-11-24.
- `config/config_commercial.yaml` uses MuseTalk. It is a starting point for a
  deployment and grants no right to distribute any artifact.

### Ongoing provenance handling

Do not add an identical header across third-party (vendor) trees in bulk. Before
changing a source file, classify it as inherited and modified, independently
authored by Nova Avatar, derived from MuseTalk, derived from Wav2Lip, or other
third-party / generated code, then retain or add the matching provenance notice.

Per-file provenance review is ongoing maintenance; this root-level audit does not
mean it is complete.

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

- Role: lip-sync avatar engine
- Code license: MIT
- Copyright: Copyright (c) 2024 Tencent Music Entertainment Group
- Source: <https://github.com/TMElyralab/MuseTalk>
- Local license copy: [`third_party/licenses/MuseTalk-LICENSE.txt`](third_party/licenses/MuseTalk-LICENSE.txt)

The MuseTalk code license permits commercial use, but bundled models and
dependencies retain their own licenses. Verify every model and dependency used
in a distribution.

## Anime face detector (optional)

- Role: finds the face when an administrator builds a MuseTalk avatar from an
  anime-style video and chooses this detector; not used at conversation time
- Model: `face_detect_v1.4_s/model.onnx` of `deepghs/anime_face_detection`,
  revision `784dc4c0bb692351ddcdbe6131a050b17d3025d5`
- Source: <https://huggingface.co/deepghs/anime_face_detection>
- Stated license: MIT (model card)
- **License status: unconfirmed.** The file looks like an Ultralytics YOLO
  export, and Ultralytics publishes its software and models under AGPL-3.0. The
  model card does not address this. Resolve it before any commercial
  distribution or deployment.

Nova Avatar does not distribute the model. It is downloaded only with
`download_musetalk_weights.sh --anime-face` and is not part of the commercial
review profile. The code that runs it is original Nova Avatar code.

## NVIDIA TensorRT and ONNX (optional)

- TensorRT role: optional full-model MuseTalk UNet/VAE inference acceleration
- Package: `tensorrt-cu12==10.16.1.11`, downloaded into the local Python environment
- Source and license terms: <https://developer.nvidia.com/tensorrt>
- TensorRT is NVIDIA software governed by its own license, not Nova Avatar's Apache-2.0 license.
- ONNX role: build-time model export; license: Apache-2.0
- ONNX source: <https://github.com/onnx/onnx>

TensorRT binaries, model exports, and generated engines are not bundled in this
repository. Generated engines retain the applicable model and NVIDIA terms;
verify those terms before redistribution.

## Wav2Lip

- Role: formerly an optional lip-sync avatar engine; **removed on 2026-11-24**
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

## OpenCC

- Role: Taiwan Traditional conversion (`s2twp`) of replies
- License: Apache-2.0
- Source: <https://github.com/BYVoid/OpenCC>

## Whisper bilingual recognition weights

- Official weights: OpenAI `whisper-small`, revision `973afd24965f72e36ca33b3055d56a652f456b4d`,
  and `whisper-large-v3-turbo`, revision `41f01f3fe87f28c78e2fbf8b568835947dd65ed9`.
- Source and license: <https://github.com/openai/whisper>, MIT.
- Local FP16 CTranslate2 conversions are not bundled. Source revisions, converted
  file hashes and the retained official license are recorded in
  PC validation.

## Conversation PDF and image analysis

- pypdfium2 role: local PDF text extraction and page rendering; validated release: 5.14.0
- Binding license: Apache-2.0 OR BSD-3-Clause; documentation: CC-BY-4.0
- Source: <https://github.com/pypdfium2-team/pypdfium2>
- Bundled PDFium and native dependencies retain their own notices. The tested
  platform wheel's license bundle is preserved under
  [`third_party/licenses/pypdfium2-5.14.0/`](third_party/licenses/pypdfium2-5.14.0/).
  Other platforms/builds must retain their corresponding wheel notices.
- Vision runtime: llama.cpp / libmtmd, <https://github.com/ggml-org/llama.cpp>.
  Runtime code licensing does not determine the model-weight license.
- Tested model/projector source: Google `gemma-4-E2B-it-qat-q4_0-gguf`, revision
  `675cff42a74c774d6cb76f76d8eacb49b48c9b93`.
  The official model card declares Apache-2.0. Preserve that model card, source,
  hashes and applicable notices when distributing weights.
- Model source: <https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf/tree/675cff42a74c774d6cb76f76d8eacb49b48c9b93>.
- Local OCR: Tesseract 5.5.0 (PC validation; Jetson originally 5.3.4) with official `tessdata_fast` Traditional Chinese
  and English weights, Apache-2.0. Engine lineage is HP / Google; current
  upstream maintenance is community based. Complete training-data provenance
  was not audited and is not asserted to be exclusively from any region.
- OCR sources: <https://github.com/tesseract-ocr/tesseract> and
  <https://github.com/tesseract-ocr/tessdata_fast>.
- Tested Ubuntu package copyright/license notices and upstream license texts:
  [`third_party/licenses/tesseract/`](third_party/licenses/tesseract/).

## Console fonts

- JetBrains Mono (JetBrains), bundled into the console build through
  `@fontsource/jetbrains-mono@5.3.0`.
- License: SIL Open Font License 1.1 (OFL-1.1); the packaging is MIT. The OFL
  text ships in the package's `LICENSE` file under `web/node_modules/` and must
  be kept with any redistributed font files.
- Sources: <https://github.com/JetBrains/JetBrainsMono>,
  <https://github.com/fontsource/font-files>.
- Other text uses the system's installed Noto Sans TC or Noto Sans CJK TC; it is not bundled.

## Gemma 4 language model

- Role: main local LLM (`gemma-4-E2B_q4_0-it.gguf`) and its vision projector
  (`gemma-4-E2B-it-mmproj.gguf`), served by llama.cpp
- Source: Google `google/gemma-4-E2B-it-qat-q4_0-gguf`,
  <https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf>
- License: Apache-2.0, per the model cards of that repository,
  `google/gemma-4-E2B-it` and `google/gemma-4-E2B`, and the linked Gemma 4
  license page <https://ai.google.dev/gemma/docs/gemma_4_license> (checked
  2026-10-29)
- The Gemma Terms of Use do not apply to Gemma 4: they cover only the models
  listed in their appendix (Gemma 1 to TranslateGemma) and refer Gemma 4 to its
  own license. Commercial use carries no revenue or user threshold. Following
  the Gemma Prohibited Use Policy is still recommended.
- Earlier Gemma generations (1 to 3) use the Gemma Terms of Use, whose use
  restrictions flow downstream. Do not apply this Gemma 4 statement to them.
- The weights are not bundled in this repository. When distributing them,
  include the Apache-2.0 license text and keep the model card and notices.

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
- Embedding server: the host's llama.cpp `llama-server`, run CPU-only on
  loopback (`127.0.0.1:11437`) via `services/llm/scripts/knowledge_embedding.sh`
  (MIT; <https://github.com/ggml-org/llama.cpp>)
- BGE-M3 role: recommended multilingual embedding model; source and model card:
  <https://huggingface.co/BAAI/bge-m3>

Embedding model weights and uploaded documents are not bundled in the Nova
Avatar repository. Installed Python package metadata and licenses remain in
the Python environment; check model cards and document rights before
redistribution, as the root Apache-2.0 license does not relicense them.

## ER-NeRF, TalkingGaussian, and UltraLight

These avatar engines were removed from this repository on 2026-11-24 and are
no longer bundled. Earlier revisions in the Git history still contain them
with their embedded notices; some TalkingGaussian submodules in those revisions
carry explicit non-commercial research/evaluation terms, which remain
controlling for those files.

## Optional TTS backends

The TTS engines are Edge TTS, Google Cloud Text-to-Speech and NVIDIA MagpieTTS.
Verify the exact
code, service, voice, model, and checkpoint terms before redistribution or
commercial packaging. The Console engine catalog shows each engine's usage
classification in its label.

### Google Cloud Text-to-Speech

- Usage classification: **Paid API**
- The optional character training workflow uses synthesized speech as the
  soundtrack of a lip synchronization training video. Live and
  offline synthesis are billed to the same Google Cloud project.
- Role: optional cloud TTS engine (`googletts`) calling the documented Google
  Cloud Text-to-Speech REST API (`https://texttospeech.googleapis.com/v1/text:synthesize`
  and `https://texttospeech.googleapis.com/v1/voices`).
- Server-side credentials: Service Account JSON (`NOVA_GOOGLE_TTS_CREDENTIALS`,
  `GOOGLE_APPLICATION_CREDENTIALS`, or git-ignored `config/google_tts.env`;
  symlinks rejected, RS256 JWT exchanged for an OAuth2 Bearer token) as the
  primary path, with backward-compatible fallback to an operator API key
  (`NOVA_GOOGLE_TTS_API_KEY` / `GOOGLE_TTS_API_KEY`) or Application Default
  Credentials. Credentials are kept strictly on the server and are never
  accepted from or returned to the browser.
- Nova Avatar does not meter or cap usage. Set Google Cloud budgets, quotas and
  billing alerts in the Google Cloud Console.
- Usage, billing, and commercial terms are governed by the operator's Google
  Cloud Platform service agreement.

### NVIDIA MagpieTTS

- Usage classification: **NVIDIA Open Model License** (the model card states the
  model is ready for commercial use; review the
  [license](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license)
  before redistribution).
- Role: optional local TTS engine (`magpietts`). Nova Avatar bundles neither the
  runtime nor the weights; `services/tts/scripts/setup-magpie-tts.sh` builds and
  downloads them on the operator's machine.
- Runtime: [NVIDIA/NeMo-Speech.cpp](https://github.com/NVIDIA/NeMo-Speech.cpp)
  v0.4.0 (commit `0ebf18b708e45a699177cb90814f81217eb0e598`), Apache-2.0,
  Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. Its own
  `THIRD_PARTY_NOTICES.md` lists everything it incorporates; the build used here
  includes llama.cpp / ggml (MIT), Open JTalk with MeCab and the NAIST Japanese
  dictionary (BSD-3-Clause and the notices in their `COPYING` files), CppJieba and
  limonp (MIT), jieba, pypinyin and pypinyin-dict data (MIT), and links the NVIDIA CUDA runtime
  (NVIDIA Software License Agreement and CUDA Supplement).
- Weights: [`nvidia/magpie_tts_multilingual_357m`](https://huggingface.co/nvidia/magpie_tts_multilingual_357m)
  (with its tokenizer dictionaries) and
  [`nvidia/nemo-nano-codec-22khz-1.89kbps-21.5fps`](https://huggingface.co/nvidia/nemo-nano-codec-22khz-1.89kbps-21.5fps),
  both under the NVIDIA Open Model License.

### Edge TTS

- Usage classification: **Development only**
- Edge TTS calls the non-public Microsoft Edge read-aloud endpoint. No formal
  commercial license or service agreement covers that endpoint, and the venue
  cannot synthesize speech without Internet access.
- Do not use Edge TTS as the speech engine of a commercial or production
  deployment.

## Models, weights, and datasets

Model weights and datasets are not relicensed by Nova Avatar. A usable code
license does not imply that associated weights, training data, voices, or
generated assets have the same permissions. Distributors are responsible for
reviewing the exact artifacts they ship.

## DDGS (public web search)

- Role: optional-at-use public search for role-owned web search, pinned to `ddgs==9.14.4`
- Usage classification: **Research / Non-commercial** for the keyless search path. It scrapes
  the DuckDuckGo and Brave search pages rather than calling a licensed API, so the MIT
  license of the package gives no right to use those services commercially.
- License: MIT
- Source: <https://github.com/deedy5/ddgs>
- Installed package metadata and license remain in the Python distribution.
- Nova Avatar uses explicitly selected DuckDuckGo and Brave backends. Search queries
  leave the deployment host; search providers and retrieved websites retain their
  own terms. The package license does not grant rights over retrieved web content
  or guarantee availability of search services.
- For commercial use, configure a Brave Search API key (`NOVA_BRAVE_API_KEY` or
  `config/brave.env`). With a key set, web search calls only the paid Brave Search API
  (`https://api.search.brave.com/res/v1/web/search`) and never falls back to the keyless
  path. The operator must hold a plan whose terms cover the intended use, including any
  limits on storing or caching results; Nova Avatar ships no key and does not relicense the
  service or the retrieved content.
- Unsloth Studio was consulted as an architectural reference; no AGPL Studio code
  was copied into this integration.
