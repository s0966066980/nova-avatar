# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Locale-aware TTS router that dispatches fragments across per-locale engines."""

from __future__ import annotations

from copy import deepcopy
import threading
from typing import Callable, Optional

from src.config.locale import (
    EffectiveTTSSpec,
    normalize_locale,
    resolve_effective_tts_for_locale,
    validate_tts_locale_overrides,
)
from src.tts.base import BaseTTS, State
from src.utils.logging import logger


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
        self._engines: dict[tuple[str, str], BaseTTS] = {}
        self._engines_lock = threading.RLock()
        self._state_lock = threading.Lock()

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
        if effective.overridden and effective.has_explicit_ref:
            child_config.tts.ref_file = effective.ref_file
        return child_config

    def _get_or_create_engine(self, effective: EffectiveTTSSpec) -> BaseTTS:
        signature = effective.signature
        with self._engines_lock:
            cached = self._engines.get(signature)
            if cached is not None:
                return cached
            factory = self._engine_factory
            if factory is None:
                from src.tts import factory as tts_factory

                factory = tts_factory.create_tts_engine
            child_config = self._build_child_config(effective)
            engine = factory(effective.type, child_config, self.parent)
            self._engines[signature] = engine
            return engine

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
            child = self._get_or_create_engine(effective)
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

    def flush_talk(self) -> None:
        with self._state_lock:
            super().flush_talk()
            for engine in self._list_engines():
                flush = getattr(engine, "flush_talk", None)
                if callable(flush):
                    flush()

    def has_pending_work(self) -> bool:
        if super().has_pending_work():
            return True
        for engine in self._list_engines():
            pending = getattr(engine, "has_pending_work", None)
            if callable(pending) and pending():
                return True
        return False

    def close(self) -> None:
        self.flush_talk()
        with self._engines_lock:
            engines = list(self._engines.values())
            self._engines.clear()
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
        try:
            super().process_tts(quit_event)
        finally:
            self.close()
