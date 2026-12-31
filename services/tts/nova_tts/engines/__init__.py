# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""The speech synthesizers this layer can run."""
from .edge import EdgeTTS
from .fake import FakeTTS
from .google import GoogleCloudTTS
from .magpie import MagpieTTS

__all__ = ["EdgeTTS", "FakeTTS", "GoogleCloudTTS", "MagpieTTS"]
