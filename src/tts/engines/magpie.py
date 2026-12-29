# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Local NVIDIA MagpieTTS Multilingual 357M engine via persistent C ABI worker."""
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
import sys
import threading
import time
from typing import Iterator, Optional
import wave

import numpy as np

from src.config.locale import (
    DEFAULT_MAGPIETTS_VOICE,
    canonical_magpietts_voice,
    normalize_locale,
    prewarm_text_for_voice,
    validate_locale,
    voice_field_for_locale,
)
from src.tts.base import BaseTTS, State, sanitize_speech_text
from src.tts.engines._neural_common import WorkerAppError, resample_pcm
from src.tts.pcm_emitter import DirectFrameSink, TurnPCMEmitter
from src.utils.logging import logger
from src.utils.paths import get_project_root

TARGET_SAMPLE_RATE = 16000
MAGPIETTS_MAX_PREFETCH_JOBS = 2
MAGPIETTS_ACTIVITY_THRESHOLD = 0.004
MAGPIETTS_ONSET_THRESHOLD = 0.001
MAGPIETTS_TRAILING_PAUSE_SECONDS = 0.04
MAGPIETTS_TRAILING_FADE_SECONDS = 0.02

_BUILTIN_SPEAKER_SENTINELS = frozenset({"", "default", "magpie", "magpietts"})


def resolve_magpietts_runtime(root: Path | None = None) -> dict[str, Path] | None:
    """Return resolved MagpieTTS native library, model, codec, and tokenizer paths, or None."""
    project_root = Path(root) if root is not None else get_project_root()
    search_roots = (
        project_root / "models" / "tts" / "magpie",
        project_root / ".local" / "jetson" / "magpie-tts",
    )

    lib_env = os.environ.get("NOVA_MAGPIETTS_LIB", "").strip()
    lib_candidates = (
        (Path(lib_env).expanduser(),)
        if lib_env
        else (
            project_root / ".local" / "jetson" / "nemo-speech-src" / "build" / "cuda-tts" / "bin" / "libnemo_speech_tts.so",
            project_root / ".local" / "jetson" / "nemo-speech" / "lib" / "libnemo_speech_tts.so",
            project_root / "models" / "tts" / "magpie" / "libnemo_speech_tts.so",
        )
    )
    lib_path = next((cand for cand in lib_candidates if cand.is_file()), None)
    if lib_path is None:
        return None

    def _find(env_name: str, pattern: str, *, is_dir: bool = False) -> Path | None:
        env_val = os.environ.get(env_name, "").strip()
        if env_val:
            cand = Path(env_val).expanduser()
            return cand if (cand.is_dir() if is_dir else cand.is_file()) else None
        for base in search_roots:
            if not base.is_dir():
                continue
            for cand in sorted(base.rglob(pattern)):
                if is_dir:
                    if cand.is_dir() and any(cand.iterdir()):
                        return cand
                elif cand.is_file():
                    return cand
        return None

    model_path = _find("NOVA_MAGPIETTS_MODEL", "magpie_tts_multilingual_357m*.gguf")
    codec_path = _find("NOVA_MAGPIETTS_CODEC", "nemo_nano_codec*.gguf")
    tokenizer_dir = _find("NOVA_MAGPIETTS_TOKENIZER", "tokenizer", is_dir=True)
    if model_path is None or codec_path is None or tokenizer_dir is None:
        return None

    return {
        "lib": lib_path,
        "model": model_path,
        "codec": codec_path,
        "tokenizer": tokenizer_dir,
    }


def resolve_magpietts_locale(
    config=None,
    datainfo: dict | None = None,
    *,
    locale: str | None = None,
) -> str:
    """Resolve and validate one of the four supported stage locales for MagpieTTS."""
    explicit = locale if isinstance(locale, str) and locale.strip() else None
    if explicit is None and isinstance(datainfo, dict):
        raw_ev_locale = datainfo.get("locale")
        if isinstance(raw_ev_locale, str) and raw_ev_locale.strip():
            explicit = raw_ev_locale
    if explicit is not None:
        return validate_locale(explicit)
    conv_cfg = getattr(config, "conversation", None)
    return normalize_locale(getattr(conv_cfg, "locale", None))


def resolve_magpietts_voice(
    config=None,
    datainfo: dict | None = None,
    *,
    locale: str = "zh-TW",
    voice: str | None = None,
) -> str:
    """Resolve one of the 5 built-in MagpieTTS cross-locale speakers."""
    candidates: list[object] = []
    if voice is not None:
        candidates.append(voice)
    if isinstance(datainfo, dict):
        for key in ("voice", "speaker", "ref_file", "voice_id"):
            if key in datainfo and datainfo[key] is not None:
                candidates.append(datainfo[key])
    if config is not None:
        conv_cfg = getattr(config, "conversation", None)
        if conv_cfg is not None:
            candidates.append(getattr(conv_cfg, voice_field_for_locale(locale), ""))
        tts_cfg = getattr(config, "tts", None)
        if tts_cfg is not None:
            candidates.append(getattr(tts_cfg, "ref_file", ""))

    for raw in candidates:
        cleaned = str(raw or "").strip()
        if not cleaned or cleaned.lower() in _BUILTIN_SPEAKER_SENTINELS:
            continue
        canonical = canonical_magpietts_voice(cleaned)
        if canonical is not None:
            return canonical
    return DEFAULT_MAGPIETTS_VOICE


def _read_exact(stream, expected_bytes: int) -> bytes:
    if expected_bytes <= 0:
        return b""
    buf = bytearray()
    while len(buf) < expected_bytes:
        chunk = stream.read(expected_bytes - len(buf))
        if not chunk:
            raise RuntimeError("MagpieTTS worker closed pipe mid-frame")
        buf.extend(chunk)
    return bytes(buf)


class _MagpieWorkerClient:
    """Thread-safe persistent subprocess client for scripts/workers/magpietts_worker.py."""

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
        assets = resolve_magpietts_runtime()
        if assets is None:
            raise RuntimeError(
                "MagpieTTS 執行檔或權重尚未就緒，請先執行 bash scripts/ops/setup-magpie-tts.sh"
            )
        worker_script = get_project_root() / "scripts" / "workers" / "magpietts_worker.py"
        if not worker_script.is_file():
            raise RuntimeError(f"找不到 MagpieTTS worker: {worker_script}")
        env = os.environ.copy()
        env.setdefault("NOVA_MAGPIETTS_LIB", str(assets["lib"]))
        env.setdefault("NOVA_MAGPIETTS_MODEL", str(assets["model"]))
        env.setdefault("NOVA_MAGPIETTS_CODEC", str(assets["codec"]))
        env.setdefault("NOVA_MAGPIETTS_TOKENIZER", str(assets["tokenizer"]))
        self._proc = subprocess.Popen(
            [sys.executable, str(worker_script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
            env=env,
        )
        return self._proc

    def _write_json(self, proc: subprocess.Popen[bytes], payload: dict) -> None:
        with self._write_lock:
            if proc.poll() is not None or proc.stdin is None:
                raise RuntimeError("MagpieTTS worker stdin is closed")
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
                    raise RuntimeError("MagpieTTS worker exited unexpectedly")
                header = json.loads(header_raw.decode("utf-8"))
                if not header.get("ok"):
                    raise WorkerAppError(header.get("error") or "MagpieTTS worker request failed")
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
        locale: str,
        voice: str,
        cancel_event: threading.Event | None = None,
        on_req_id=None,
    ) -> Iterator[tuple[np.ndarray, int]]:
        """Yield ``(pcm_float32, sample_rate)`` chunks incrementally from the C ABI worker."""
        with self._lock:
            proc = self._ensure_started()
            assert proc.stdin is not None and proc.stdout is not None
            req_id = f"mg-{next(self._req_counter)}"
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
                    "locale": locale,
                    "voice": voice,
                }
                self._write_json(proc, payload)
                _maybe_cancel()
                while True:
                    _maybe_cancel()
                    header_raw = proc.stdout.readline()
                    if not header_raw:
                        pipe_failed = True
                        raise RuntimeError("MagpieTTS worker exited unexpectedly")
                    header = json.loads(header_raw.decode("utf-8"))
                    if not header.get("ok"):
                        done_seen = True
                        raise WorkerAppError(header.get("error") or "MagpieTTS synthesis failed")
                    if header.get("type") == "done":
                        done_seen = True
                        return
                    src_sr = int(header.get("sample_rate") or TARGET_SAMPLE_RATE)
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
                proc.wait(timeout=2)
            except Exception:
                pass
        finally:
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass

    def close(self) -> None:
        with self._lock:
            self.close_unlocked()


_SHARED_WORKER = _MagpieWorkerClient()


def unload_magpietts(worker: _MagpieWorkerClient | None = None) -> bool:
    """Unload the resident MagpieTTS C++ handle without killing the worker."""
    target = worker or _SHARED_WORKER
    is_running = getattr(target, "is_running", None)
    if callable(is_running) and not is_running():
        return False
    header, _ = target.request({"cmd": "unload"})
    return bool(header.get("unloaded", True))


def prewarm_magpietts(
    config=None,
    *,
    locale: str | None = None,
    voice: str | None = None,
    worker: _MagpieWorkerClient | None = None,
) -> bool:
    """Start the persistent MagpieTTS worker and warm up CUDA graphs for the active locale."""
    if worker is None and resolve_magpietts_runtime() is None:
        return False
    resolved_locale = resolve_magpietts_locale(config, locale=locale)
    resolved_voice = resolve_magpietts_voice(config, locale=resolved_locale, voice=voice)
    payload = {
        "cmd": "prewarm",
        "locale": resolved_locale,
        "voice": resolved_voice,
        "text": prewarm_text_for_voice(resolved_voice),
    }
    target = worker or _SHARED_WORKER
    started = time.perf_counter()
    try:
        header, _ = target.request(payload)
        ok = bool(header.get("ok", False))
        if ok:
            logger.info(
                "[MagpieTTS] prewarm ready (locale=%s voice=%s cached=%s) in %.2fs",
                resolved_locale,
                resolved_voice,
                bool(header.get("cached", False)),
                time.perf_counter() - started,
            )
        return ok
    except Exception as exc:
        logger.warning("[MagpieTTS] prewarm failed (%s): %s", resolved_locale, exc)
        return False


def shutdown_magpietts() -> None:
    """Terminate the shared MagpieTTS worker process."""
    _SHARED_WORKER.close()


atexit.register(shutdown_magpietts)


def synthesize_wav_bytes(
    text: str,
    *,
    config=None,
    locale: str | None = None,
    voice: str | None = None,
    sample_rate: int = TARGET_SAMPLE_RATE,
    worker: _MagpieWorkerClient | None = None,
) -> bytes:
    """Synthesize speech via MagpieTTS and encode as mono 16-bit PCM WAV bytes."""
    resolved_locale = resolve_magpietts_locale(config, locale=locale)
    resolved_voice = resolve_magpietts_voice(config, locale=resolved_locale, voice=voice)
    target_worker = worker or _SHARED_WORKER
    header, raw_pcm = target_worker.request(
        {
            "cmd": "synthesize",
            "text": str(text or ""),
            "locale": resolved_locale,
            "voice": resolved_voice,
        }
    )
    src_sr = int(header.get("sample_rate") or TARGET_SAMPLE_RATE)
    samples = np.frombuffer(raw_pcm, dtype="<f4").copy() if raw_pcm else np.zeros(0, dtype=np.float32)
    resampled = resample_pcm(samples, src_sr, target_sr=int(sample_rate))
    pcm16 = np.round(np.clip(resampled, -1.0, 1.0) * 32767.0).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


class _MagpieGatedFrameSink:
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


class MagpieTTS(BaseTTS):
    """Local NVIDIA MagpieTTS 357M streaming engine (4 locales, 5 built-in speakers)."""

    def __init__(self, opt, parent, *, worker: _MagpieWorkerClient | None = None):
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
                    thread_name_prefix="magpietts-synth",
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
        locale: str,
        voice: str,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[np.ndarray]:
        if hasattr(self._worker, "stream_synthesize"):
            def _capture_req_id(req_id: str) -> None:
                with self._active_lock:
                    self._active_req_id = req_id

            for chunk, src_sr in self._worker.stream_synthesize(
                text,
                locale=locale,
                voice=voice,
                cancel_event=cancel_event,
                on_req_id=_capture_req_id,
            ):
                resampled = resample_pcm(chunk, src_sr, target_sr=self.sample_rate)
                if resampled.size > 0:
                    yield resampled
            return

        header, raw_pcm = self._worker.request(
            {
                "cmd": "synthesize",
                "text": str(text or ""),
                "locale": locale,
                "voice": voice,
            }
        )
        if raw_pcm:
            src_sr = int(header.get("sample_rate") or TARGET_SAMPLE_RATE)
            arr = np.frombuffer(raw_pcm, dtype="<f4").copy()
            resampled = resample_pcm(arr, src_sr, target_sr=self.sample_rate)
            if resampled.size > 0:
                yield resampled

    def prewarm(
        self,
        *,
        locale: str | None = None,
        voice: str | None = None,
    ) -> bool:
        """Warm up the persistent MagpieTTS C++ synthesizer."""
        resolved_locale = resolve_magpietts_locale(self.config, locale=locale)
        resolved_voice = resolve_magpietts_voice(self.config, locale=resolved_locale, voice=voice)
        try:
            header, _ = self._worker.request(
                {
                    "cmd": "prewarm",
                    "locale": resolved_locale,
                    "voice": resolved_voice,
                    "text": prewarm_text_for_voice(resolved_voice),
                }
            )
            return bool(header.get("ok", False))
        except Exception as exc:
            logger.warning("[MagpieTTS] prewarm failed (%s): %s", resolved_locale, exc)
            return False

    def synthesize_pcm(
        self,
        text: str,
        *,
        locale: str | None = None,
        voice: str | None = None,
    ) -> np.ndarray:
        """Synchronously synthesize 16 kHz mono float32 PCM."""
        resolved_locale = resolve_magpietts_locale(self.config, locale=locale)
        resolved_voice = resolve_magpietts_voice(self.config, locale=resolved_locale, voice=voice)
        chunks = [
            chunk
            for chunk in self._iter_pcm_chunks(
                text,
                locale=resolved_locale,
                voice=resolved_voice,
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
            self.prewarm(
                locale=event_dict.get("locale"),
                voice=event_dict.get("voice") or event_dict.get("ref_file"),
            )
            return

        if self.state != State.RUNNING:
            return

        speech_text = sanitize_speech_text(text)
        if not speech_text:
            if is_preview:
                raise RuntimeError("MagpieTTS preview text is empty")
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
            activity_threshold=MAGPIETTS_ACTIVITY_THRESHOLD,
            onset_threshold=MAGPIETTS_ONSET_THRESHOLD,
            trailing_pause_seconds=MAGPIETTS_TRAILING_PAUSE_SECONDS,
            trailing_fade_seconds=MAGPIETTS_TRAILING_FADE_SECONDS,
        )
        slice_size = max(self.chunk * 4, 1280)
        try:
            locale = resolve_magpietts_locale(self.config, event_dict)
            voice = resolve_magpietts_voice(self.config, event_dict, locale=locale)

            for pcm_chunk in self._iter_pcm_chunks(
                speech_text,
                locale=locale,
                voice=voice,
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
                        raise RuntimeError("MagpieTTS returned empty audio")
                    self.notify_fragment_synthesis_failed(event_dict, "tts_empty_audio")
                else:
                    logger.info(
                        "[MagpieTTS] locale=%s voice=%s synthesized in %.3fs",
                        locale,
                        voice,
                        time.perf_counter() - start_time,
                    )
        except Exception as exc:
            logger.error("[MagpieTTS] synthesis failed: %s", exc)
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
        sink = _MagpieGatedFrameSink(self.parent) if gated else DirectFrameSink(self.parent)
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
            logger.exception("[MagpieTTS] prefetch job failed")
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
            and len(self._prefetch_jobs) < MAGPIETTS_MAX_PREFETCH_JOBS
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
                            self.prewarm(
                                locale=msg[1].get("locale"),
                                voice=msg[1].get("voice") or msg[1].get("ref_file"),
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
