# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The TTS engines and Edge voices the layer offers, and the rules for saved TTS settings.

TTS settings name a voice by an Edge voice name or, for Matcha, a voice model by
its ``models/tts`` catalog ID, so a settings request can never point an engine at
an arbitrary file on the host. This module also upgrades saved settings written
for engines that no longer exist: they load as Edge TTS and the console shows a
notice instead of failing.
"""

from __future__ import annotations

import re
from typing import Any

from nova_core.utils.logging import logger

# Edge voice names name voices on the server side.
SERVER_SIDE_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
# The TTS engines a console offers (the engine lists and the voice catalog).
TTS_ENGINES = frozenset({"edgetts", "matcha", "googletts"})
# Engines a configuration may name without any console offering them: the
# silent fake of tests and rehearsals (spec decision 15).
TEST_TTS_ENGINES = frozenset({"fake"})
# Every engine nova_tts.factory builds.
CONFIGURABLE_TTS_ENGINES = TTS_ENGINES | TEST_TTS_ENGINES
# Engines whose ``ref_file`` is a voice-model ID (nova_tts.voice_models).
VOICE_MODEL_ENGINES = frozenset({"matcha"})
# Engines that speak en-US as well as zh-TW.
ENGLISH_TTS_ENGINES = frozenset({"edgetts", "matcha", "googletts"}) | TEST_TTS_ENGINES
DEFAULT_EDGE_VOICE = "zh-TW-HsiaoChenNeural"
DEFAULT_GOOGLE_VOICE = "cmn-TW-Wavenet-A"
DEFAULT_GOOGLE_EN_US_VOICE = "en-US-Standard-C"
# The Edge voices every list of choices is built from (the console, the conversation
# settings and the voice-training teacher); the first one is the default.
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
GOOGLE_TTS_ZH_TW_VOICES = (
    {"id": "cmn-TW-Wavenet-A", "name": "cmn-TW-Wavenet-A", "gender": "female", "label": "台灣華語 WaveNet A（女聲）"},
    {"id": "cmn-TW-Wavenet-B", "name": "cmn-TW-Wavenet-B", "gender": "male", "label": "台灣華語 WaveNet B（男聲）"},
    {"id": "cmn-TW-Wavenet-C", "name": "cmn-TW-Wavenet-C", "gender": "male", "label": "台灣華語 WaveNet C（男聲）"},
    {"id": "cmn-TW-Standard-A", "name": "cmn-TW-Standard-A", "gender": "female", "label": "台灣華語 Standard A（女聲）"},
    {"id": "cmn-TW-Standard-B", "name": "cmn-TW-Standard-B", "gender": "male", "label": "台灣華語 Standard B（男聲）"},
    {"id": "cmn-TW-Standard-C", "name": "cmn-TW-Standard-C", "gender": "male", "label": "台灣華語 Standard C（男聲）"},
)
GOOGLE_TTS_EN_US_VOICES = (
    {"id": "en-US-Neural2-F", "label": "Neural2 F（美式女聲）"},
    {"id": "en-US-Neural2-D", "label": "Neural2 D（美式男聲）"},
    {"id": "en-US-Wavenet-F", "label": "WaveNet F（美式女聲）"},
    {"id": "en-US-Wavenet-D", "label": "WaveNet D（美式男聲）"},
)
# Settings of TTS engines removed over time; dropped from saved settings on load.
REMOVED_TTS_FIELDS = ("mode", "language", "speaker", "instruct", "device",
                      "ref_text", "tts_server", "model")


class VoiceChoiceError(ValueError):
    """A voice choice that breaks a rule; the text is shown to the administrator."""


# ------------------------------------------------------------------ input rules


def check_reference(engine: str, value: Any) -> str:
    """``value`` as a voice for ``engine``: a voice-model ID or an Edge voice name.

    A voice-model ID is checked for format only, so a saved choice survives
    while its model is missing; ``check_voice_model_installed`` asks for it
    to be listed when a voice is saved, applied or previewed.
    """
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise VoiceChoiceError("聲線格式不正確")
    value = value.strip()
    engine = str(engine or "").strip().lower()
    if engine in VOICE_MODEL_ENGINES:
        from nova_tts.voice_models import VOICE_MODEL_ID

        if value and not VOICE_MODEL_ID.fullmatch(value):
            raise VoiceChoiceError("聲線模型 ID 只能包含英數字、點、底線與連字號")
        return value
    if value and not SERVER_SIDE_REFERENCE.fullmatch(value):
        raise VoiceChoiceError("聲線名稱只能包含英數字、底線與連字號")
    return value


def check_voice_model_installed(value: str) -> None:
    """Refuse a voice-model ID that ``list_voice_models`` does not list, naming it."""
    from nova_tts.voice_models import list_voice_models

    if value and value not in {model.id for model in list_voice_models()}:
        raise VoiceChoiceError(f"聲線模型「{value[:120]}」不在 models/tts 清單中，請改選已安裝的聲線模型")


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
               "請到數位人設定檔的「聲音」改選 Edge TTS 或 Matcha 聲線並套用")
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
            if engine in VOICE_MODEL_ENGINES:
                # Never another voice model: the engine then asks for one to be chosen.
                logger.warning("%s 的聲線模型 ID 格式不正確，已清空；請在數位人設定檔的「聲音」"
                               "重新選擇：%r", where, current)
            else:
                if engine == "edgetts":
                    updated = DEFAULT_EDGE_VOICE
                elif engine == "googletts":
                    updated = DEFAULT_GOOGLE_VOICE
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
