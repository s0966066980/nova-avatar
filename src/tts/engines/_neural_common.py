# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Shared PCM resampling, worker client, and prefetch loop helpers for TTS engines."""
from __future__ import annotations

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import itertools
import json
import math
from queue import Empty
import subprocess
import threading
import time
from typing import Iterator, Optional

import numpy as np
from scipy.signal import resample_poly

from src.tts.base import State
from src.tts.pcm_emitter import DirectFrameSink, GatedFrameSink
from src.utils.logging import logger

DEFAULT_TARGET_SAMPLE_RATE = 16000


class WorkerAppError(RuntimeError):
    """Application-level error returned by a healthy worker subprocess."""


def resample_pcm(
    samples: np.ndarray,
    src_sr: int,
    target_sr: int = DEFAULT_TARGET_SAMPLE_RATE,
) -> np.ndarray:
    """Resample mono float32 PCM from ``src_sr`` to ``target_sr``."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return np.zeros(0, dtype=np.float32)
    src = int(src_sr)
    dst = int(target_sr)
    if src <= 0 or dst <= 0:
        raise ValueError(f"Invalid sample rate conversion: {src_sr} -> {target_sr}")
    if src == dst:
        return np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32)
    divisor = math.gcd(src, dst)
    up = dst // divisor
    down = src // divisor
    if max(up, down) <= 512:
        out = resample_poly(arr, up, down, padtype="line").astype(np.float32, copy=False)
    else:
        duration = arr.size / float(src)
        out_len = max(1, int(round(duration * dst)))
        x_old = np.linspace(0.0, 1.0, num=arr.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
        out = np.interp(x_new, x_old, arr).astype(np.float32)
    return np.ascontiguousarray(np.clip(out, -1.0, 1.0), dtype=np.float32)


def read_exact(stream, expected_bytes: int, *, label: str = "Worker") -> bytes:
    """Read an exact byte count from a subprocess stdout stream."""
    if expected_bytes <= 0:
        return b""
    buf = bytearray()
    while len(buf) < expected_bytes:
        chunk = stream.read(expected_bytes - len(buf))
        if not chunk:
            raise RuntimeError(f"{label} closed pipe mid-frame")
        buf.extend(chunk)
    return bytes(buf)


class SubprocessTTSWorkerClient:
    """Thread-safe persistent JSON-header + binary-PCM subprocess client."""

    label: str = "TTS worker"
    req_prefix: str = "tts"
    allow_wav_format: bool = False

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._active_req_lock = threading.Lock()
        self._active_req_id: str | None = None
        self._req_counter = itertools.count(1)
        self._proc: subprocess.Popen[bytes] | None = None

    def is_running(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def _spawn_process(self) -> subprocess.Popen[bytes]:
        raise NotImplementedError

    def _ensure_started(self) -> subprocess.Popen[bytes]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self._proc = self._spawn_process()
        return self._proc

    def _write_json(self, proc: subprocess.Popen[bytes], payload: dict) -> None:
        with self._write_lock:
            if proc.poll() is not None or proc.stdin is None:
                raise RuntimeError(f"{self.label} stdin is closed")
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

    def cancel_active(self) -> None:
        """Cancel the active synthesis request without blocking on _lock."""
        with self._active_req_lock:
            req_id = self._active_req_id
        if req_id:
            self.cancel(req_id)

    def request(self, payload: dict) -> tuple[dict, bytes]:
        with self._lock:
            proc = self._ensure_started()
            assert proc.stdin is not None and proc.stdout is not None
            try:
                self._write_json(proc, payload)
                header_raw = proc.stdout.readline()
                if not header_raw:
                    raise RuntimeError(f"{self.label} exited unexpectedly")
                header = json.loads(header_raw.decode("utf-8"))
                if not header.get("ok"):
                    raise WorkerAppError(header.get("error") or f"{self.label} request failed")
                if self.allow_wav_format and header.get("format") == "wav":
                    return header, read_exact(proc.stdout, int(header.get("num_bytes") or 0), label=self.label)
                num_samples = int(header.get("num_samples") or 0)
                if num_samples <= 0:
                    return header, b""
                return header, read_exact(proc.stdout, num_samples * 4, label=self.label)
            except WorkerAppError:
                raise
            except Exception:
                self.close_unlocked()
                raise

    def _stream_json_pcm(
        self,
        payload_fields: dict,
        *,
        cancel_event: threading.Event | None = None,
        on_req_id=None,
    ) -> Iterator[tuple[np.ndarray, int]]:
        with self._lock:
            proc = self._ensure_started()
            assert proc.stdin is not None and proc.stdout is not None
            req_id = f"{self.req_prefix}-{next(self._req_counter)}"
            with self._active_req_lock:
                self._active_req_id = req_id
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
                payload = {"cmd": "synthesize_stream", "req_id": req_id, **payload_fields}
                self._write_json(proc, payload)
                _maybe_cancel()
                while True:
                    _maybe_cancel()
                    header_raw = proc.stdout.readline()
                    if not header_raw:
                        pipe_failed = True
                        raise RuntimeError(f"{self.label} exited unexpectedly")
                    header = json.loads(header_raw.decode("utf-8"))
                    if not header.get("ok"):
                        done_seen = True
                        raise WorkerAppError(header.get("error") or f"{self.label} synthesis failed")
                    if header.get("type") == "done":
                        done_seen = True
                        return
                    src_sr = int(header.get("sample_rate") or DEFAULT_TARGET_SAMPLE_RATE)
                    num_samples = int(header.get("num_samples") or 0)
                    raw_pcm = (
                        read_exact(proc.stdout, num_samples * 4, label=self.label)
                        if num_samples > 0
                        else b""
                    )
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
                with self._active_req_lock:
                    self._active_req_id = None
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
                                read_exact(proc.stdout, num_samples * 4, label=self.label)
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


class PrefetchingTTSMixin:
    """Shared single-worker synthesis executor and bounded lookahead prefetch loop."""

    _prefetch_limit: int = 2
    _synth_thread_prefix: str = "tts-synth"
    _log_label: str = "TTS"

    def _init_prefetch_state(self) -> None:
        self._prefetch_jobs: deque[dict] = deque()
        self._current_job: dict | None = None
        self._executor_lock = threading.Lock()
        self._synth_executor: ThreadPoolExecutor | None = None

    def _ensure_synth_executor(self) -> ThreadPoolExecutor:
        with self._executor_lock:
            if self._synth_executor is None:
                self._synth_executor = ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix=self._synth_thread_prefix,
                )
            return self._synth_executor

    def _close_synth_executor(self) -> None:
        with self._executor_lock:
            executor = self._synth_executor
            self._synth_executor = None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def _launch_stream(self, msg: tuple[str, dict], *, gated: bool) -> dict:
        sink = GatedFrameSink(self.parent) if gated else DirectFrameSink(self.parent)
        cancel_event = threading.Event()
        wake_event = threading.Event()
        future: Future = self._ensure_synth_executor().submit(
            self._synthesize_to_sink,
            msg,
            sink,
            cancel_event,
        )
        future.add_done_callback(lambda _fut: wake_event.set())
        return {
            "msg": msg,
            "sink": sink,
            "cancel_event": cancel_event,
            "wake_event": wake_event,
            "future": future,
        }

    def _finish_job(self, job: dict) -> bool:
        if not job["future"].done():
            # Wake immediately on completion or first_pcm without burning a
            # fixed 50 ms polling lag per fragment.
            job["wake_event"].wait(timeout=0.05)
            job["wake_event"].clear()
            if not job["future"].done():
                return False
        try:
            job["future"].result(timeout=0)
        except FuturesTimeoutError:
            return False
        except Exception:
            logger.exception("[%s] prefetch job failed", self._log_label)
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
        wake = job.get("wake_event")
        if wake is not None:
            wake.set()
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
            and len(self._prefetch_jobs) < self._prefetch_limit
        ):
            try:
                msg = self.msgqueue.get_nowait()
            except Empty:
                return
            self._prefetch_jobs.append(self._launch_stream(msg, gated=True))

    def _handle_prewarm_msg(self, msg: tuple[str, dict]) -> bool:
        return False

    def _on_prefetch_loop_exit(self) -> None:
        self._close_synth_executor()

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
                        if self._handle_prewarm_msg(msg):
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
            self._on_prefetch_loop_exit()
            self._synthesis_active.clear()
            logger.info("ttsreal thread stop")
