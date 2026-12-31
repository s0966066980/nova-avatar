# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""Build the synthesizer a voice names."""
from typing import Any

from nova_contracts.tts import AudioSink
from nova_tts.base import BaseTTS
from nova_tts.engines import EdgeTTS, FakeTTS, GoogleCloudTTS, MagpieTTS

# Keep in step with nova_tts.voice_catalog.CONFIGURABLE_TTS_ENGINES.
ENGINES: dict[str, type[BaseTTS]] = {
    "edgetts": EdgeTTS,
    "googletts": GoogleCloudTTS,
    "magpietts": MagpieTTS,
    "fake": FakeTTS,
}


def create_tts_engine(tts_type: str, config: Any, sink: AudioSink) -> BaseTTS:
    """One channel's synthesizer, speaking into ``sink``."""
    if tts_type not in ENGINES:
        raise ValueError(f"未知的 TTS 型別: {tts_type!r}")
    return ENGINES[tts_type](config, sink)
