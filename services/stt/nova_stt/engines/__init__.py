# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""The speech recognizers this layer can run."""
from .fake import FakeASR
from .whisper import WhisperASR

__all__ = ["FakeASR", "WhisperASR"]
