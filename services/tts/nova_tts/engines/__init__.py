# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Modified by HongXian0903, 2026. See LICENSE and NOTICE.

"""TTS 引擎實現集中入口。

對外只需要從這裡 import 對應的引擎類即可，例如：

    from nova_tts.engines import EdgeTTS, MatchaTTS
"""

from nova_tts.base import BaseTTS, State
from .edge import EdgeTTS
from .google import GoogleCloudTTS
from .matcha import MatchaTTS
from .fake import FakeTTS

__all__ = [
    "BaseTTS",
    "State",
    "EdgeTTS",
    "GoogleCloudTTS",
    "MatchaTTS",
    "FakeTTS",
]
