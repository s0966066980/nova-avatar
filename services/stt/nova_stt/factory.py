# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""Build the recognizer the settings name.

Sharing one loaded recognizer is the in-process adapter's job
(services/stt/nova_stt/adapter.py), not this module's.
"""
from nova_contracts.stt import SttEngineSettings
from nova_stt.base import BaseASR
from nova_stt.engines import FakeASR, WhisperASR

# "fake" is selectable by configuration only; the console lists engines from
# config_section.ENGINE_META, which does not include it.
ENGINES = {"whisper": WhisperASR, "fake": FakeASR}


def create_asr_engine(settings: SttEngineSettings) -> BaseASR:
    """Build (but do not load) the recognizer."""
    if settings.engine not in ENGINES:
        raise ValueError(f"未知的 ASR 型別: {settings.engine!r}；支援的型別: {', '.join(ENGINES)}")
    return ENGINES[settings.engine](model_size=settings.model_size, device=settings.device)
