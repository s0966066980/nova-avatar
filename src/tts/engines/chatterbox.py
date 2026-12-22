# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Local Chatterbox TTS engine running in an isolated worker environment."""
from __future__ import annotations

import atexit
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import io
import itertools
import json
import os
from pathlib import Path
from queue import Empty
import subprocess
import threading
import time
from typing import Iterator, Optional
import wave

import numpy as np

from src.config.locale import (
    EDGE_TTS_VOICE_IDS,
    MAGPIETTS_VOICE_IDS,
    MELOTTS_VOICE_IDS,
    canonical_magpietts_voice,
    locale_for_edge_voice,
    locale_for_google_voice,
    normalize_locale,
    prewarm_text_for_voice,
    validate_locale,
    voice_field_for_locale,
)
from src.tts import voice_store
from src.tts.base import BaseTTS, State, sanitize_speech_text
from src.tts.engines._neural_common import WorkerAppError, resample_pcm
from src.tts.pcm_emitter import DirectFrameSink, TurnPCMEmitter
from src.utils.logging import logger
from src.utils.paths import get_cache_dir, get_models_dir, get_project_root

DEFAULT_CHATTERBOX_VARIANT = "multilingual"
SUPPORTED_CHATTERBOX_VARIANTS = frozenset({"multilingual", "turbo"})
DEFAULT_WORKER_SAMPLE_RATE = 24000
TARGET_SAMPLE_RATE = 16000
CHATTERBOX_MAX_PREFETCH_JOBS = 2

_BUILTIN_VOICE_SENTINELS = frozenset(
    {
        "",
        "default",
        "chatterbox",
        "multilingual",
        "turbo",
        "chatterbox-multilingual",
        "chatterbox-turbo",
        "magpietts",
    }
)


def resolve_chatterbox_python() -> Optional[Path]:
    """Return the Python interpreter for the isolated Chatterbox environment, or None."""
    env_bin = os.environ.get("NOVA_CHATTERBOX_PYTHON", "").strip()
    if env_bin:
        candidate = Path(env_bin).expanduser()
        return candidate if candidate.is_file() else None
    root = get_project_root()
    for venv_name in (".venv-chatterbox", ".venv-neural-tts"):
        candidate = root / venv_name / "bin" / "python"
        if candidate.is_file():
            return candidate
    return None


def resolve_chatterbox_variant(
    config=None,
    datainfo: dict | None = None,
    *,
    variant: str | None = None,
) -> str:
    """Resolve and validate the Chatterbox variant (``multilingual`` or ``turbo``)."""
    raw = (
        variant
        if variant is not None and str(variant).strip()
        else (datainfo or {}).get("variant")
        or getattr(getattr(config, "tts", None), "variant", None)
        or DEFAULT_CHATTERBOX_VARIANT
    )
    normalized = str(raw).strip().lower() or DEFAULT_CHATTERBOX_VARIANT
    if normalized not in SUPPORTED_CHATTERBOX_VARIANTS:
        raise ValueError(f"不支援的 Chatterbox 變體: {raw!r}")
    return normalized


def resolve_chatterbox_locale(
    config=None,
    datainfo: dict | None = None,
    *,
    locale: str | None = None,
    variant: str = DEFAULT_CHATTERBOX_VARIANT,
) -> str:
    """Resolve and validate the target locale against the active Chatterbox variant."""
    explicit = locale if isinstance(locale, str) and locale.strip() else None
    if explicit is None and isinstance(datainfo, dict):
        raw_ev_locale = datainfo.get("locale")
        if isinstance(raw_ev_locale, str) and raw_ev_locale.strip():
            explicit = raw_ev_locale

    if explicit is not None:
        resolved = validate_locale(explicit)
    else:
        conv_cfg = getattr(config, "conversation", None)
        resolved = normalize_locale(getattr(conv_cfg, "locale", None))

    if variant == "turbo" and resolved != "en-US":
        raise ValueError(f"Chatterbox-Turbo 僅支援 en-US，不支援 {resolved}")
    return resolved


def _is_builtin_non_custom_voice(candidate: str) -> bool:
    cleaned = candidate.strip()
    if cleaned.lower() in _BUILTIN_VOICE_SENTINELS:
        return True
    if cleaned in EDGE_TTS_VOICE_IDS or cleaned in MELOTTS_VOICE_IDS or cleaned in MAGPIETTS_VOICE_IDS:
        return True
    if canonical_magpietts_voice(cleaned) is not None:
        return True
    if locale_for_edge_voice(cleaned) is not None:
        return True
    if locale_for_google_voice(cleaned) is not None:
        return True
    return False


def resolve_chatterbox_reference_wav(
    config=None,
    datainfo: dict | None = None,
    *,
    locale: str = "zh-TW",
    voice: str | None = None,
    reference_wav_path: str | None = None,
) -> Optional[str]:
    """Resolve optional custom reference WAV path via ``voice_store.resolve_reference_wav``."""
    direct_path = (
        reference_wav_path
        if reference_wav_path is not None and str(reference_wav_path).strip()
        else (datainfo or {}).get("reference_wav_path")
    )
    if direct_path is not None and str(direct_path).strip():
        return str(direct_path).strip()

    if voice is not None:
        candidate = str(voice).strip()
        if not candidate or _is_builtin_non_custom_voice(candidate):
            return None
        return str(voice_store.resolve_reference_wav(candidate))

    if isinstance(datainfo, dict):
        for key in ("voice", "ref_file", "voice_id"):
            if key in datainfo and datainfo[key] is not None:
                candidate = str(datainfo[key]).strip()
                if not candidate or _is_builtin_non_custom_voice(candidate):
                    return None
                return str(voice_store.resolve_reference_wav(candidate))

    if config is None:
        return None

    conv_cfg = getattr(config, "conversation", None)
    field = voice_field_for_locale(locale)
    conv_voice = str(getattr(conv_cfg, field, "") or "").strip()
    if conv_voice and not _is_builtin_non_custom_voice(conv_voice):
        return str(voice_store.resolve_reference_wav(conv_voice))

    tts_ref = str(getattr(getattr(config, "tts", None), "ref_file", "") or "").strip()
    if tts_ref and not _is_builtin_non_custom_voice(tts_ref):
        return str(voice_store.resolve_reference_wav(tts_ref))

    return None


_WorkerAppError = WorkerAppError
_resample_pcm = resample_pcm


def _read_exact(stream, expected_bytes: int) -> bytes:
    if expected_bytes <= 0:
        return b""
    buf = bytearray()
    while len(buf) < expected_bytes:
        chunk = stream.read(expected_bytes - len(buf))
        if not chunk:
            raise RuntimeError("Chatterbox worker closed pipe mid-frame")
        buf.extend(chunk)
    return bytes(buf)


class _ChatterboxWorkerClient:
    """Thread-safe persistent subprocess client for scripts/workers/chatterbox_worker.py."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._req_counter = itertools.count(1)
        self._proc: subprocess.Popen[bytes] | None = None

    def is_running(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def _ensure_started(self) -> subprocess.Popen[bytes]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        python_bin = resolve_chatterbox_python()
        if python_bin is None:
            raise RuntimeError(
                "Chatterbox 環境尚未安裝（找不到 .venv-chatterbox 或 .venv-neural-tts）"
            )
        worker_script = get_project_root() / "scripts" / "workers" / "chatterbox_worker.py"
        if not worker_script.is_file():
            raise RuntimeError(f"找不到 Chatterbox worker: {worker_script}")
        env = os.environ.copy()
        hf_cache = get_models_dir() / "chatterbox"
        if hf_cache.is_dir():
            env.setdefault("HF_HOME", str(hf_cache))
        else:
            env.setdefault("HF_HOME", str(get_cache_dir() / "chatterbox"))
        env.setdefault("NOVA_CHATTERBOX_TRT_DIR", str(get_cache_dir() / "chatterbox-trt"))
        env.setdefault("TOKENIZERS_PARALLELISM", "false")
        self._proc = subprocess.Popen(
            [str(python_bin), str(worker_script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
            env=env,
        )
        return self._proc

    def _write_json(self, proc: subprocess.Popen[bytes], payload: dict) -> None:
        with self._write_lock:
            if proc.poll() is not None or proc.stdin is None:
                raise RuntimeError("Chatterbox worker stdin is closed")
            proc.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            proc.stdin.flush()

    def cancel(self, req_id: str) -> None:
        """Send an asynchronous cancel signal for an in-flight stream request."""
        if not req_id:
            return
        proc = self._proc
        if proc is None:
            return
        with self._write_lock:
            if proc.poll() is not None or proc.stdin is None:
                return
            try:
                proc.stdin.write(
                    (json.dumps({"cmd": "cancel", "req_id": req_id}) + "\n").encode("utf-8")
                )
                proc.stdin.flush()
            except OSError:
                pass

    def request(self, payload: dict) -> tuple[dict, bytes]:
        with self._lock:
            proc = self._ensure_started()
            assert proc.stdin is not None and proc.stdout is not None
            try:
                self._write_json(proc, payload)
                header_raw = proc.stdout.readline()
                if not header_raw:
                    raise RuntimeError("Chatterbox worker exited unexpectedly")
                header = json.loads(header_raw.decode("utf-8"))
                if not header.get("ok"):
                    raise WorkerAppError(header.get("error") or "Chatterbox worker request failed")
                if header.get("format") == "wav":
                    num_bytes = int(header.get("num_bytes") or 0)
                    return header, _read_exact(proc.stdout, num_bytes)
                num_samples = int(header.get("num_samples") or 0)
                if num_samples <= 0:
                    return header, b""
                return header, _read_exact(proc.stdout, num_samples * 4)
            except WorkerAppError:
                raise
            except Exception:
                self.close_unlocked()
                raise

    def stream_synthesize(
        self,
        text: str,
        *,
        variant: str,
        locale: str,
        reference_wav_path: str | None = None,
        cancel_event: threading.Event | None = None,
        on_req_id=None,
    ) -> Iterator[tuple[np.ndarray, int]]:
        """Yield ``(pcm_float32, sample_rate)`` chunks from the worker."""
        with self._lock:
            proc = self._ensure_started()
            assert proc.stdin is not None and proc.stdout is not None
            req_id = f"cb-{next(self._req_counter)}"
            if callable(on_req_id):
                on_req_id(req_id)
            done_seen = False
            pipe_failed = False
            cancel_sent = False

            def _maybe_cancel() -> None:
                nonlocal cancel_sent
                if not cancel_sent and cancel_event is not None and cancel_event.is_set():
                    self.cancel(req_id)
                    cancel_sent = True

            try:
                payload = {
                    "cmd": "synthesize_stream",
                    "req_id": req_id,
                    "text": str(text or ""),
                    "variant": variant,
                    "locale": locale,
                }
                if reference_wav_path:
                    payload["reference_wav_path"] = reference_wav_path
                self._write_json(proc, payload)
                _maybe_cancel()
                while True:
                    _maybe_cancel()
                    header_raw = proc.stdout.readline()
                    if not header_raw:
                        pipe_failed = True
                        raise RuntimeError("Chatterbox worker exited unexpectedly")
                    header = json.loads(header_raw.decode("utf-8"))
                    if not header.get("ok"):
                        done_seen = True
                        raise WorkerAppError(header.get("error") or "Chatterbox synthesis failed")
                    if header.get("type") == "done":
                        done_seen = True
                        return
                    src_sr = int(header.get("sample_rate") or DEFAULT_WORKER_SAMPLE_RATE)
                    num_samples = int(header.get("num_samples") or 0)
                    raw_pcm = _read_exact(proc.stdout, num_samples * 4) if num_samples > 0 else b""
                    if cancel_event is not None and cancel_event.is_set():
                        _maybe_cancel()
                        continue
                    if raw_pcm:
                        yield np.frombuffer(raw_pcm, dtype="<f4").copy(), src_sr
            except WorkerAppError:
                raise
            except Exception:
                pipe_failed = True
                self.close_unlocked()
                raise
            finally:
                if not done_seen and not pipe_failed:
                    if not cancel_sent:
                        self.cancel(req_id)
                    try:
                        while proc.poll() is None:
                            header_raw = proc.stdout.readline()
                            if not header_raw:
                                self.close_unlocked()
                                break
                            header = json.loads(header_raw.decode("utf-8"))
                            if not header.get("ok") or header.get("type") == "done":
                                break
                            num_samples = int(header.get("num_samples") or 0)
                            if num_samples > 0:
                                _read_exact(proc.stdout, num_samples * 4)
                    except Exception:
                        self.close_unlocked()

    def close_unlocked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                if proc.stdin:
                    try:
                        with self._write_lock:
                            proc.stdin.write(b'{"cmd":"shutdown"}\n')
                            proc.stdin.flush()
                    except Exception:
                        pass
                proc.terminate()
                proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self.close_unlocked()


_SHARED_WORKER = _ChatterboxWorkerClient()


def unload_chatterbox_tts(worker: _ChatterboxWorkerClient | None = None) -> bool:
    """Unload any resident Chatterbox model from GPU/CPU memory without killing the worker."""
    target = worker or _SHARED_WORKER
    is_running = getattr(target, "is_running", None)
    if callable(is_running) and not is_running():
        return False
    header, _ = target.request({"cmd": "unload"})
    return bool(header.get("unloaded", True))


def prewarm_chatterbox_tts(
    config=None,
    *,
    variant: str | None = None,
    locale: str | None = None,
    voice: str | None = None,
    worker: _ChatterboxWorkerClient | None = None,
) -> bool:
    """Load the configured Chatterbox variant and run a short warmup pass in the persistent worker."""
    if worker is None and resolve_chatterbox_python() is None:
        return False
    resolved_variant = resolve_chatterbox_variant(config, variant=variant)
    if locale is None and resolved_variant == "turbo":
        resolved_locale = "en-US"
    else:
        resolved_locale = resolve_chatterbox_locale(
            config,
            locale=locale,
            variant=resolved_variant,
        )
    resolved_ref = resolve_chatterbox_reference_wav(
        config,
        locale=resolved_locale,
        voice=voice,
    )
    conv_cfg = getattr(config, "conversation", None) if config is not None else None
    raw_voice = voice if voice is not None else (
        getattr(conv_cfg, voice_field_for_locale(resolved_locale), "") if conv_cfg is not None else ""
    )
    payload: dict[str, object] = {
        "cmd": "prewarm",
        "variant": resolved_variant,
        "locale": resolved_locale,
        "text": prewarm_text_for_voice(raw_voice),
    }
    if resolved_ref:
        payload["reference_wav_path"] = resolved_ref
    target = worker or _SHARED_WORKER
    started = time.perf_counter()
    try:
        header, _ = target.request(payload)
        ok = bool(header.get("ok", False))
        if ok:
            logger.info(
                "[ChatterboxTTS] prewarm ready (variant=%s locale=%s cached=%s) in %.2fs",
                resolved_variant,
                resolved_locale,
                bool(header.get("cached", False)),
                time.perf_counter() - started,
            )
        return ok
    except Exception as exc:
        logger.warning(f"[ChatterboxTTS] prewarm failed ({resolved_variant}): {exc}")
        return False


def shutdown_chatterbox_tts() -> None:
    """Terminate the shared Chatterbox worker process."""
    _SHARED_WORKER.close()


atexit.register(shutdown_chatterbox_tts)


def synthesize_wav_bytes(
    text: str,
    *,
    config=None,
    variant: str | None = None,
    locale: str | None = None,
    voice: str | None = None,
    reference_wav_path: str | None = None,
    sample_rate: int = TARGET_SAMPLE_RATE,
    worker: _ChatterboxWorkerClient | None = None,
) -> bytes:
    """Synthesize speech via Chatterbox and encode as mono 16-bit PCM WAV bytes."""
    resolved_variant = resolve_chatterbox_variant(config, variant=variant)
    resolved_locale = resolve_chatterbox_locale(
        config,
        locale=locale,
        variant=resolved_variant,
    )
    resolved_ref = resolve_chatterbox_reference_wav(
        config,
        locale=resolved_locale,
        voice=voice,
        reference_wav_path=reference_wav_path,
    )
    target_worker = worker or _SHARED_WORKER
    payload: dict[str, object] = {
        "cmd": "synthesize",
        "text": str(text or ""),
        "variant": resolved_variant,
        "locale": resolved_locale,
    }
    if resolved_ref:
        payload["reference_wav_path"] = resolved_ref

    header, raw_pcm = target_worker.request(payload)
    src_sr = int(header.get("sample_rate") or DEFAULT_WORKER_SAMPLE_RATE)
    samples = np.frombuffer(raw_pcm, dtype="<f4").copy() if raw_pcm else np.zeros(0, dtype=np.float32)
    resampled = _resample_pcm(samples, src_sr, target_sr=int(sample_rate))
    pcm16 = np.round(np.clip(resampled, -1.0, 1.0) * 32767.0).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


class _ChatterboxGatedFrameSink:
    """Buffer a prefetched fragment until the playback barrier permits release."""

    def __init__(self, parent) -> None:
        self.parent = parent
        self.first_pcm = threading.Event()
        self._buffer: deque[tuple[np.ndarray, dict]] = deque()
        self._lock = threading.Lock()
        self._released = False
        self._cancelled = False

    def emit(self, samples: np.ndarray, eventpoint: dict) -> None:
        live = False
        with self._lock:
            if self._cancelled:
                return
            if self._released:
                live = True
            else:
                self._buffer.append(
                    (np.asarray(samples, dtype=np.float32).copy(), dict(eventpoint))
                )
        if live:
            self.parent.put_audio_frame(samples, eventpoint)
            self.first_pcm.set()

    def release(self) -> None:
        while True:
            with self._lock:
                if self._cancelled:
                    return
                if not self._buffer:
                    self._released = True
                    return
                samples, eventpoint = self._buffer.popleft()
            self.parent.put_audio_frame(samples, eventpoint)
            self.first_pcm.set()

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            self._buffer.clear()


class ChatterboxTTS(BaseTTS):
    """Local Chatterbox TTS engine supporting Multilingual (4 locales) and Turbo (en-US)."""

    def __init__(self, opt, parent, *, worker: _ChatterboxWorkerClient | None = None):
        super().__init__(opt, parent)
        self._worker = worker or _SHARED_WORKER
        self._owns_worker = worker is not None
        self._active_lock = threading.Lock()
        self._pending_jobs = 0
        self._active_cancel_events: set[threading.Event] = set()
        self._active_req_id: str | None = None
        self._playback_complete_event = threading.Event()
        self._playback_complete_event.set()
        self._prefetch_jobs: deque[dict] = deque()
        self._current_job: dict | None = None
        self._executor_lock = threading.Lock()
        self._synth_executor: ThreadPoolExecutor | None = None

    def _ensure_synth_executor(self) -> ThreadPoolExecutor:
        with self._executor_lock:
            if self._synth_executor is None:
                self._synth_executor = ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix="chatterbox-synth",
                )
            return self._synth_executor

    def _close_synth_executor(self) -> None:
        with self._executor_lock:
            executor = self._synth_executor
            self._synth_executor = None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def _iter_pcm_chunks(
        self,
        text: str,
        *,
        variant: str,
        locale: str,
        reference_wav_path: str | None,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[np.ndarray]:
        if hasattr(self._worker, "stream_synthesize"):
            def _capture_req_id(req_id: str) -> None:
                with self._active_lock:
                    self._active_req_id = req_id

            for chunk, src_sr in self._worker.stream_synthesize(
                text,
                variant=variant,
                locale=locale,
                reference_wav_path=reference_wav_path,
                cancel_event=cancel_event,
                on_req_id=_capture_req_id,
            ):
                resampled = _resample_pcm(chunk, src_sr, target_sr=self.sample_rate)
                if resampled.size > 0:
                    yield resampled
            return

        payload: dict[str, object] = {
            "cmd": "synthesize",
            "text": str(text or ""),
            "variant": variant,
            "locale": locale,
        }
        if reference_wav_path:
            payload["reference_wav_path"] = reference_wav_path
        header, raw_pcm = self._worker.request(payload)
        if raw_pcm:
            src_sr = int(header.get("sample_rate") or DEFAULT_WORKER_SAMPLE_RATE)
            arr = np.frombuffer(raw_pcm, dtype="<f4").copy()
            resampled = _resample_pcm(arr, src_sr, target_sr=self.sample_rate)
            if resampled.size > 0:
                yield resampled

    def prewarm(
        self,
        *,
        variant: str | None = None,
        locale: str | None = None,
        voice: str | None = None,
    ) -> bool:
        """Warm up the configured Chatterbox variant in the worker."""
        resolved_variant = resolve_chatterbox_variant(self.config, variant=variant)
        resolved_locale = resolve_chatterbox_locale(
            self.config,
            locale=locale,
            variant=resolved_variant,
        )
        resolved_ref = resolve_chatterbox_reference_wav(
            self.config,
            locale=resolved_locale,
            voice=voice,
        )
        payload: dict[str, object] = {
            "cmd": "prewarm",
            "variant": resolved_variant,
            "locale": resolved_locale,
            "text": prewarm_text_for_voice(
                getattr(
                    getattr(self.config, "conversation", None),
                    voice_field_for_locale(resolved_locale),
                    "",
                )
            ),
        }
        if resolved_ref:
            payload["reference_wav_path"] = resolved_ref
        try:
            header, _ = self._worker.request(payload)
            return bool(header.get("ok", False))
        except Exception as exc:
            logger.warning(f"[ChatterboxTTS] prewarm failed ({resolved_variant}): {exc}")
            return False

    def synthesize_pcm(
        self,
        text: str,
        *,
        variant: str | None = None,
        locale: str | None = None,
        voice: str | None = None,
        reference_wav_path: str | None = None,
    ) -> np.ndarray:
        """Synchronously synthesize 16 kHz mono float32 PCM."""
        resolved_variant = resolve_chatterbox_variant(self.config, variant=variant)
        resolved_locale = resolve_chatterbox_locale(
            self.config,
            locale=locale,
            variant=resolved_variant,
        )
        resolved_ref = resolve_chatterbox_reference_wav(
            self.config,
            locale=resolved_locale,
            voice=voice,
            reference_wav_path=reference_wav_path,
        )
        chunks = [
            chunk
            for chunk in self._iter_pcm_chunks(
                text,
                variant=resolved_variant,
                locale=resolved_locale,
                reference_wav_path=resolved_ref,
            )
            if chunk.size > 0
        ]
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        if len(chunks) == 1:
            return chunks[0]
        return np.concatenate(chunks)

    def flush_talk(self) -> None:
        super().flush_talk()
        with self._active_lock:
            for ev in self._active_cancel_events:
                ev.set()
            req_id = self._active_req_id
            self._playback_complete_event.set()
        if req_id and hasattr(self._worker, "cancel"):
            self._worker.cancel(req_id)
        current = self._current_job
        if current is not None:
            current["cancel_event"].set()
            current["sink"].cancel()
        for job in list(self._prefetch_jobs):
            job["cancel_event"].set()
            job["sink"].cancel()

    def has_pending_work(self) -> bool:
        with self._active_lock:
            pending = self._pending_jobs > 0 or not self._playback_complete_event.is_set()
        return pending or bool(self._prefetch_jobs) or super().has_pending_work()

    def close(self) -> None:
        self.flush_talk()
        self._cancel_job(self._current_job)
        self._current_job = None
        self._cancel_prefetch_jobs()
        self._close_synth_executor()
        if self._owns_worker and hasattr(self._worker, "close"):
            self._worker.close()

    def _synthesize_to_sink(
        self,
        msg: tuple[str, dict],
        sink,
        cancel_event: threading.Event,
    ) -> None:
        text, textevent = msg
        event_dict = dict(textevent) if isinstance(textevent, dict) else {}
        is_preview = bool(event_dict.get("preview"))
        if event_dict.get("prewarm"):
            prewarm_voice = (
                event_dict.get("voice")
                if "voice" in event_dict
                else event_dict.get("ref_file")
            )
            self.prewarm(
                variant=event_dict.get("variant"),
                locale=event_dict.get("locale"),
                voice=prewarm_voice,
            )
            return

        if self.state != State.RUNNING:
            return

        speech_text = sanitize_speech_text(text)
        if not speech_text:
            if is_preview:
                raise RuntimeError("Chatterbox TTS preview text is empty")
            self.notify_fragment_synthesis_failed(event_dict, "tts_empty_audio")
            return

        turn_id = event_dict.get("turn_id")
        with self._active_lock:
            self._pending_jobs += 1
            self._active_cancel_events.add(cancel_event)
            self._active_req_id = None
            if turn_id is not None:
                self._playback_complete_event.clear()

        start_time = time.perf_counter()
        emitter = TurnPCMEmitter(
            self,
            speech_text,
            event_dict,
            frame_sink=sink,
        )
        slice_size = max(self.chunk * 4, 1280)
        try:
            variant = resolve_chatterbox_variant(self.config, event_dict)
            locale = resolve_chatterbox_locale(self.config, event_dict, variant=variant)
            ref_wav = resolve_chatterbox_reference_wav(self.config, event_dict, locale=locale)

            for pcm_chunk in self._iter_pcm_chunks(
                speech_text,
                variant=variant,
                locale=locale,
                reference_wav_path=ref_wav,
                cancel_event=cancel_event,
            ):
                if self.state != State.RUNNING or cancel_event.is_set() or emitter.cancelled:
                    cancel_event.set()
                    break
                for offset in range(0, pcm_chunk.size, slice_size):
                    if self.state != State.RUNNING or cancel_event.is_set() or emitter.cancelled:
                        cancel_event.set()
                        break
                    emitter.feed_pcm(pcm_chunk[offset : offset + slice_size])
                if cancel_event.is_set():
                    break

            if self.state == State.RUNNING and not cancel_event.is_set() and not emitter.cancelled:
                emitter.finish_pcm()
                if not emitter.emitted:
                    if is_preview:
                        raise RuntimeError("Chatterbox TTS returned empty audio")
                    self.notify_fragment_synthesis_failed(event_dict, "tts_empty_audio")
                else:
                    logger.info(
                        "[ChatterboxTTS] variant=%s locale=%s synthesized in %.3fs",
                        variant,
                        locale,
                        time.perf_counter() - start_time,
                    )
        except Exception as exc:
            logger.error("[ChatterboxTTS] synthesis failed: %s", exc)
            if is_preview:
                raise
            if not emitter.emitted and event_dict:
                self.notify_fragment_synthesis_failed(event_dict, "tts_synthesis_failed")
        finally:
            with self._active_lock:
                self._active_cancel_events.discard(cancel_event)
                self._pending_jobs = max(0, self._pending_jobs - 1)
                if self._pending_jobs == 0:
                    self._active_req_id = None
                    self._playback_complete_event.set()

    def _launch_stream(self, msg: tuple[str, dict], *, gated: bool) -> dict:
        sink = _ChatterboxGatedFrameSink(self.parent) if gated else DirectFrameSink(self.parent)
        cancel_event = threading.Event()
        future: Future = self._ensure_synth_executor().submit(
            self._synthesize_to_sink,
            msg,
            sink,
            cancel_event,
        )
        return {"msg": msg, "sink": sink, "cancel_event": cancel_event, "future": future}

    def _finish_job(self, job: dict) -> bool:
        try:
            job["future"].result(timeout=0.05)
        except FuturesTimeoutError:
            return False
        except Exception:
            logger.exception("[ChatterboxTTS] prefetch job failed")
        return True

    def _playback_ended(self, job: dict) -> bool:
        eventpoint = job["msg"][1]
        if not isinstance(eventpoint, dict) or not eventpoint.get("turn_id"):
            return True
        ended = getattr(self.parent, "fragment_playback_ended", None)
        return bool(ended(eventpoint)) if callable(ended) else True

    def _cancel_job(self, job: Optional[dict]) -> None:
        if job is None:
            return
        job["cancel_event"].set()
        job["sink"].cancel()
        try:
            job["future"].result(timeout=2)
        except Exception:
            pass

    def _cancel_prefetch_jobs(self) -> None:
        while self._prefetch_jobs:
            self._cancel_job(self._prefetch_jobs.popleft())

    def _launch_queued_prefetches(self) -> None:
        while (
            self.state == State.RUNNING
            and len(self._prefetch_jobs) < CHATTERBOX_MAX_PREFETCH_JOBS
        ):
            try:
                msg = self.msgqueue.get_nowait()
            except Empty:
                return
            self._prefetch_jobs.append(self._launch_stream(msg, gated=True))

    def process_tts(self, quit_event) -> None:
        current: dict | None = None
        try:
            while not quit_event.is_set():
                if current is None:
                    if self._prefetch_jobs:
                        current = self._prefetch_jobs.popleft()
                        self._current_job = current
                        if self.state != State.RUNNING:
                            self._cancel_job(current)
                            current = None
                            self._current_job = None
                            self._synthesis_active.clear()
                            continue
                        current["sink"].release()
                    else:
                        try:
                            msg = self.msgqueue.get(block=True, timeout=1)
                        except Empty:
                            continue
                        if isinstance(msg[1], dict) and msg[1].get("prewarm"):
                            prewarm_voice = (
                                msg[1].get("voice")
                                if "voice" in msg[1]
                                else msg[1].get("ref_file")
                            )
                            self.prewarm(
                                variant=msg[1].get("variant"),
                                locale=msg[1].get("locale"),
                                voice=prewarm_voice,
                            )
                            continue
                        self.state = State.RUNNING
                        self._synthesis_active.set()
                        current = self._launch_stream(msg, gated=False)
                        self._current_job = current

                if self.state == State.RUNNING and current["sink"].first_pcm.is_set():
                    self._launch_queued_prefetches()

                if self.state != State.RUNNING:
                    self._cancel_job(current)
                    self._cancel_prefetch_jobs()
                    current = None
                    self._current_job = None
                    self._synthesis_active.clear()
                    continue

                if not self._finish_job(current):
                    continue
                self._launch_queued_prefetches()
                if not self._prefetch_jobs and not self._playback_ended(current):
                    time.sleep(0.01)
                    continue
                current = None
                self._current_job = None
                if not self._prefetch_jobs and self.msgqueue.empty():
                    self._synthesis_active.clear()
        finally:
            self._cancel_job(current)
            self._current_job = None
            self._cancel_prefetch_jobs()
            self._close_synth_executor()
            self._synthesis_active.clear()
            logger.info("ttsreal thread stop")

    def txt_to_audio(self, msg: tuple[str, dict]) -> None:
        self._synthesize_to_sink(msg, DirectFrameSink(self.parent), threading.Event())
