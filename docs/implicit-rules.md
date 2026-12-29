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

1. **`silero_vad` import side-effect**: Importing `silero_vad` sets PyTorch's process-wide thread count (`torch.set_num_threads(1)`), affecting any CPU PyTorch tensor ops (e.g., MuseTalk Whisper log-mel if run on CPU).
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
