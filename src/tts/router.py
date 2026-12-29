# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Locale-aware TTS router that dispatches fragments across per-locale engines."""

from __future__ import annotations

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from copy import deepcopy
from queue import Empty
import threading
import time
from typing import Callable, Optional

import numpy as np

from src.config.locale import (
    EffectiveTTSSpec,
    normalize_locale,
    resolve_effective_tts_for_locale,
    validate_tts_locale_overrides,
)
from src.tts.base import BaseTTS, State
from src.tts.pcm_emitter import DirectFrameSink
from src.utils.logging import logger

ROUTER_MAX_PREFETCH_JOBS = 2


class _RouterGatedFrameSink:
    """Buffer a prefetched routed fragment until the playback barrier permits release."""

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


class _SinkParentAdapter:
    """Route a legacy child engine's put_audio_frame calls through a gated sink."""

    def __init__(self, orig_parent, sink, cancel_event: threading.Event) -> None:
        self._orig_parent = orig_parent
        self._sink = sink
        self._cancel_event = cancel_event

    def put_audio_frame(self, samples, eventpoint=None):
        if self._cancel_event.is_set():
            return False
        self._sink.emit(samples, dict(eventpoint or {}))
        self._sink.first_pcm.set()
        return True

    def __getattr__(self, name: str):
        return getattr(self._orig_parent, name)


class LocaleRoutingTTS(BaseTTS):
    """Route TTS fragments to per-locale child engines without silent fallback."""

    def __init__(
        self,
        config,
        parent,
        *,
        main_engine: Optional[str] = None,
        engine_factory: Optional[Callable[[str, object, object], BaseTTS]] = None,
    ) -> None:
        super().__init__(config, parent)
        tts_cfg = getattr(config, "tts", None)
        self._main_engine = str(
            main_engine
            if main_engine is not None
            else getattr(tts_cfg, "type", "edgetts") or "edgetts"
        ).strip().lower()
        self._main_variant = str(getattr(tts_cfg, "variant", "") or "").strip().lower()
        raw_overrides = getattr(tts_cfg, "locale_overrides", None) or {}
        self._validated_overrides = validate_tts_locale_overrides(
            self._main_engine,
            raw_overrides,
            main_variant=self._main_variant,
        )
        self._engine_factory = engine_factory
        self._engines: dict[tuple[str, str, str, str], BaseTTS] = {}
        self._engine_locks: dict[tuple[str, str, str, str], threading.Lock] = {}
        self._engines_lock = threading.RLock()
        self._state_lock = threading.Lock()
        self._active_lock = threading.Lock()
        self._pending_jobs = 0
        self._current_job: dict | None = None
        self._prefetch_jobs: deque[dict] = deque()
        self._executor_lock = threading.Lock()
        self._synth_executor: ThreadPoolExecutor | None = None

    def _ensure_synth_executor(self) -> ThreadPoolExecutor:
        with self._executor_lock:
            if self._synth_executor is None:
                self._synth_executor = ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix="tts-router-synth",
                )
            return self._synth_executor

    def _close_synth_executor(self) -> None:
        with self._executor_lock:
            executor = self._synth_executor
            self._synth_executor = None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def _list_engines(self) -> list[BaseTTS]:
        with self._engines_lock:
            return list(self._engines.values())

    def _resolve_locale(self, datainfo: dict | None) -> str:
        conv_cfg = getattr(self.config, "conversation", None)
        conv_locale = normalize_locale(getattr(conv_cfg, "locale", None))
        if isinstance(datainfo, dict):
            raw_locale = datainfo.get("locale")
            if isinstance(raw_locale, str) and raw_locale.strip():
                return normalize_locale(raw_locale, default=conv_locale)
        return conv_locale

    def _build_child_config(self, effective: EffectiveTTSSpec):
        child_config = deepcopy(self.config)
        child_config.tts.type = effective.type
        child_config.tts.variant = effective.variant
        child_config.tts.locale_overrides = {}
        child_config.conversation.locale = effective.locale
        if effective.overridden and effective.has_explicit_ref:
            child_config.tts.ref_file = effective.ref_file
        return child_config

    def _get_or_create_engine(self, effective: EffectiveTTSSpec) -> BaseTTS:
        engine, _lock = self._get_or_create_engine_with_lock(effective)
        return engine

    def _get_or_create_engine_with_lock(
        self, effective: EffectiveTTSSpec
    ) -> tuple[BaseTTS, threading.Lock]:
        signature = (effective.type, effective.variant, effective.locale, effective.ref_file)
        with self._engines_lock:
            cached = self._engines.get(signature)
            lock = self._engine_locks.get(signature)
            if cached is not None and lock is not None:
                return cached, lock
            factory = self._engine_factory
            if factory is None:
                from src.tts import factory as tts_factory

                factory = tts_factory.create_tts_engine
            child_config = self._build_child_config(effective)
            engine = factory(effective.type, child_config, self.parent)
            lock = threading.Lock()
            self._engines[signature] = engine
            self._engine_locks[signature] = lock
            return engine, lock

    def txt_to_audio(self, msg: tuple[str, dict]) -> None:
        text, raw_event = msg
        textevent = dict(raw_event or {}) if isinstance(raw_event, dict) else {}
        is_preview = bool(textevent.get("preview"))
        with self._state_lock:
            if self.state != State.RUNNING:
                return

        locale = self._resolve_locale(textevent)
        try:
            effective = resolve_effective_tts_for_locale(
                self.config,
                locale,
                main_engine=self._main_engine,
            )
            child, engine_lock = self._get_or_create_engine_with_lock(effective)
        except Exception:
            logger.exception(
                "TTS locale routing failed for locale=%s without fallback",
                locale,
            )
            if is_preview:
                raise
            self.notify_fragment_synthesis_failed(textevent, "tts_synthesis_failed")
            return

        if "locale" not in textevent or not str(textevent.get("locale") or "").strip():
            textevent["locale"] = effective.locale

        with self._state_lock:
            if self.state != State.RUNNING:
                return
            child.state = State.RUNNING

        try:
            if callable(getattr(child, "_synthesize_to_sink", None)):
                child.txt_to_audio((text, textevent))
            else:
                with engine_lock:
                    child.txt_to_audio((text, textevent))
        except Exception:
            logger.exception(
                "TTS child synthesis failed for locale=%s engine=%s variant=%s without fallback",
                effective.locale,
                effective.type,
                effective.variant,
            )
            if is_preview:
                raise
            self.notify_fragment_synthesis_failed(textevent, "tts_synthesis_failed")

    def _synthesize_to_sink(
        self,
        msg: tuple[str, dict],
        sink,
        cancel_event: threading.Event,
    ) -> None:
        text, raw_event = msg
        textevent = dict(raw_event or {}) if isinstance(raw_event, dict) else {}
        is_preview = bool(textevent.get("preview"))
        with self._state_lock:
            if self.state != State.RUNNING or cancel_event.is_set():
                return

        with self._active_lock:
            self._pending_jobs += 1
        try:
            locale = self._resolve_locale(textevent)
            try:
                effective = resolve_effective_tts_for_locale(
                    self.config,
                    locale,
                    main_engine=self._main_engine,
                )
                child, engine_lock = self._get_or_create_engine_with_lock(effective)
            except Exception:
                logger.exception(
                    "TTS locale routing failed for locale=%s without fallback",
                    locale,
                )
                if is_preview:
                    raise
                self.notify_fragment_synthesis_failed(textevent, "tts_synthesis_failed")
                return

            if "locale" not in textevent or not str(textevent.get("locale") or "").strip():
                textevent["locale"] = effective.locale

            with self._state_lock:
                if self.state != State.RUNNING or cancel_event.is_set():
                    return
                child.state = State.RUNNING

            try:
                sink_synth = getattr(child, "_synthesize_to_sink", None)
                if callable(sink_synth):
                    sink_synth((text, textevent), sink, cancel_event)
                else:
                    with engine_lock:
                        orig_parent = child.parent
                        child.parent = _SinkParentAdapter(orig_parent, sink, cancel_event)
                        try:
                            child.txt_to_audio((text, textevent))
                        finally:
                            child.parent = orig_parent
                    if not cancel_event.is_set():
                        sink.first_pcm.set()
            except Exception:
                logger.exception(
                    "TTS child synthesis failed for locale=%s engine=%s variant=%s without fallback",
                    effective.locale,
                    effective.type,
                    effective.variant,
                )
                if is_preview:
                    raise
                self.notify_fragment_synthesis_failed(textevent, "tts_synthesis_failed")
        finally:
            with self._active_lock:
                self._pending_jobs = max(0, self._pending_jobs - 1)

    def _launch_stream(self, msg: tuple[str, dict], *, gated: bool) -> dict:
        sink = _RouterGatedFrameSink(self.parent) if gated else DirectFrameSink(self.parent)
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
            logger.exception("[LocaleRoutingTTS] prefetch job failed")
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
            and len(self._prefetch_jobs) < ROUTER_MAX_PREFETCH_JOBS
        ):
            try:
                msg = self.msgqueue.get_nowait()
            except Empty:
                return
            self._prefetch_jobs.append(self._launch_stream(msg, gated=True))

    def flush_talk(self) -> None:
        with self._state_lock:
            super().flush_talk()
            for engine in self._list_engines():
                flush = getattr(engine, "flush_talk", None)
                if callable(flush):
                    flush()
        current = self._current_job
        if current is not None:
            current["cancel_event"].set()
            current["sink"].cancel()
        for job in list(self._prefetch_jobs):
            job["cancel_event"].set()
            job["sink"].cancel()

    def has_pending_work(self) -> bool:
        with self._active_lock:
            routing_active = self._pending_jobs > 0
        if routing_active or bool(self._prefetch_jobs) or self._current_job is not None:
            return True
        if super().has_pending_work():
            return True
        for engine in self._list_engines():
            pending = getattr(engine, "has_pending_work", None)
            if callable(pending) and pending():
                return True
        return False

    def close(self) -> None:
        self.flush_talk()
        self._cancel_job(self._current_job)
        self._current_job = None
        self._cancel_prefetch_jobs()
        self._close_synth_executor()
        with self._engines_lock:
            engines = list(self._engines.values())
            self._engines.clear()
            self._engine_locks.clear()
        for engine in engines:
            close_fn = getattr(engine, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    logger.warning("Failed to close routed TTS child engine", exc_info=True)
                continue
            close_worker = getattr(engine, "close_worker", None)
            if callable(close_worker):
                try:
                    close_worker()
                except Exception:
                    logger.warning("Failed to close routed TTS child worker", exc_info=True)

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
            self._synthesis_active.clear()
            self.close()
