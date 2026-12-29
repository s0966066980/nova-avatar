# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Local MIT-licensed MeloTTS engine running in an isolated .venv-melotts worker."""
from __future__ import annotations

import atexit
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import itertools
import json
import os
from pathlib import Path
from queue import Empty
import re
import subprocess
import threading
import time
from typing import Iterator, Optional

import numpy as np

from src.config.locale import (
    LOCALE_REGISTRY,
    MELOTTS_VOICE_IDS,
    MELOTTS_VOICE_IDS_BY_LOCALE,
    normalize_locale,
    prewarm_text_for_voice,
    voice_field_for_locale,
)
from src.tts.base import BaseTTS, State, sanitize_speech_text
from src.tts.pcm_emitter import DirectFrameSink, TurnPCMEmitter
from src.utils.logging import logger
from src.utils.paths import get_cache_dir, get_models_dir, get_project_root

DEFAULT_MELOTTS_VOICE = "ZH"
MELO_MAX_PREFETCH_JOBS = 2

_HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
_KANA_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u31f0-\u31ff]")
_HAN_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def resolve_melotts_python() -> Optional[Path]:
    """Return the Python interpreter for the isolated MeloTTS environment, or None."""
    env_bin = os.environ.get("NOVA_MELOTTS_PYTHON", "").strip()
    if env_bin:
        candidate = Path(env_bin).expanduser()
        return candidate if candidate.is_file() else None
    default_bin = get_project_root() / ".venv-melotts" / "bin" / "python"
    return default_bin if default_bin.is_file() else None


def resolve_melotts_voice(
    config=None,
    datainfo: dict | None = None,
    *,
    voice: str | None = None,
) -> str:
    """Resolve the active MeloTTS speaker ID from explicit voice, turn metadata, or config."""
    explicit = str(voice or "").strip()
    if explicit in MELOTTS_VOICE_IDS:
        return explicit
    if config is None:
        return DEFAULT_MELOTTS_VOICE
    conv_cfg = getattr(config, "conversation", None)
    locale = normalize_locale(
        (datainfo or {}).get("locale")
        or getattr(conv_cfg, "locale", None)
    )
    allowed = MELOTTS_VOICE_IDS_BY_LOCALE[locale]
    voice_field = voice_field_for_locale(locale)
    configured = str(getattr(conv_cfg, voice_field, "") or "").strip()
    if configured in allowed:
        return configured
    ref_file = str(getattr(getattr(config, "tts", None), "ref_file", "") or "").strip()
    if ref_file in allowed:
        return ref_file
    return LOCALE_REGISTRY[locale].default_melotts_voice


def select_melotts_voice_for_text(
    text: str,
    configured_voice: str,
    config=None,
) -> str:
    """Fallback-route MeloTTS speaker when LLM text script clearly mismatches voice language."""
    raw = str(text or "").strip()
    if not raw:
        return configured_voice
    hangul = len(_HANGUL_RE.findall(raw))
    kana = len(_KANA_RE.findall(raw))
    han = len(_HAN_RE.findall(raw))
    latin = len(_LATIN_RE.findall(raw))
    total = hangul + kana + han + latin
    if total == 0:
        return configured_voice

    voice_lang = "EN" if configured_voice.startswith("EN") else configured_voice
    if hangul >= 2 and (hangul / total) >= 0.3 and voice_lang != "KR":
        return resolve_melotts_voice(config, {"locale": "ko-KR"})
    if kana >= 2 and ((kana + han) / total) >= 0.4 and hangul == 0 and voice_lang != "JP":
        return resolve_melotts_voice(config, {"locale": "ja-JP"})
    if han >= 2 and kana == 0 and hangul == 0 and (han / total) >= 0.3 and voice_lang in {"EN", "KR"}:
        return resolve_melotts_voice(config, {"locale": "zh-TW"})
    if latin >= 12 and han == 0 and kana == 0 and hangul == 0 and " " in raw and voice_lang != "EN":
        return resolve_melotts_voice(config, {"locale": "en-US"})
    return configured_voice


def _read_exact(stream, expected_bytes: int) -> bytes:
    """Read an exact byte count from a subprocess stdout stream."""
    if expected_bytes <= 0:
        return b""
    buf = bytearray()
    while len(buf) < expected_bytes:
        chunk = stream.read(expected_bytes - len(buf))
        if not chunk:
            raise RuntimeError("MeloTTS worker closed pipe mid-frame")
        buf.extend(chunk)
    return bytes(buf)


class WorkerAppError(RuntimeError):
    """Application-level synthesis error returned by a healthy worker subprocess."""


class _MeloWorkerClient:
    """Thread-safe persistent subprocess client for scripts/workers/melotts_worker.py."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._active_req_lock = threading.Lock()
        self._req_counter = itertools.count(1)
        self._proc: subprocess.Popen[bytes] | None = None
        self._active_req_id: str | None = None

    def _ensure_started(self) -> subprocess.Popen[bytes]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        python_bin = resolve_melotts_python()
        if python_bin is None:
            raise RuntimeError("MeloTTS 環境尚未安裝（找不到 .venv-melotts/bin/python）")
        worker_script = get_project_root() / "scripts" / "workers" / "melotts_worker.py"
        if not worker_script.is_file():
            raise RuntimeError(f"找不到 MeloTTS worker: {worker_script}")
        env = os.environ.copy()
        hf_cache = get_models_dir() / "melotts"
        if hf_cache.is_dir():
            env.setdefault("HF_HOME", str(hf_cache))
        else:
            env.setdefault("HF_HOME", str(get_cache_dir() / "melotts"))
        env.setdefault("TOKENIZERS_PARALLELISM", "false")
        melo_threads = os.environ.get("NOVA_MELOTTS_THREADS", "4").strip() or "4"
        env["OMP_NUM_THREADS"] = melo_threads
        env["OPENBLAS_NUM_THREADS"] = melo_threads
        env["MKL_NUM_THREADS"] = melo_threads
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
                raise RuntimeError("MeloTTS worker stdin is closed")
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

    def cancel_active(self) -> None:
        """Cancel the active synthesis request without blocking on stream_synthesize's _lock."""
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
                    raise RuntimeError("MeloTTS worker exited unexpectedly")
                header = json.loads(header_raw.decode("utf-8"))
                if not header.get("ok"):
                    raise WorkerAppError(header.get("error") or "MeloTTS synthesis failed")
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
        voice: str,
        speed: float,
        *,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[np.ndarray]:
        """Yield synthesized 16 kHz float32 clause chunks while supporting mid-turn cancel."""
        with self._lock:
            proc = self._ensure_started()
            assert proc.stdin is not None and proc.stdout is not None
            req_id = f"melo-{next(self._req_counter)}"
            with self._active_req_lock:
                self._active_req_id = req_id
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
                        "voice": voice,
                        "speed": speed,
                    },
                )
                _maybe_cancel()
                while True:
                    _maybe_cancel()
                    header_raw = proc.stdout.readline()
                    if not header_raw:
                        pipe_failed = True
                        raise RuntimeError("MeloTTS worker exited unexpectedly")
                    header = json.loads(header_raw.decode("utf-8"))
                    if not header.get("ok"):
                        done_seen = True
                        raise WorkerAppError(header.get("error") or "MeloTTS synthesis failed")
                    if header.get("type") == "done":
                        done_seen = True
                        return
                    num_samples = int(header.get("num_samples") or 0)
                    raw_pcm = _read_exact(proc.stdout, num_samples * 4) if num_samples > 0 else b""
                    if cancel_event is not None and cancel_event.is_set():
                        _maybe_cancel()
                        continue
                    if raw_pcm:
                        yield np.frombuffer(raw_pcm, dtype="<f4").copy()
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


_SHARED_WORKER = _MeloWorkerClient()
atexit.register(_SHARED_WORKER.close)


def prewarm_melotts(
    voice: str | None = None,
    *,
    config=None,
    worker: _MeloWorkerClient | None = None,
) -> bool:
    """Warm up the target MeloTTS voice (model + BERT + tokenizer + CUDA kernels)."""
    if worker is None and resolve_melotts_python() is None:
        return False
    selected = resolve_melotts_voice(config, voice=voice)
    target_worker = worker or _SHARED_WORKER
    started_at = time.perf_counter()
    try:
        header, _ = target_worker.request(
            {
                "cmd": "prewarm",
                "voice": selected,
                "text": prewarm_text_for_voice(selected),
            }
        )
        elapsed = time.perf_counter() - started_at
        logger.info(
            f"[MeloTTS] prewarm ready for voice={selected} "
            f"device={header.get('device', 'unknown')} "
            f"cached={bool(header.get('cached', False))} in {elapsed:.3f}s"
        )
        return True
    except Exception as exc:
        logger.warning(f"[MeloTTS] prewarm failed for {selected}: {exc}")
        return False


class _MeloGatedFrameSink:
    """Buffer a prefetched MeloTTS fragment until the playback barrier permits release."""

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


class MeloTTS(BaseTTS):
    """Local offline MeloTTS engine supporting ZH / EN / JP / KR."""

    def __init__(self, opt, parent, *, worker: _MeloWorkerClient | None = None):
        super().__init__(opt, parent)
        self._worker = worker or _SHARED_WORKER
        self._active_lock = threading.Lock()
        self._pending_jobs = 0
        self._active_turn_id = None
        self._playback_complete_event = threading.Event()
        self._playback_complete_event.set()
        self._speaking_rate = self._resolve_speaking_rate()
        self._prefetch_jobs: deque[dict] = deque()
        self._current_job: dict | None = None
        self._executor_lock = threading.Lock()
        self._synth_executor: ThreadPoolExecutor | None = None
        if worker is None and resolve_melotts_python() is not None:
            threading.Thread(
                target=self.prewarm,
                args=(self._resolve_voice(),),
                name="melotts-prewarm",
                daemon=True,
            ).start()

    def _resolve_speaking_rate(self) -> float:
        tts_cfg = getattr(self.config, "tts", None)
        try:
            rate = float(getattr(tts_cfg, "speaking_rate", 1.0) or 1.0)
        except (TypeError, ValueError):
            rate = 1.0
        return max(0.5, min(2.0, rate))

    def _resolve_voice(self, datainfo: dict | None = None) -> str:
        return resolve_melotts_voice(self.config, datainfo)

    def _ensure_synth_executor(self) -> ThreadPoolExecutor:
        with self._executor_lock:
            if self._synth_executor is None:
                self._synth_executor = ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix="melotts-synth",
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
        voice: str,
        speaking_rate: float,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[np.ndarray]:
        if hasattr(self._worker, "stream_synthesize"):
            yield from self._worker.stream_synthesize(
                text,
                voice,
                speaking_rate,
                cancel_event=cancel_event,
            )
            return
        _, raw_pcm = self._worker.request(
            {
                "cmd": "synthesize",
                "text": str(text or ""),
                "voice": voice,
                "speed": speaking_rate,
            }
        )
        if raw_pcm:
            yield np.frombuffer(raw_pcm, dtype="<f4").copy()

    def synthesize_pcm(
        self,
        text: str,
        *,
        voice: str | None = None,
        speaking_rate: float | None = None,
    ) -> np.ndarray:
        """Synthesize 16kHz mono float32 PCM synchronously (also used for console preview)."""
        selected_voice = resolve_melotts_voice(self.config, voice=voice)
        speed = (
            self._speaking_rate
            if speaking_rate is None
            else max(0.5, min(2.0, float(speaking_rate)))
        )
        chunks = [
            chunk
            for chunk in self._iter_pcm_chunks(text, selected_voice, speed)
            if chunk.size > 0
        ]
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        if len(chunks) == 1:
            return chunks[0]
        return np.concatenate(chunks)

    def prewarm(self, voice: str | None = None) -> bool:
        selected = resolve_melotts_voice(self.config, voice=voice)
        return prewarm_melotts(selected, config=self.config, worker=self._worker)

    def flush_talk(self):
        super().flush_talk()
        with self._active_lock:
            self._active_turn_id = None
            self._playback_complete_event.set()
        current = self._current_job
        if current is not None:
            current["cancel_event"].set()
            current["sink"].cancel()
            req_id = current.get("req_id")
            if isinstance(req_id, str) and req_id and hasattr(self._worker, "cancel"):
                self._worker.cancel(req_id)
            elif hasattr(self._worker, "cancel_active"):
                self._worker.cancel_active()
        for job in list(self._prefetch_jobs):
            job["cancel_event"].set()
            job["sink"].cancel()
            req_id = job.get("req_id")
            if isinstance(req_id, str) and req_id and hasattr(self._worker, "cancel"):
                self._worker.cancel(req_id)

    def has_pending_work(self) -> bool:
        with self._active_lock:
            pending = self._pending_jobs > 0 or not self._playback_complete_event.is_set()
        return pending or bool(self._prefetch_jobs) or super().has_pending_work()

    def _synthesize_to_sink(
        self,
        msg: tuple[str, dict],
        sink,
        cancel_event: threading.Event,
    ) -> None:
        text, textevent = msg
        event_dict = textevent if isinstance(textevent, dict) else {}
        if event_dict.get("prewarm"):
            self.prewarm(self._resolve_voice(event_dict))
            return

        turn_id = event_dict.get("turn_id")
        is_preview = bool(event_dict.get("preview"))
        speech_text = sanitize_speech_text(str(text or ""))
        if not speech_text:
            if is_preview:
                raise RuntimeError("MeloTTS preview text is empty")
            if event_dict:
                self.notify_fragment_synthesis_failed(event_dict, "tts_empty_audio")
            return

        with self._active_lock:
            self._pending_jobs += 1
            if turn_id is not None:
                self._active_turn_id = turn_id
                self._playback_complete_event.clear()

        start_time = time.time()
        configured_voice = self._resolve_voice(event_dict or None)
        voice = select_melotts_voice_for_text(speech_text, configured_voice, self.config)
        if voice != configured_voice:
            logger.warning(
                f"[MeloTTS] text script mismatch: configured={configured_voice} routed={voice}"
            )
        emitter = TurnPCMEmitter(self, speech_text, event_dict, frame_sink=sink)
        slice_size = max(self.chunk * 4, 1280)
        try:
            for pcm_chunk in self._iter_pcm_chunks(speech_text, voice, self._speaking_rate, cancel_event):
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
                        raise RuntimeError("MeloTTS returned empty audio")
                    if event_dict:
                        self.notify_fragment_synthesis_failed(event_dict, "tts_empty_audio")
                else:
                    logger.info(f"[MeloTTS] {voice} synthesized in {time.time() - start_time:.3f}s")
        except Exception as exc:
            logger.error(f"[MeloTTS] synthesis failed for voice={voice}: {exc}")
            if is_preview:
                raise
            if not emitter.emitted and event_dict:
                self.notify_fragment_synthesis_failed(event_dict, "tts_synthesis_failed")
        finally:
            with self._active_lock:
                self._pending_jobs = max(0, self._pending_jobs - 1)
                if self._pending_jobs == 0:
                    self._playback_complete_event.set()

    def _launch_stream(self, msg: tuple[str, dict], *, gated: bool) -> dict:
        sink = _MeloGatedFrameSink(self.parent) if gated else DirectFrameSink(self.parent)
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
            logger.exception("[MeloTTS] prefetch job failed")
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
        """Synthesize bounded lookahead fragments while earlier audio drains."""
        while (
            self.state == State.RUNNING
            and len(self._prefetch_jobs) < MELO_MAX_PREFETCH_JOBS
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
                            self.prewarm(self._resolve_voice(msg[1]))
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

    def txt_to_audio(self, msg):
        self._synthesize_to_sink(msg, DirectFrameSink(self.parent), threading.Event())
