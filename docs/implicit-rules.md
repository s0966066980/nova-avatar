<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# Nova Avatar Implicit Engineering Rules & Invariants

This document captures verified invariants from the codebase that are not obvious from a single file and will silently break behavior or performance if violated.

## 1. Configuration Precedence & State Directories

1. **Layer order**:
   1. Base YAML (`--config <path>` or `config/config.yaml`). `${ENV_VAR}` is expanded only when set in OS env (`src/config/loader.py`).
   2. `runtime_overrides.yaml` deep-merged from `get_state_dir()` (`NOVA_AVATAR_STATE_DIR`). Disabled only when `NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED` is `0`/`false`.
   3. `pending_settings.json` replayed on `app.on_startup` *after* model/LLM prewarm, and on last WebRTC disconnect (`src/server/deferred_settings.py`).
   4. Server-side secrets: OS env > `NOVA_AVATAR_SECRETS_DIR/<file>.env` (default `config/`) > `config.yaml` only when `base_url` matches the preset/config host.
2. **State directory split**: `runtime_overrides.yaml` and `knowledge_settings.yaml` follow `NOVA_AVATAR_STATE_DIR`, whereas `pending_settings.json` lives beside `--config` (`Path(state.config_path).resolve().parent`).
3. **Persistence traps**:
   - `persist_runtime_overrides` always writes `stage.board_preview = False` and `asr.mode = "server"`.
   - `load_runtime_overrides()` unconditionally strips `llm.api_key` when `llm.provider == "openai"`.
   - `persist_runtime_overrides` lazily imports `src.avatars.mouth_quality` (OpenCV) inside the write function so offline reads (`check-integration.py`) don't require OpenCV.
   - `StageConfig.idle_reset_seconds` dataclass default is `3`, while `config_jetson*.yaml` and `overrides.py` default to `10`.
4. **Embedding config inversion**: For external `NOVA_EMBEDDING_URL`, OS env wins over `knowledge_settings.yaml`. For local supervised mode, `knowledge_settings.yaml` wins over `NOVA_EMBEDDING_*` env vars so console selection stays authoritative.

## 2. Threading, Event Loop & Lock Discipline

1. **`silero_vad` import side-effect**: Importing `silero_vad` sets PyTorch's process-wide thread count (`torch.set_num_threads(1)`). `SileroVAD` now saves and restores `torch.get_num_threads()` around loading (`src/vad/engines/silero.py`), and `config_jetson.yaml` uses CPU VAD so 512-sample frames don't contend on CUDA.
2. **Single-worker executors**:
   - `VoiceTurnSession._voice_executor` must stay `max_workers=1` to preserve Silero stateful frame ordering (`src/server/voice_session.py`).
   - `LocaleRoutingTTS._synth_executor` must stay `max_workers=1` (`src/tts/router.py`).
3. **Drain even when gated**: While `_gate_open` is `False`, `consume_track` must still `await track.recv()` to drain the aiortc uplink without blocking on Silero.
4. **Loop marshaling**: Cross-thread callbacks (LLM worker, TTS failure, proximity reader) must dispatch via `loop.call_soon_threadsafe` or `run_coroutine_threadsafe` and re-check `_is_current(turn_id, generation)` *inside* the loop callback.
5. **Lock rules**:
   - `_SWITCH_LOCK` is non-reentrant and acquired **non-blocking** (`acquire(blocking=False)`); contention returns HTTP `409`.
   - Never hold `_fragment_lock` across `_emit()`.
   - Never call `_cancel_job` (blocking `future.result`) while holding `LocaleRoutingTTS._state_lock`.
   - `HumanPlayer._stop()` must NOT synchronously `thread.join()` on the running asyncio loop (deadlocks `wait_media_coroutine`); spawn a daemon joiner thread instead.
   - `wait_media_coroutine` polls `future.result(timeout=0.1)` until `quit_event` is set.
6. **Subprocess ownership**: `mp.set_start_method("spawn")` runs before CUDA init. Only **owned** `llama-server` `Popen` handles are terminated on shutdown; however, `stop_llama_on_port()` terminates an existing `llama-server` on the configured port when switching GGUF models.

## 3. Jetson AGX Orin Unified Memory & GPU Lifecycle

1. **`nvidia-smi` fallback**: Orin returns `"Not Supported"` for free VRAM; `cuda_free_mb()` must fall back to `torch.cuda.mem_get_info()`, otherwise `llama-server` falls back to `ngl=0`.
2. **CPU offload ≠ freed memory**: On unified memory, moving PyTorch weights to CPU does not free memory. When TRT engines (`unet_engine_path` / `tiny_vae_engine_path`) load cleanly, PyTorch UNet / SD-VAE are not instantiated; fallback triggers `_release_engine()` + `gc.collect()` + `torch.cuda.empty_cache()` first.
3. **TAESD scaling & mutual exclusion**: `vae_engine_path` and `tiny_vae_*` are mutually exclusive. TAESD expects already-scaled SD latents (`scaling_factor == 1.0`); dividing by `0.18215` corrupts output.
4. **Custom MuseTalk weights**: When `weights_id != ""`, `prepare_avatar_model()` must pop the default `unet_engine_path` and only attach `.local/jetson/weights/<id>/musetalk-unet-fp16.engine` if present.
5. **Build-time VAE**: Avatar build uses a short-lived encoder-only SD-VAE (`drop_decoder()`) and frees it before `FaceParsing` loads.
6. **CPU-only embedding**: `EmbeddingSupervisor` forces `CUDA_VISIBLE_DEVICES=""` and `-ngl 0 -np 1` so embeddings never compete for GPU memory.

## 4. Audio Master Clock, Playback Fence & Turn Isolation

1. **Asymmetric pacing clock**: Audio and video share one `_MediaPacingClock`. Only audio (`lag > 2 ms`) calls `rebase()`; video never calls `rebase()` and skips late frames instead.
2. **No `asyncio.wait_for` in `recv()`**: `PlayerStreamTrack.recv()` uses `asyncio.wait` to avoid Python 3.10/3.11 cancellation-swallowing bugs and emits idle silence on timeout so the clock never stalls.
3. **Double generation fence**: Check `accepts_media(eventpoint, stage)` at enqueue, worker, dequeue, and **again after `await next_timestamp()`**.
4. **Played-only commit**: `assistant_fragment` is emitted and committed to memory only after `on_output_audio_frame` observes a non-silent sample (`max(|samples|) > 0`) for that `fragment_sequence`.
5. **Green-screen ROI**: `scene_compose_hint()` returns the non-zero mask bbox inside `face_box ∩ mask_box` (never union) and returns `(None, None)` during crossfades or custom frames.
6. **Stall watchdog & circuit breaker**: `OUTPUT_STALL_FRAMES = 50` (1 s idle), `inter_fragment_timeout_seconds / 0.02` while streaming, and `2×` while `tts.has_pending_work()`. Circuit breaker opens after 3 `visitor` streaming failures in 300 s (60 s cooldown).

## 5. Single Session, Takeover & Deferred Settings

1. **Zero-`await` slot reservation**: `webrtc.offer()` must perform capacity check and `state.add_session(...)` with no `await` in between.
2. **Takeover flush**: Emitting `session_displaced` yields `asyncio.sleep(0.02)` so the DataChannel flushes before closing displaced stage sessions.
3. **Deferred endpoints**: Five routes use `@defer_when_connected` (`set_llm_model`, `set_vad_settings`, `set_stt_settings`, `set_avatar`, `set_musetalk_weights`). `set_tts_settings` is intentionally excluded and returns HTTP `409` while connected.
4. **Replay rules**: Request body is captured before checking `state.avatar_streams`. During `apply_pending()`, HTTP `4xx` discards that invalid item while preserving `last_error`; HTTP `5xx` or exceptions stop replay and keep remaining items for retry.

## 6. TTS 4-Locale Contract

- Only `edgetts`, `googletts`, `melotts`, and `magpietts` (with empty `variant`) are allowed as main engine or per-locale override.
- `LocaleRoutingTTS` wraps the engine only when `locale_overrides` has at least one non-empty entry and **never silently falls back** on routing or synthesis errors.
- Switching away from `magpietts` (neither main nor override) immediately calls `unload_magpietts()`.

## 7. Security Boundaries

- **SSRF**: Cloud LLM URLs reject non-`http(s)`, credentials, metadata hostnames, and link-local/unspecified/multicast IPs (including IPv4-mapped IPv6 and `inet_aton` integer/octal forms). Preset API keys never attach to non-matching hosts.
- **Symlink rejection**: All `.env` files, service account JSON components, record downloads, static assets, GGUF paths, embedding weights, and MuseTalk weight uploads reject symlinks and path escapes.
- **Loopback & CORS**: `is_loopback_request` verifies `request.remote` *and* every hop in `X-Forwarded-For`. CORS enumerates exact local origins (never `*` with credentials).
- **Session guard**: `client_id` precedence is `X-Client-Id` > query param > JSON body (capped at 128 chars).

## 8. Stage & Proximity Protocol

- DataChannel name must be `"voice-events"` (`ordered: true`); clients drop events with `seq <= lastSeq`.
- Stage 2-phase idle reset: Phase 1 (`min(idle_reset_seconds, 120)`) clears board/caption while preserving history; Phase 2 (`120 s`) runs `reset_conversation()` and re-locks proximity if enabled.
- Proximity trigger enforces hysteresis (`leave_distance_m >= trigger_distance_m + 0.05`), dwell, absent reset, and cooldown; frontend locks mic capture until `proximity_locale_select` is sent.
- When `stage.composer_enabled == False`, `/human` (`type: "chat"`) allows only attachment-free text matching the configured `recommended_prompts`.

## 9. Avatar Assets, Geometry & TensorRT Contracts

1. **Restricted deserialization & `.pkl -> .json` migration** (`src/avatars/asset_io.py`): `latents.pt` uses `torch.load(..., weights_only=True)`; `coords`/`mask_coords` are bounded to `16 MiB` and validated to 4 finite non-bool numbers. Legacy `.pkl` files use `_CoordsUnpickler` and atomically migrate to `.json` on first load.
2. **Build frame filtering & `avator_info.json` spelling** (`src/avatars/builder.py`, `src/avatars/catalog.py`): `extract_frames` caps imports at `MAX_FRAMES = 300`; frames missing a face are deleted and renumbered densely to keep `full_imgs/`, `mask/`, `coords.json`, `mask_coords.json`, and `latents.pt` index-aligned. `avator_info.json` (intentional upstream typo) is the metadata filename read everywhere. `overwrite=True` moves the old directory to a `.bak-*` sibling before `work_dir.rename(dest)` and restores it on error.
3. **Face-detector color & margin conventions** (`src/avatars/face_detectors.py`): OpenCV loads BGR while S3FD and `AnimeFaceDetector` require RGB. S3FD adds `(0.02, 0.06)` box margins; `anime` detector uses `(0.0, 0.0)` margins with `smooth_boxes(median=25, mean=13)` smoothing.
4. **Custom UNet ceiling** (`src/avatars/weights.py`): Uploaded `musetalk.json` must match `{in_channels: 8, out_channels: 4, cross_attention_dim: 384}` and every hyperparameter must be `<=` diffusers' `UNet2DConditionModel` defaults (`sample_size=64`).
5. **TensorRT I/O & fallback** (`src/avatars/musetalk/inference_optimization.py`): `_import_tensorrt()` falls back to `tensorrt_bindings`. `TensorRTUNet` requires FP16 `sample [N,8,32,32]`, `encoder_hidden_states [N,50,384]`, `latent [N,4,32,32]` at timestep `0` (verified once per `(id, _version, data_ptr, shape)` and chained via `record_stream` + `caller_stream.wait_stream`). `TensorRTTinyVAEDecoder` outputs `[0, 1]` RGB directly and converts to `uint8 BGR` on GPU before D2H copy. Any runtime error permanently sets `self._failed = True` on that instance.
6. **MuseTalk runtime thresholds & caches** (`src/avatars/musetalk/avatar.py`, `mouth_continuity.py`, `avatar_transition.py`, `audio_stream_handler.py`):
   - `MOUTH_ACTIVITY_THRESHOLD = 1e-4` downgrades near-silent TTS frames to idle and bypasses Whisper/UNet.
   - `startup_batch_size = min(batch_size, 4)` and `_refresh_idle_lookahead` strips untagged idle lookahead only when `av_offset_frames() == 0`. `av_offset_ms` is clamped to `[-stride_left_size, max(0, stride_right_size - 2)]`.
   - `MouthContinuityController` and `AvatarTransitionController` cache ROI-only masks/patches sized to `max(16, len(frames))` and permanently disable themselves on runtime exception so visuals never stall audio.
   - Post-processing order is fixed: `paste_back_frame` → `_compose_avatar_transition` → `limit_video_height` → `scene_service.compose` → `cv2.putText("Nova Avatar", ...)`. Green-screen keying is opt-in via `avator_info.json` (`green_screen: true`), with legacy exception only for `musetalk_avatar`.
   - `SceneService` caches chromakey mattes (`_MATTE_CACHE_MAX = 512`) and writes/archives background `.json` metadata sidecars *last*.

## 10. WebRTC, Sample Rates, VAD & TTS Worker Contracts

1. **Negotiation, codec & encoder** (`src/server/routes/webrtc.py`, `src/utils/webrtc.py`, `web/src/replyPlayout.js`):
   - Video codec preference is forced to `H264 → VP8 → rtx`. `configure_fast_h264_encoder()` switches `aiortc`'s `libx264` from default `medium` to `preset="ultrafast"`, `threads="2"`.
   - LAN offers use `iceServers: []`; STUN is opt-in via `params["stun_server"]`. `CONNECT_TIMEOUT_SECONDS = 30.0` closes peers stuck in `new`/`connecting`; `disconnected` waits 3 s before cleanup. `create_avatar` is wrapped in `asyncio.shield` and awaited even on `CancelledError`.
   - Frontend sets `event.receiver.jitterBufferTarget = 60` ms on audio only. Video pacing anchors on the ideal frame grid (`current_frame_count * 0.040`) and applies a hard 40 ms release floor only after a real (`> 10 ms`) late frame (`_video_prev_late`).
2. **Sample rates & resampling** (`src/asr/engines/whisper.py`, `src/tts/engines/_neural_common.py`):
   - Internal pipeline PCM is **16 kHz mono**, 20 ms (`320` samples). `WhisperASR.transcribe_pcm` uses the zero-WAV float32 fast path only at `sample_rate == 16000` with `beam_size=1, best_of=1, temperature=0.0`.
   - `resample_pcm` uses `scipy.signal.resample_poly(..., padtype="line")` when `max(up, down) <= 512`, otherwise linear `np.interp`.
3. **VAD & rejection gates** (`src/vad/segmenter.py`, `src/server/voice/audio_capture.py`):
   - Silero uses fixed 32 ms / 512-sample frames at 16 kHz. Discarded noise bursts (crossed `speech_start_ms`, dropped below `min_speech_ms`) must cancel `_turn_context`, clear `_turn_id`, and call `_refresh_gate()`.
4. **TTS worker IPC, isolation & buffer thresholds**:
   - **MagpieTTS FD-1 isolation** (`scripts/workers/magpietts_worker.py`): dups FD 1 for framed JSON+PCM IPC and redirects FD 1 → FD 2 before loading `libnemo_speech_tts.so` so C++ `printf` cannot corrupt stdout. Uses higher noise-floor trimming (`0.004`/`0.001`) and 20 ms cosine trailing fade.
   - **MeloTTS hidden rewrites** (`scripts/workers/melotts_worker.py`, `src/tts/engines/melo.py`): redirects stdout to stderr, converts Traditional→Simplified (`OpenCC("t2s")`) for `ZH`, transliterates English words for `JP`/`KR`, and auto-routes speaker if text script ratios mismatch.
   - **EdgeTTS** (`src/tts/engines/edge.py`): holds `EDGE_START_BUFFER_SECONDS = 0.24` before releasing first PCM, allows at most 2 prefetches / 1 active socket to avoid HTTP 429, and fails closed without splicing once any PCM is emitted.
   - **Recording paths** (`src/avatars/base.py`, `src/server/routes/video.py`): temp and final recordings live under `get_data_dir() / "records"` (never relative CWD); `end_record` offloads `stop_recording()` via `asyncio.to_thread`.

## 11. LLM Wire Protocol, Context, Attachments & Knowledge Sharding

1. **Dynamic prompt & GBNF grammar** (`src/llm/prompts.py`, `src/llm/reply_contract.py`, `src/llm/engines/openai.py`, `src/llm/llamacpp.py`):
   - When `output_locale != "zh-TW"`, Chinese-only directives are stripped from the base system prompt and a request-only localized language hint is appended to `messages[-1]` without mutating history.
   - For `llamacpp`, `auto_reply_grammar` activates only if exact `AUTO_MODE_PROMPT` is present, caps `max_items` to `[1, 12]`, and forces `temperature = 0.0`. Production wire markers are compact `[[S]]`/`[[B]]`/`[[J]]`/`[[E]]`; `ResponseProtocolParser` accepts both compact and legacy (`[[MODE:SIMPLE]]`, `[[MODE:BOARD]]`, `[[SPEECH]]`, `[[BOARD_JSON]]`, `[[END]]`, Chinese) markers.
   - `llama-server` auto-attaches `--mmproj` only for exact `gemma-4-E2B_q4_0-it.gguf` + `gemma-4-E2B-it-mmproj.gguf`. HTTP 503 from `/health` means loading (wait, do not kill owned process). `stop_llama_on_port()` never exposes raw `/proc/<pid>/cmdline`.
2. **Context capacity & attachments** (`src/llm/context_usage.py`, `src/server/attachments.py`, `src/utils/pdf_lock.py`):
   - Local `llamacpp` without images skips `/apply-template` + `/tokenize` when estimate `< 70%` of cached `/props` `n_ctx` (15 s TTL). Exceeding capacity raises `ContextCapacityError` without silently pruning history.
   - All `pypdfium2` calls process-wide (`src/server/attachments.py` and `src/knowledge/parsers.py`) must hold shared `src.utils.pdf_lock.PDF_LOCK`.
   - Attachments are local `llamacpp` vision only; `AttachmentQuestion(str)` strips image payloads when committing to `TransactionalHistory`.
3. **Knowledge / Qdrant & embedding switching** (`src/knowledge/service.py`, `src/knowledge/embedding_supervisor.py`, `src/knowledge/settings.py`):
   - Qdrant local stores shard by vector dimension at `storage_dir/qdrant/d{dim}` (`nova_knowledge_{dim}`). Non-empty datasets fail fast on `(embedding_model, embedding_dim)` mismatch.
   - `MAX_CHUNKS = 4`, `MAX_CHUNK_CHARS = 1000` (matches `MAX_SPLIT_CHARS = 1000`). PDF indexing never runs OCR.
   - `knowledge_settings.yaml` uses both in-process `RLock` and cross-process `fcntl.flock`. Local `EmbeddingSupervisor` verifies `/v1/models` matches `model_id` (not just `/health == 200`) and rolls back to the previous model if `activate_model()` fails.

## 12. Frontend Lifecycle, Build Proxy & Startup/Trash Rules

1. **Client ID, tab cleanup & autoplay** (`web/src/sessionTransport.js`, `web/src/composables/useWebRTC.js`, `web/stage.html`):
   - `client_id` persists per-tab in `sessionStorage` (`nova-avatar.session-client.${role}`) so refreshes evict their own slot. Both console and stage send `/api/sessions/release` with `keepalive: true` on `pagehide`/`beforeunload` and await `releasePromise` before reconnecting.
   - Both console and stage fall back to muted playback on `NotAllowedError` while keeping the unmute prompt visible. Console reconnect uses exponential backoff (500 ms → 8 s cap) and retries HTTP `409`/`429`/`502`/`503`/`504` and network `TypeError`.
2. **Board receipts & layout sharing** (`web/src/stageBoardLayout.js`, `web/src/stageCaptionWindow.js`):
   - `board_displayed` receipts commit items to LLM follow-up context only when `board_id === turn_id`. Console preview and `stage.html` share `405×720` reference geometry in `stageBoardLayout.js`.
3. **Vite proxy, SSL mismatch & trash pruning** (`web/vite.config.js`, `src/server/server.py`, `scripts/dev/start-jetson.sh`, `scripts/ops/prune-trash.py`):
   - `vite.config.js` proxy regex must list every top-level aiohttp route; `manualChunks` skips CSS files to preserve cascade order.
   - `run_server` enables SSL whenever both `ssl_cert` and `ssl_key` are non-empty even if `app.ssl` is `false`, whereas `start-jetson.sh` / `vite.config.js` check only `ssl: true`.
   - `start-jetson.sh` pins BLAS/OMP/OpenCV threads to `${NOVA_AVATAR_CPU_THREADS:-1}` and sets `NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED=0` for `--read-aloud`/`--realtime`.
   - Deletions move assets into `.deleted/` folders; nothing auto-empties them without `scripts/ops/prune-trash.py --yes` (uses `max(st_mtime, st_ctime)` via `lstat()`).
