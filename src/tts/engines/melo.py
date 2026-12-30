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
from src.tts.engines._neural_common import (
    PrefetchingTTSMixin,
    SubprocessTTSWorkerClient,
    WorkerAppError,
    read_exact as _shared_read_exact,
)
from src.tts.pcm_emitter import DirectFrameSink, GatedFrameSink as _MeloGatedFrameSink, TurnPCMEmitter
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
    return _shared_read_exact(stream, expected_bytes, label="MeloTTS worker")


class _MeloWorkerClient(SubprocessTTSWorkerClient):
    """Thread-safe persistent subprocess client for scripts/workers/melotts_worker.py."""

    label = "MeloTTS worker"
    req_prefix = "melo"
    allow_wav_format = False

    def _spawn_process(self) -> subprocess.Popen[bytes]:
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
        return subprocess.Popen(
            [str(python_bin), str(worker_script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
            env=env,
        )

    def stream_synthesize(
        self,
        text: str,
        voice: str,
        speed: float,
        *,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[np.ndarray]:
        """Yield synthesized 16 kHz float32 clause chunks while supporting mid-turn cancel."""
        for chunk, _src_sr in self._stream_json_pcm(
            {"text": str(text or ""), "voice": voice, "speed": speed},
            cancel_event=cancel_event,
        ):
            yield chunk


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


class MeloTTS(PrefetchingTTSMixin, BaseTTS):
    """Local offline MeloTTS engine supporting ZH / EN / JP / KR."""

    _prefetch_limit = MELO_MAX_PREFETCH_JOBS
    _synth_thread_prefix = "melotts-synth"
    _log_label = "MeloTTS"

    def __init__(self, opt, parent, *, worker: _MeloWorkerClient | None = None):
        super().__init__(opt, parent)
        self._worker = worker or _SHARED_WORKER
        self._active_lock = threading.Lock()
        self._pending_jobs = 0
        self._active_turn_id = None
        self._playback_complete_event = threading.Event()
        self._playback_complete_event.set()
        self._speaking_rate = self._resolve_speaking_rate()
        self._init_prefetch_state()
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

    def _handle_prewarm_msg(self, msg: tuple[str, dict]) -> bool:
        if isinstance(msg[1], dict) and msg[1].get("prewarm"):
            self.prewarm(self._resolve_voice(msg[1]))
            return True
        return False

    def txt_to_audio(self, msg):
        self._synthesize_to_sink(msg, DirectFrameSink(self.parent), threading.Event())
