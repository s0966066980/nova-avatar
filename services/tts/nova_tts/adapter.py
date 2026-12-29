# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The TTS layer's entry point: ``TtsService`` and ``TtsRuntime`` served in-process.

The core reaches the TTS layer only through this module and ``config_section``;
everything else under ``nova_tts`` is internal (import-linter contract
``tts-internals-private``, ADR 0027).

The real-time path sends each 20 ms frame from the selected engine's thread
straight to the core's ``AudioSink`` (ADR 0007). Each session selects its active
engine and voice through one speech channel (ADR 0033).
"""
from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from threading import Lock
from types import SimpleNamespace
from typing import Any, Optional

import numpy as np

from nova_contracts import CONTRACT_VERSION
from nova_contracts.common import ServiceHealth
from nova_contracts.tts import (
    AudioSink,
    SpeechChannel,
    SynthesisRequest,
    TtsEngineSettings,
    TtsError,
    TtsVoice,
    VoicePreparation,
    strip_visual_markup,
)
from nova_tts import google_auth, magpie_runtime
from nova_tts.base import BaseTTS
from nova_tts.engines import edge
from nova_tts.factory import create_tts_engine
from nova_tts.google_auth import GoogleAuthError
from nova_tts.pronunciation import spoken_text
from nova_core.utils.logging import logger

SAMPLE_RATE = 16000
_PCM_CHUNK_BYTES = 32 * 1024

EngineFactory = Callable[[str, Any, AudioSink], BaseTTS]


def _engine_config(voice: TtsVoice, settings: TtsEngineSettings) -> SimpleNamespace:
    """The configuration object the engines read (``config.tts`` / ``audio``)."""
    return SimpleNamespace(
        tts=SimpleNamespace(
            type=voice.engine,
            ref_file=voice.voice,
            speaking_rate=voice.speaking_rate,
            edge_persistent_worker=voice.edge_persistent_worker,
            edge_prefetch=voice.edge_prefetch,
            edge_connection_reuse=voice.edge_connection_reuse,
        ),
        audio=SimpleNamespace(fps=settings.frames_per_second),
    )


class _EngineChannel:
    """Select one engine at a time and share the session's stop event."""

    def __init__(self, voice: TtsVoice, sink: AudioSink,
                 settings: Callable[[], TtsEngineSettings], create_engine: EngineFactory) -> None:
        self._voice = voice
        self._sink = sink
        self._settings = settings
        self._create_engine = create_engine
        self._lock = Lock()
        self._startup_lock = Lock()
        self._selection = 0
        self._quit_event = None
        self._turn_id = None
        self._pronunciations = settings().pronunciations
        self._engine = create_engine(voice.engine, _engine_config(voice, settings()), sink)
        self._engines = {voice.engine: self._engine}

    @property
    def voice(self) -> TtsVoice:
        return self._voice

    def set_voice(self, voice: TtsVoice) -> None:
        config = _engine_config(voice, self._settings())
        with self._lock:
            self._selection += 1
            selection = self._selection
            if (engine := self._engines.get(voice.engine)) is not None:
                self._select_voice(engine, voice, config)
                return
        # Creation and render startup may block. A flush must always be able
        # to stop the active engine while the replacement is being prepared.
        with self._startup_lock:
            with self._lock:
                if selection != self._selection:
                    return
                engine = self._engines.get(voice.engine)
            if engine is None:
                engine = self._create_engine(voice.engine, config, self._sink)
                if self._quit_event is not None and not self._quit_event.is_set():
                    engine.render(self._quit_event)
            with self._lock:
                self._engines[voice.engine] = engine
                # A newer selection (such as reverting a cancelled role
                # transition) supersedes a still-starting engine.
                if selection == self._selection:
                    self._select_voice(engine, voice, config)

    def _select_voice(self, engine, voice, config) -> None:
        if engine is not self._engine:
            self._engine.flush_talk()
        # Keep previously opened workers idle so returning to a role can reuse its engine.
        engine.config = config
        self._engine = engine
        self._voice = voice

    def speak(self, text: str, eventpoint: dict) -> None:
        with self._lock:
            # A turn keeps the rules it started with.
            turn_id = eventpoint.get("turn_id")
            if turn_id is None or turn_id != self._turn_id:
                self._turn_id = turn_id
                self._pronunciations = self._settings().pronunciations
            self._engine.put_msg_txt(spoken_text(text, self._pronunciations, self._voice), eventpoint)

    def flush(self) -> None:
        with self._lock:
            self._engine.flush_talk()

    def has_pending_work(self) -> bool:
        return self._engine.has_pending_work()

    def run(self, quit_event: Any) -> None:
        with self._startup_lock:
            self._quit_event = quit_event
            with self._lock:
                engines = tuple(self._engines.values())
            for engine in engines:
                engine.render(quit_event)


class _CollectingSink:
    """An ``AudioSink`` that keeps up to ``limit`` samples of one synthesis."""

    def __init__(self, limit: Optional[int]) -> None:
        self.frames: list[np.ndarray] = []
        self._limit = limit
        self._samples = 0
        self.failure = ""

    def put_audio_frame(self, samples: np.ndarray, eventpoint: dict) -> bool:
        if self._limit is None or self._samples < self._limit:
            frame = np.asarray(samples, dtype=np.float32)
            self.frames.append(frame)
            self._samples += frame.size
        return True

    def accepts_media(self, eventpoint: dict, stage: str) -> bool:
        return True

    def fragment_playback_committed(self, eventpoint: dict) -> bool:
        return False

    def fragment_playback_ended(self, eventpoint: dict) -> bool:
        return True

    def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
        self.failure = reason

    def observe_tts_onset_preroll_ms(self, milliseconds: float) -> None:
        pass

    def observe_tts_retry(self, *, after_commit: bool) -> None:
        pass

    def mark_stage_end(self, stage: str) -> None:
        pass

    def pcm(self) -> bytes:
        if not self.frames:
            return b""
        samples = np.concatenate(self.frames)
        if self._limit is not None:
            samples = samples[: self._limit]
        return (np.clip(samples, -1.0, 1.0) * 32767.0).round().astype("<i2").tobytes()


class InProcessTtsService:
    """The TTS layer in the core's process: one instance per server."""

    def __init__(
        self,
        settings: TtsEngineSettings,
        *,
        create_engine: EngineFactory = create_tts_engine,
    ) -> None:
        self._settings = settings
        self._create_engine = create_engine

    # ------------------------------------------------------------ service

    def health(self) -> ServiceHealth:
        return ServiceHealth(contract_version=CONTRACT_VERSION, engine="in-process", ready=True)

    def apply_engine(self, settings: TtsEngineSettings) -> TtsEngineSettings:
        self._settings = settings
        return settings

    def prepare_voice(self, request: VoicePreparation) -> TtsVoice:
        voice = request.voice
        if voice.engine == "edgetts":
            timeout = request.timeout_seconds or edge.EDGE_WARMUP_TIMEOUT_SECONDS
            if not edge.prewarm_edge_tts(voice.voice, decode_pcm=True,
                                         keep_connection=voice.edge_connection_reuse,
                                         timeout_seconds=timeout):
                raise TtsError("Edge TTS 暫時無法連線", status=503)
        elif voice.engine == "googletts":
            cred_status = google_auth.credentials_status()
            if not cred_status.get("ready"):
                raise TtsError(
                    str(cred_status.get("reason") or "尚未設定 Google Cloud TTS 伺服器端憑證"),
                    status=400,
                    extra={"reason": "google_credentials_not_ready", "credentials": cred_status},
                )
        elif voice.engine == "magpietts":
            try:
                magpie_runtime.runtime.ensure_ready()
            except magpie_runtime.MagpieTtsError as exc:
                raise TtsError(str(exc), status=503) from exc
        return voice

    def synthesize(self, request: SynthesisRequest) -> Iterator[bytes]:
        # In-process this is the bounded, non-real-time path (previews): the
        # engine runs to the end of the fragment here, then the PCM is returned.
        limit = None if request.max_seconds is None else int(request.max_seconds * SAMPLE_RATE)
        sink = _CollectingSink(limit)
        text = strip_visual_markup(request.fragment.text)
        if request.apply_pronunciations:
            text = spoken_text(text, self._settings.pronunciations, request.voice)
        try:
            engine = self._create_engine(request.voice.engine, _engine_config(request.voice, self._settings), sink)
            engine.txt_to_audio((text, {"synthesis": request.fragment.fragment_id,
                                        "estimated_seconds": request.fragment.estimated_seconds}))
        except GoogleAuthError as exc:
            raise TtsError(
                str(exc),
                status=400,
                extra={"reason": "google_credentials_not_ready"},
            ) from exc
        except Exception as exc:
            raise TtsError(str(exc), status=502) from exc
        pcm = sink.pcm()
        return iter([pcm[start:start + _PCM_CHUNK_BYTES] for start in range(0, len(pcm), _PCM_CHUNK_BYTES)])

    # ------------------------------------------------------------ runtime

    def open_channel(self, voice: TtsVoice, sink: AudioSink) -> SpeechChannel:
        return _EngineChannel(voice, sink, lambda: self._settings, self._create_engine)

    def keep_engines(self, engines: Collection[str]) -> None:
        magpie_runtime.runtime.keep("magpietts" in engines)

    def close(self, *, force: bool = False) -> None:
        # A forced exit closes the MagpieTTS child's stdin, which ends it.
        if force:
            return
        magpie_runtime.runtime.keep(False)
        try:
            edge.shutdown_edge_tts()
        except Exception:
            logger.exception("關閉 Edge TTS 連線失敗")


def create_tts_service(settings: TtsEngineSettings) -> InProcessTtsService:
    """The process's TTS service and runtime; the core creates one at startup."""
    return InProcessTtsService(settings)


__all__ = ["InProcessTtsService", "create_tts_service"]
