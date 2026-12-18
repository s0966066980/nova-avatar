# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Local BlueMagpie-TTS (zh-TW) engine running in an isolated worker environment."""
from __future__ import annotations

import atexit
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import inspect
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
    DEFAULT_LOCALE,
    EDGE_TTS_VOICE_IDS,
    MELOTTS_VOICE_IDS,
    normalize_locale,
)
from src.tts.base import BaseTTS, State
from src.tts.engines._neural_common import WorkerAppError, resample_pcm
from src.tts.pcm_emitter import DirectFrameSink, TurnPCMEmitter
from src.tts.voice_store import (
    RESERVED_VOICE_IDS,
    resolve_centroid_path,
    resolve_reference_wav,
)
from src.utils.logging import logger
from src.utils.paths import get_cache_dir, get_models_dir, get_project_root

SUPPORTED_BLUEMAGPIE_VARIANTS = frozenset({"v1", "v2"})
DEFAULT_BLUEMAGPIE_VARIANT = "v1"
TARGET_SAMPLE_RATE = 16000
DEFAULT_WORKER_SAMPLE_RATE = 48000
BLUEMAGPIE_MAX_PREFETCH_JOBS = 1
WARMUP_TEXT = "語音連線準備完成。"


def resolve_bluemagpie_python() -> Optional[Path]:
    """Resolve the Python interpreter for BlueMagpie-TTS in priority order."""
    env_bin = os.environ.get("NOVA_BLUEMAGPIE_PYTHON", "").strip()
    if env_bin:
        candidate = Path(env_bin).expanduser()
        return candidate if candidate.is_file() else None
    root = get_project_root()
    for rel in (
        Path(".venv-bluemagpie") / "bin" / "python",
        Path(".venv-neural-tts") / "bin" / "python",
    ):
        candidate = root / rel
        if candidate.is_file():
            return candidate
    return None


def resolve_bluemagpie_variant(raw_variant: object = None, config=None) -> str:
    """Normalize and validate BlueMagpie variant ('v1' or 'v2')."""
    candidate = raw_variant
    if (candidate is None or str(candidate).strip() == "") and config is not None:
        candidate = getattr(getattr(config, "tts", None), "variant", "")
    cleaned = str(candidate or "").strip().lower()
    if not cleaned:
        return DEFAULT_BLUEMAGPIE_VARIANT
    if cleaned not in SUPPORTED_BLUEMAGPIE_VARIANTS:
        raise ValueError(f"不支援的 BlueMagpie-TTS 變體: {candidate!r}（僅支援 v1 / v2）")
    return cleaned


def validate_bluemagpie_locale(locale: object = None, config=None) -> str:
    """Strictly enforce zh-TW locale for BlueMagpie-TTS without silent fallback."""
    raw = locale
    if (raw is None or not str(raw).strip()) and config is not None:
        raw = getattr(getattr(config, "conversation", None), "locale", None)
    if raw is None or not str(raw).strip():
        return DEFAULT_LOCALE
    normalized = normalize_locale(raw, default="")
    if normalized != "zh-TW":
        raise ValueError(f"BlueMagpie-TTS 僅支援 zh-TW 語系，不支援 {raw!r}")
    return "zh-TW"


def _reject_reserved_voice(raw_voice: object) -> None:
    cleaned = str(raw_voice or "").strip()
    if cleaned.lower() in RESERVED_VOICE_IDS:
        raise ValueError(f"BlueMagpie-TTS 不得使用保留聲線 {cleaned!r}（嚴禁預設 hung_yi_lee）")


def _is_non_custom_builtin_voice(voice_id: str) -> bool:
    if voice_id in EDGE_TTS_VOICE_IDS or voice_id in MELOTTS_VOICE_IDS:
        return True
    if voice_id.startswith(("cmn-", "en-", "ja-", "ko-", "zh-")):
        return True
    return False


_WorkerAppError = WorkerAppError


def _read_exact(stream, expected_bytes: int) -> bytes:
    """Read an exact byte count from a subprocess stdout stream."""
    if expected_bytes <= 0:
        return b""
    buf = bytearray()
    while len(buf) < expected_bytes:
        chunk = stream.read(expected_bytes - len(buf))
        if not chunk:
            raise RuntimeError("BlueMagpie-TTS worker closed pipe mid-frame")
        buf.extend(chunk)
    return bytes(buf)


class _BlueMagpieWorkerClient:
    """Thread-safe persistent subprocess client for scripts/workers/bluemagpie_worker.py."""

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
        python_bin = resolve_bluemagpie_python()
        if python_bin is None:
            raise RuntimeError(
                "BlueMagpie-TTS 環境尚未安裝（請設定 NOVA_BLUEMAGPIE_PYTHON 或執行 scripts/ops/setup-neural-tts.sh）"
            )
        worker_script = get_project_root() / "scripts" / "workers" / "bluemagpie_worker.py"
        if not worker_script.is_file():
            raise RuntimeError(f"找不到 BlueMagpie-TTS worker: {worker_script}")
        env = os.environ.copy()
        hf_cache = get_models_dir() / "bluemagpie"
        if hf_cache.is_dir():
            env.setdefault("HF_HOME", str(hf_cache))
        else:
            env.setdefault("HF_HOME", str(get_cache_dir() / "bluemagpie"))
        env.setdefault("TOKENIZERS_PARALLELISM", "false")
        threads = os.environ.get("NOVA_BLUEMAGPIE_THREADS", "4").strip() or "4"
        env["OMP_NUM_THREADS"] = threads
        env["OPENBLAS_NUM_THREADS"] = threads
        env["MKL_NUM_THREADS"] = threads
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
                raise RuntimeError("BlueMagpie-TTS worker stdin is closed")
            proc.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            proc.stdin.flush()

    def cancel(self, req_id: str) -> None:
        """Send an asynchronous cancel signal without interrupting the worker process."""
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
                    raise RuntimeError("BlueMagpie-TTS worker exited unexpectedly")
                header = json.loads(header_raw.decode("utf-8"))
                num_samples = int(header.get("num_samples") or 0)
                data = _read_exact(proc.stdout, num_samples * 4) if num_samples > 0 else b""
            except Exception:
                self.close_unlocked()
                raise
            if not header.get("ok"):
                raise RuntimeError(header.get("error") or "BlueMagpie-TTS request failed")
            return header, data

    def stream_synthesize(
        self,
        text: str,
        *,
        variant: str = DEFAULT_BLUEMAGPIE_VARIANT,
        locale: str = DEFAULT_LOCALE,
        voice: str = "",
        ref_wav: str | None = None,
        centroid_path: str | None = None,
        speed: float = 1.0,
        cancel_event: threading.Event | None = None,
        on_req_id=None,
    ) -> Iterator[np.ndarray]:
        """Yield incremental 16 kHz float32 chunks resampled immediately from worker 48 kHz chunks."""
        with self._lock:
            proc = self._ensure_started()
            assert proc.stdin is not None and proc.stdout is not None
            req_id = f"bluemagpie-{next(self._req_counter)}"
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
                self._write_json(
                    proc,
                    {
                        "cmd": "synthesize_stream",
                        "req_id": req_id,
                        "text": str(text or ""),
                        "variant": variant,
                        "locale": locale,
                        "voice": voice,
                        "ref_wav": ref_wav,
                        "centroid_path": centroid_path,
                        "speed": speed,
                    },
                )
                _maybe_cancel()
                while True:
                    _maybe_cancel()
                    header_raw = proc.stdout.readline()
                    if not header_raw:
                        pipe_failed = True
                        raise RuntimeError("BlueMagpie-TTS worker exited unexpectedly")
                    header = json.loads(header_raw.decode("utf-8"))
                    if not header.get("ok"):
                        done_seen = True
                        raise _WorkerAppError(header.get("error") or "BlueMagpie-TTS synthesis failed")
                    if header.get("type") == "done":
                        done_seen = True
                        return
                    num_samples = int(header.get("num_samples") or 0)
                    src_sr = int(header.get("sample_rate") or DEFAULT_WORKER_SAMPLE_RATE)
                    raw_pcm = _read_exact(proc.stdout, num_samples * 4) if num_samples > 0 else b""
                    if cancel_event is not None and cancel_event.is_set():
                        _maybe_cancel()
                        continue
                    if raw_pcm:
                        arr = np.frombuffer(raw_pcm, dtype="<f4").copy()
                        resampled = resample_pcm(arr, src_sr, TARGET_SAMPLE_RATE)
                        if resampled.size > 0:
                            yield resampled
            except _WorkerAppError as exc:
                raise RuntimeError(str(exc)) from None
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


_SHARED_WORKER = _BlueMagpieWorkerClient()


def shutdown_bluemagpie_tts() -> None:
    """Terminate the shared BlueMagpie-TTS worker subprocess on shutdown."""
    _SHARED_WORKER.close()


def unload_bluemagpie_tts(*, worker: _BlueMagpieWorkerClient | None = None) -> bool:
    """Unload any resident BlueMagpie model from CUDA memory without tearing down the host."""
    target = worker or _SHARED_WORKER
    if worker is None and not target.is_running():
        return False
    try:
        header, _ = target.request({"cmd": "unload"})
        return bool(header.get("unloaded", True))
    except Exception as exc:
        logger.warning(f"[BlueMagpie] unload failed, closing worker: {exc}")
        if hasattr(target, "close"):
            target.close()
        return False


atexit.register(shutdown_bluemagpie_tts)


def resolve_bluemagpie_voice(
    config=None,
    datainfo: dict | None = None,
    *,
    voice: object = None,
) -> str:
    """Resolve optional BlueMagpie custom voice ID, treating explicit ``''`` as default voice."""
    if voice is not None:
        cleaned = str(voice).strip()
        _reject_reserved_voice(cleaned)
        return cleaned
    if isinstance(datainfo, dict):
        for key in ("voice", "ref_file"):
            if key in datainfo and datainfo[key] is not None:
                cleaned = str(datainfo[key]).strip()
                _reject_reserved_voice(cleaned)
                return cleaned
    if config is not None:
        ref_file = str(getattr(getattr(config, "tts", None), "ref_file", "") or "").strip()
        if ref_file:
            _reject_reserved_voice(ref_file)
            return ref_file
        conv_voice = str(
            getattr(getattr(config, "conversation", None), "voice_zh_tw", "") or ""
        ).strip()
        if conv_voice:
            _reject_reserved_voice(conv_voice)
            return conv_voice
    return ""


def _resolve_custom_voice_assets(
    voice_id: str,
    *,
    root: Path | None = None,
) -> tuple[str, str | None, str | None]:
    """Resolve optional custom voice WAV and centroid cache path from voice_store."""
    cleaned = str(voice_id or "").strip()
    if not cleaned:
        return "", None, None
    _reject_reserved_voice(cleaned)
    if _is_non_custom_builtin_voice(cleaned):
        return "", None, None
    ref_wav = resolve_reference_wav(cleaned, root=root)
    centroid_path = resolve_centroid_path(cleaned, must_exist=False, root=root)
    return cleaned, str(ref_wav), str(centroid_path) if centroid_path is not None else None


def extract_custom_voice_centroid(
    voice_id: str,
    *,
    root: Path | None = None,
    force: bool = False,
    worker: _BlueMagpieWorkerClient | None = None,
) -> Path:
    """Extract and cache the 192-dim speaker centroid.pt for a stored custom voice."""
    _reject_reserved_voice(voice_id)
    ref_wav = resolve_reference_wav(voice_id, root=root)
    centroid_path = resolve_centroid_path(voice_id, must_exist=False, root=root)
    if centroid_path is None:
        raise RuntimeError(f"無法解析聲線 {voice_id!r} 的 centroid 快取路徑")
    if centroid_path.is_file() and not force:
        return centroid_path
    target = worker or _SHARED_WORKER
    target.request(
        {
            "cmd": "extract_centroid",
            "wav_path": str(ref_wav),
            "centroid_path": str(centroid_path),
        }
    )
    return centroid_path


class _BlueMagpieGatedFrameSink:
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


class BlueMagpieTTS(BaseTTS):
    """Local BlueMagpie-TTS engine supporting zh-TW with v1/v2 variants."""

    def __init__(self, opt, parent, *, worker=None):
        super().__init__(opt, parent)
        self._worker = worker or _SHARED_WORKER
        self._owns_worker = worker is not None
        self._variant = resolve_bluemagpie_variant(config=self.config)
        self._speaking_rate = self._resolve_speaking_rate()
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

    def _resolve_speaking_rate(self) -> float:
        tts_cfg = getattr(self.config, "tts", None)
        try:
            rate = float(getattr(tts_cfg, "speaking_rate", 1.0) or 1.0)
        except (TypeError, ValueError):
            rate = 1.0
        return max(0.5, min(2.0, rate))

    def _resolve_locale(self, datainfo: dict | None = None, explicit_locale: object = None) -> str:
        candidate = explicit_locale
        if (candidate is None or not str(candidate).strip()) and isinstance(datainfo, dict):
            candidate = datainfo.get("locale")
        return validate_bluemagpie_locale(candidate, config=self.config)

    def _resolve_voice_id(self, datainfo: dict | None = None, explicit_voice: object = None) -> str:
        return resolve_bluemagpie_voice(self.config, datainfo, voice=explicit_voice)

    def _ensure_synth_executor(self) -> ThreadPoolExecutor:
        with self._executor_lock:
            if self._synth_executor is None:
                self._synth_executor = ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix="bluemagpie-synth",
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
        voice_id: str,
        ref_wav: str | None,
        centroid_path: str | None,
        speaking_rate: float,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[np.ndarray]:
        if hasattr(self._worker, "stream_synthesize"):
            def _capture_req_id(req_id: str) -> None:
                with self._active_lock:
                    self._active_req_id = req_id

            stream_kwargs: dict[str, object] = {
                "variant": variant,
                "locale": locale,
                "voice": voice_id,
                "ref_wav": ref_wav,
                "centroid_path": centroid_path,
                "speed": speaking_rate,
                "cancel_event": cancel_event,
            }
            try:
                sig = inspect.signature(self._worker.stream_synthesize)
                if any(
                    p.kind is inspect.Parameter.VAR_KEYWORD or p.name == "on_req_id"
                    for p in sig.parameters.values()
                ):
                    stream_kwargs["on_req_id"] = _capture_req_id
            except (TypeError, ValueError):
                pass

            yield from self._worker.stream_synthesize(text, **stream_kwargs)
            return
        header, raw_pcm = self._worker.request(
            {
                "cmd": "synthesize",
                "text": str(text or ""),
                "variant": variant,
                "locale": locale,
                "voice": voice_id,
                "ref_wav": ref_wav,
                "centroid_path": centroid_path,
                "speed": speaking_rate,
            }
        )
        if raw_pcm:
            src_sr = int(header.get("sample_rate") or DEFAULT_WORKER_SAMPLE_RATE)
            arr = np.frombuffer(raw_pcm, dtype="<f4").copy()
            resampled = resample_pcm(arr, src_sr, TARGET_SAMPLE_RATE)
            if resampled.size > 0:
                yield resampled

    def synthesize_pcm(
        self,
        text: str,
        *,
        voice: str | None = None,
        speaking_rate: float | None = None,
        locale: str | None = None,
        variant: str | None = None,
    ) -> np.ndarray:
        """Synthesize 16 kHz mono float32 PCM synchronously."""
        resolved_locale = self._resolve_locale(explicit_locale=locale)
        resolved_variant = resolve_bluemagpie_variant(variant, config=self.config)
        raw_voice = self._resolve_voice_id(explicit_voice=voice)
        voice_id, ref_wav, centroid_path = _resolve_custom_voice_assets(raw_voice)
        if not str(text or "").strip():
            return np.zeros(0, dtype=np.float32)
        speed = (
            self._speaking_rate
            if speaking_rate is None
            else max(0.5, min(2.0, float(speaking_rate)))
        )
        chunks = [
            chunk
            for chunk in self._iter_pcm_chunks(
                text,
                variant=resolved_variant,
                locale=resolved_locale,
                voice_id=voice_id,
                ref_wav=ref_wav,
                centroid_path=centroid_path,
                speaking_rate=speed,
            )
            if chunk.size > 0
        ]
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        if len(chunks) == 1:
            return chunks[0]
        return np.concatenate(chunks)

    def prewarm(
        self,
        voice: str | None = None,
        *,
        variant: str | None = None,
        locale: str | None = None,
    ) -> bool:
        """Lazy-load the active variant and run a short warmup pass."""
        resolved_locale = self._resolve_locale(explicit_locale=locale)
        resolved_variant = resolve_bluemagpie_variant(variant, config=self.config)
        raw_voice = self._resolve_voice_id(explicit_voice=voice)
        voice_id, ref_wav, centroid_path = _resolve_custom_voice_assets(raw_voice)
        header, _ = self._worker.request(
            {
                "cmd": "prewarm",
                "variant": resolved_variant,
                "locale": resolved_locale,
                "voice": voice_id,
                "ref_wav": ref_wav,
                "centroid_path": centroid_path,
                "text": WARMUP_TEXT,
            }
        )
        return bool(header.get("ok", True))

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
        text, raw_event = msg
        event_dict = dict(raw_event or {}) if isinstance(raw_event, dict) else {}
        is_preview = bool(event_dict.get("preview"))
        if event_dict.get("prewarm"):
            prewarm_voice = (
                event_dict.get("voice")
                if "voice" in event_dict
                else event_dict.get("ref_file")
            )
            self.prewarm(
                prewarm_voice,
                variant=event_dict.get("variant"),
                locale=event_dict.get("locale"),
            )
            return

        turn_id = event_dict.get("turn_id")
        with self._active_lock:
            self._pending_jobs += 1
            self._active_cancel_events.add(cancel_event)
            if turn_id is not None:
                self._playback_complete_event.clear()

        start_time = time.time()
        emitter = TurnPCMEmitter(self, str(text or ""), event_dict, frame_sink=sink)
        slice_size = max(self.chunk * 4, 1280)
        notified = False
        try:
            resolved_locale = self._resolve_locale(event_dict)
            resolved_variant = resolve_bluemagpie_variant(event_dict.get("variant"), config=self.config)
            raw_voice = self._resolve_voice_id(event_dict)
            voice_id, ref_wav, centroid_path = _resolve_custom_voice_assets(raw_voice)

            for pcm_chunk in self._iter_pcm_chunks(
                str(text or ""),
                variant=resolved_variant,
                locale=resolved_locale,
                voice_id=voice_id,
                ref_wav=ref_wav,
                centroid_path=centroid_path,
                speaking_rate=self._speaking_rate,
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
                    self.notify_fragment_synthesis_failed(event_dict, "BlueMagpie-TTS 未產生音訊")
                    notified = True
                    raise RuntimeError("BlueMagpie-TTS 未產生音訊")
                logger.info(
                    f"[BlueMagpie:{resolved_variant}] synthesized in {time.time() - start_time:.3f}s"
                )
        except Exception as exc:
            logger.error(f"[BlueMagpie] synthesis failed: {exc}")
            if is_preview:
                raise
            if not notified and not emitter.emitted and event_dict:
                self.notify_fragment_synthesis_failed(event_dict, "tts_synthesis_failed")
        finally:
            with self._active_lock:
                self._active_cancel_events.discard(cancel_event)
                self._pending_jobs = max(0, self._pending_jobs - 1)
                if self._pending_jobs == 0:
                    self._active_req_id = None
                    self._playback_complete_event.set()

    def _launch_stream(self, msg: tuple[str, dict], *, gated: bool) -> dict:
        sink = _BlueMagpieGatedFrameSink(self.parent) if gated else DirectFrameSink(self.parent)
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
            logger.exception("[BlueMagpie] prefetch job failed")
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
            and len(self._prefetch_jobs) < BLUEMAGPIE_MAX_PREFETCH_JOBS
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
                                prewarm_voice,
                                variant=msg[1].get("variant"),
                                locale=msg[1].get("locale"),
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


def synthesize_wav_bytes(
    text: str,
    *,
    variant: str | None = None,
    voice: str | None = None,
    locale: str = DEFAULT_LOCALE,
    speaking_rate: float = 1.0,
    config=None,
    worker: _BlueMagpieWorkerClient | None = None,
) -> bytes:
    """Synthesize a short text phrase into 16 kHz mono 16-bit PCM WAV bytes."""
    validate_bluemagpie_locale(locale, config=config)
    resolved_variant = resolve_bluemagpie_variant(variant, config=config)
    raw_voice = resolve_bluemagpie_voice(config, voice=voice)
    voice_id, ref_wav, centroid_path = _resolve_custom_voice_assets(raw_voice)

    target = worker or _SHARED_WORKER
    if hasattr(target, "stream_synthesize"):
        chunks = [
            chunk
            for chunk in target.stream_synthesize(
                text,
                variant=resolved_variant,
                locale="zh-TW",
                voice=voice_id,
                ref_wav=ref_wav,
                centroid_path=centroid_path,
                speed=max(0.5, min(2.0, float(speaking_rate))),
            )
            if chunk.size > 0
        ]
        pcm = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    else:
        header, raw_pcm = target.request(
            {
                "cmd": "synthesize",
                "text": str(text or ""),
                "variant": resolved_variant,
                "locale": "zh-TW",
                "voice": voice_id,
                "ref_wav": ref_wav,
                "centroid_path": centroid_path,
                "speed": max(0.5, min(2.0, float(speaking_rate))),
            }
        )
        src_sr = int(header.get("sample_rate") or DEFAULT_WORKER_SAMPLE_RATE)
        pcm = (
            resample_pcm(np.frombuffer(raw_pcm, dtype="<f4").copy(), src_sr, TARGET_SAMPLE_RATE)
            if raw_pcm
            else np.zeros(0, dtype=np.float32)
        )

    pcm_i16 = np.clip(np.round(pcm * 32767.0), -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TARGET_SAMPLE_RATE)
        wf.writeframes(pcm_i16.tobytes())
    return buf.getvalue()
