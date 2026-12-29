# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Rewrite words a Chinese voice mispronounces, just before synthesis."""
from __future__ import annotations

import re
from collections.abc import Sequence

from nova_contracts.tts import PronunciationRule, TtsVoice


def _pattern(source: str) -> str:
    """The literal source; an English edge must not continue a longer word (AI in MAIN)."""
    before = "(?<![A-Za-z0-9])" if re.match("[A-Za-z0-9]", source) else ""
    after = "(?![A-Za-z0-9])" if re.search("[A-Za-z0-9]$", source) else ""
    return before + re.escape(source) + after


def spoken_text(text: str, rules: Sequence[PronunciationRule], voice: TtsVoice) -> str:
    """``text`` as the voice should read it: longest rule first, each part replaced once."""
    if voice.voice.startswith(("en-", "ja-", "ko-")):
        return text
    found: list[tuple[int, int, str]] = []
    for rule in sorted(rules, key=lambda item: len(item.source), reverse=True):
        for match in re.finditer(_pattern(rule.source), text, re.IGNORECASE):
            start, end = match.span()
            if all(end <= taken or start >= taken_end for taken, taken_end, _ in found):
                found.append((start, end, rule.spoken))
    parts, position = [], 0
    for start, end, spoken in sorted(found):
        parts += [text[position:start], spoken]
        position = end
    return "".join([*parts, text[position:]])


__all__ = ["spoken_text"]
