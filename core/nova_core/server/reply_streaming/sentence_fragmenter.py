# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""Whole-sentence fragmenting for replies that are not turn-aware."""
from __future__ import annotations

import re
from typing import Callable

# Only sentence ends start a new TTS request. Commas and colons are pauses inside
# a sentence: splitting there resets the prosody and lets idle frames slip in
# between two requests.
SENTENCE_DELIMITERS = ".!?;。！？；"
MIN_SENTENCE_LENGTH = 24


class TextStreamProcessor:
    """Collects streamed text and passes on sentences of at least ``min_length``."""

    def __init__(self, delimiters: str = SENTENCE_DELIMITERS, min_length: int = MIN_SENTENCE_LENGTH):
        self.min_length = min_length
        self.buffer = ""
        self._sentence_end = re.compile(f"(?<=[{re.escape(delimiters)}])")

    def process_chunk(self, text: str, callback: Callable[[str], None]) -> None:
        *ended, rest = self._sentence_end.split(text)
        for part in ended:
            self.buffer += part
            if len(self.buffer) >= self.min_length:
                self.flush(callback)
        self.buffer += rest

    def flush(self, callback: Callable[[str], None]) -> None:
        text, self.buffer = self.buffer, ""
        if text:
            callback(text)
