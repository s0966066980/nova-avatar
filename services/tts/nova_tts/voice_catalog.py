# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The TTS engines and Edge voices the layer offers, and the rules for saved TTS settings.

TTS settings name a voice by an Edge or Google Cloud voice name, so a settings
request can never point an engine at an arbitrary file on the host. This module also upgrades saved settings written
for engines that no longer exist: they load as Edge TTS and the console shows a
notice instead of failing.
"""

from __future__ import annotations

import re
from typing import Any

from nova_contracts.locales import DEFAULT_LOCALE, LOCALES
from nova_core.utils.logging import logger

# Edge voice names name voices on the server side.
SERVER_SIDE_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
# The TTS engines a console offers (the engine lists and the voice catalog).
TTS_ENGINES = frozenset({"edgetts", "googletts", "magpietts"})
# Engines a configuration may name without any console offering them: the
# silent fake of tests and rehearsals (spec decision 15).
TEST_TTS_ENGINES = frozenset({"fake"})
# Every engine nova_tts.factory builds.
CONFIGURABLE_TTS_ENGINES = TTS_ENGINES | TEST_TTS_ENGINES
# Engines that speak every conversation language, not only zh-TW.
MULTILINGUAL_TTS_ENGINES = TTS_ENGINES | TEST_TTS_ENGINES
DEFAULT_EDGE_VOICE = "zh-TW-HsiaoChenNeural"
DEFAULT_GOOGLE_VOICE = "cmn-TW-Wavenet-A"
# The Google Cloud voice of each conversation language a profile starts with.
DEFAULT_GOOGLE_VOICES = {
    "zh-TW": DEFAULT_GOOGLE_VOICE,
    "en-US": "en-US-Standard-C",
    "ja-JP": "ja-JP-Standard-A",
    "ko-KR": "ko-KR-Standard-A",
}
# The Edge voices every list of choices is built from (the console, the conversation
# settings); the first one is the default.
EDGE_TTS_ZH_TW_VOICES = (
    {"id": "zh-TW-HsiaoChenNeural", "name": "HsiaoChen", "gender": "female", "label": "曉臻（女聲）"},
    {"id": "zh-TW-HsiaoYuNeural", "name": "HsiaoYu", "gender": "female", "label": "曉雨（女聲）"},
    {"id": "zh-TW-YunJheNeural", "name": "YunJhe", "gender": "male", "label": "雲哲（男聲）"},
)
EDGE_TTS_EN_US_VOICES = (
    {"id": "en-US-JennyNeural", "label": "Jenny（美式女聲）"},
    {"id": "en-US-AriaNeural", "label": "Aria（美式女聲）"},
    {"id": "en-US-GuyNeural", "label": "Guy（美式男聲）"},
)
EDGE_TTS_JA_JP_VOICES = (
    {"id": "ja-JP-NanamiNeural", "label": "Nanami（日語女聲）"},
    {"id": "ja-JP-KeitaNeural", "label": "Keita（日語男聲）"},
)
EDGE_TTS_KO_KR_VOICES = (
    {"id": "ko-KR-SunHiNeural", "label": "SunHi（韓語女聲）"},
    {"id": "ko-KR-InJoonNeural", "label": "InJoon（韓語男聲）"},
    {"id": "ko-KR-HyunsuMultilingualNeural", "label": "Hyunsu（韓語男聲）"},
)
EDGE_TTS_VOICES = {
    "zh-TW": EDGE_TTS_ZH_TW_VOICES,
    "en-US": EDGE_TTS_EN_US_VOICES,
    "ja-JP": EDGE_TTS_JA_JP_VOICES,
    "ko-KR": EDGE_TTS_KO_KR_VOICES,
}
# MagpieTTS speaks every language with the same speakers, so a voice names both:
# ``ja-JP-Magpie-Aria``. The first speaker is the default.
MAGPIE_SPEAKERS = (("Aria", "女聲"), ("Sofia", "女聲"), ("Jason", "男聲"), ("John", "男聲"), ("Leo", "男聲"))
MAGPIE_VOICES = {
    locale: tuple({"id": f"{locale}-Magpie-{name}", "name": name, "label": f"{name}（{gender}）"}
                  for name, gender in MAGPIE_SPEAKERS)
    for locale in LOCALES
}


def magpie_speaker(voice: str) -> tuple[str, str]:
    """The language code and speaker a MagpieTTS voice names; ``ValueError`` for another voice."""
    for locale, voices in MAGPIE_VOICES.items():
        for item in voices:
            if item["id"] == voice:
                return locale[:2], item["name"]
    raise ValueError(f"不是 MagpieTTS 聲線：{voice!r}")


# Settings of TTS engines removed over time; dropped from saved settings on load.
REMOVED_TTS_FIELDS = ("mode", "language", "speaker", "instruct", "device",
                      "ref_text", "tts_server", "model")

_GOOGLE_TIER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("instant-custom", re.compile(r"(?:^|[-_\s:])(?:instant[-_\s]*)?custom(?:$|[-_\s:])")),
    ("chirp3-hd", re.compile(r"(?:^|[-_\s:])chirp(?:\s*3)?[-_\s:]*hd(?:$|[-_\s:])")),
    ("standard", re.compile(r"(?:^|[-_\s:])standard(?:$|[-_\s:])")),
    ("wavenet", re.compile(r"(?:^|[-_\s:])wavenet(?:$|[-_\s:])")),
    ("neural2", re.compile(r"(?:^|[-_\s:])neural2(?:$|[-_\s:])")),
    ("polyglot", re.compile(r"(?:^|[-_\s:])polyglot(?:$|[-_\s:])")),
    ("studio", re.compile(r"(?:^|[-_\s:])studio(?:$|[-_\s:])")),
)


def classify_google_voice_tier(voice_name: str | None) -> str:
    """Classify a Google Cloud TTS voice name into the model tier Google prices it by."""
    if not isinstance(voice_name, str):
        return "unknown"
    normalized = voice_name.strip().lower()
    if not normalized:
        return "unknown"
    for tier, pattern in _GOOGLE_TIER_PATTERNS:
        if pattern.search(normalized):
            return tier
    return "unknown"


class VoiceChoiceError(ValueError):
    """A voice choice that breaks a rule; the text is shown to the administrator."""


# ------------------------------------------------------------------ input rules


def check_reference(engine: str, value: Any) -> str:
    """``value`` as a voice name for ``engine``; only the format is checked."""
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise VoiceChoiceError("聲線格式不正確")
    value = value.strip()
    if value and not SERVER_SIDE_REFERENCE.fullmatch(value):
        raise VoiceChoiceError("聲線名稱只能包含英數字、底線與連字號")
    return value


# ------------------------------------------------------------------ saved settings

# Why saved settings were switched to Edge TTS in this process, for the console.
_removed_engine_notices: list[str] = []


def removed_engine_notice() -> str:
    """The console message for saved settings that named a removed TTS engine."""
    return "；".join(dict.fromkeys(_removed_engine_notices))


def clear_removed_engine_notice() -> None:
    _removed_engine_notices.clear()


def _fall_back_to_edge(values: dict, engine: str, where: str) -> None:
    """Switch saved settings of a removed engine to Edge TTS instead of failing."""
    message = (f"{where} 的 TTS 引擎「{engine[:40]}」已移除，已改用 Edge TTS（開發用）；"
               "請到數位人設定檔的「聲音」改選 Edge TTS 或 Google Cloud TTS 並套用")
    logger.warning(message)
    _removed_engine_notices.append(message)
    values["type"] = "edgetts"
    if "ref_file" in values:
        values["ref_file"] = DEFAULT_EDGE_VOICE


def migrate_tts_values(values: dict, *, where: str) -> bool:
    """Bring saved TTS settings under the current engines and input rules.

    Mutates ``values`` and returns whether anything changed. A removed engine
    (BreezyVoice and the engines before it) becomes Edge TTS, REMOVED_TTS_FIELDS
    are dropped, and a ``ref_file`` that breaks a rule is cleared and logged.
    """
    changed = False
    for key in REMOVED_TTS_FIELDS:
        if key in values:
            del values[key]
            changed = True
    engine = str(values.get("type") or "edgetts").strip().lower()
    if engine not in CONFIGURABLE_TTS_ENGINES:
        _fall_back_to_edge(values, engine, where)
        return True
    if "ref_file" in values:
        current = values["ref_file"]
        try:
            updated = check_reference(engine, current)
        except VoiceChoiceError:
            updated = ""
            if engine == "edgetts":
                updated = DEFAULT_EDGE_VOICE
            elif engine == "googletts":
                updated = DEFAULT_GOOGLE_VOICE
            elif engine == "magpietts":
                updated = MAGPIE_VOICES[DEFAULT_LOCALE][0]["id"]
            logger.warning("%s 的 tts.ref_file 不是有效的聲線，已改為「%s」：%r", where, updated, current)
        if updated != current:
            values["ref_file"] = updated
            changed = True
    return changed


def migrate_tts_config(tts, *, where: str) -> bool:
    """migrate_tts_values for a TTSConfig-like object."""
    keys = ("type", "ref_file")
    values = {key: getattr(tts, key) for key in keys if hasattr(tts, key)}
    changed = migrate_tts_values(values, where=where)
    for key in keys:
        if key in values:
            setattr(tts, key, values[key])
    return changed
