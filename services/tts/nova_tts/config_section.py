# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
# The configuration dataclasses below were moved here from core/nova_core/config/schema.py,
# which is derived from Kedreamix/Linly-Talker-Stream (Apache-2.0) and modified by
# HongXian0903, 2026. See LICENSE and NOTICE.

"""The TTS layer's rules for its configuration sections, for the core.

The layer owns the ``tts`` section and the ``tts`` part of
every role profile. ``migrate_config`` cleans a saved ``tts`` section before it
is built, and
``migrate_voice_sources`` / ``migrate_profile_voice`` bring saved voices under the
current engines (a removed engine becomes Edge TTS) once a configuration file or
role library is loaded. ``voice`` and ``engine_settings`` turn the sections into the
contract's DTOs. Refusals are ``ValueError`` whose text is shown to the administrator.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nova_contracts.tts import PronunciationRule, TtsEngineSettings, TtsVoice
from nova_tts import google_auth, voice_catalog
from nova_tts.engines import google as google_engine
from nova_tts.voice_catalog import REMOVED_TTS_FIELDS, migrate_tts_config


@dataclass
class TTSConfig:
    voice_en_us: str = "en-US-JennyNeural"
    """TTS 配置"""
    type: str = "edgetts"  # edgetts | googletts
    # Edge 聲線名稱或 Google Cloud 聲線名稱
    ref_file: str = "zh-TW-HsiaoChenNeural"
    speaking_rate: float = 1.0
    edge_persistent_worker: bool = True
    edge_prefetch: bool = True
    edge_connection_reuse: bool = True


# What each engine speaks with, which the console uses to show the right voice picker:
# an Edge voice name or a Google Cloud voice name.
# A new engine declares its kind here.
VOICE_SOURCE_EDGE = "edge_voice"
VOICE_SOURCE_GOOGLE = "google_voice"

# The engines the console offers, with their label (which carries the usage restriction),
# the Python module that must be installed, and what the engine needs.
ENGINE_META = {
    "edgetts": {
        "label": "Edge TTS (Development only)",
        "module": "edge_tts",
        "description": (
            "開發用：Microsoft Edge 朗讀功能的非公開端點，無正式商用授權，"
            "場域斷網即無法發聲；預設繁體中文女聲"
        ),
        "setup": "",
        "voice_source": VOICE_SOURCE_EDGE,
    },
    "googletts": {
        "label": "Google Cloud TTS (Paid API)",
        "module": "requests",
        "description": (
            "雲端商用 API：Google Cloud Text-to-Speech，支援台灣華語與美式英語，"
            "建議於伺服器端設定 Service Account JSON（NOVA_GOOGLE_TTS_CREDENTIALS 或 config/google_tts.env），"
            "亦相容 API 金鑰。用量由 Google Cloud 帳單計費"
        ),
        "setup": "執行 uv run python services/tts/scripts/configure-google-tts.py 設定 Service Account JSON 或 API 金鑰",
        "voice_source": VOICE_SOURCE_GOOGLE,
    },
}


# Every engine a configuration may name; the console lists only voice_catalog.TTS_ENGINES.
ENGINES = voice_catalog.CONFIGURABLE_TTS_ENGINES
# Engines that speak en-US as well as zh-TW.
ENGLISH_ENGINES = voice_catalog.ENGLISH_TTS_ENGINES
# The Edge voices a conversation may switch to, for zh-TW and for en-US.
EDGE_CHINESE_VOICES = voice_catalog.EDGE_TTS_ZH_TW_VOICES
EDGE_ENGLISH_VOICES = voice_catalog.EDGE_TTS_EN_US_VOICES
# The Google Cloud TTS voices a profile starts with.
DEFAULT_GOOGLE_VOICE = voice_catalog.DEFAULT_GOOGLE_VOICE
DEFAULT_GOOGLE_EN_US_VOICE = voice_catalog.DEFAULT_GOOGLE_EN_US_VOICE


def migrate_config(section: dict[str, Any]) -> dict[str, Any]:
    """Return a saved ``tts`` section without the fields of removed engines."""
    return {key: value for key, value in section.items() if key not in REMOVED_TTS_FIELDS}


def migrate_voice_sources(tts: Any, *, where: str) -> bool:
    """Apply the settings-request rules to a loaded ``tts`` section (see migrate_tts_config)."""
    return migrate_tts_config(tts, where=where)


def migrate_profile_voice(values: dict, *, where: str) -> bool:
    """``migrate_voice_sources`` for a role profile's saved ``tts`` mapping; mutates it."""
    return voice_catalog.migrate_tts_values(values, where=where)


def check_voice(engine: str, ref_file: Any) -> str:
    """``ref_file`` of a ``tts`` section, normalized: a voice name (format only)."""
    return voice_catalog.check_reference(engine, ref_file)


def is_edge_voice_for_locale(voice_name: object, locale: str) -> bool:
    """Check the ID shape of a retained voice in this locale (the live list may change)."""
    try:
        voice = check_voice("edgetts", voice_name)
    except ValueError:
        return False
    prefix = f"{locale}-"
    return voice.startswith(prefix) and len(voice) > len(prefix) + len("Neural") and voice.endswith("Neural")


def removed_engine_notice() -> str:
    """Why saved settings that named a removed engine now use Edge TTS (console text)."""
    return voice_catalog.removed_engine_notice()


def clear_removed_engine_notice() -> None:
    """The administrator has chosen voices again."""
    voice_catalog.clear_removed_engine_notice()


def voice(tts: Any) -> TtsVoice:
    """The voice a ``tts`` section (``TTSConfig``) speaks with."""
    return TtsVoice(
        engine=str(tts.type).strip().lower(),  # type: ignore[arg-type]  # validated by TtsVoice
        voice=str(tts.ref_file or "").strip(),
        speaking_rate=clamp_google_speaking_rate(getattr(tts, "speaking_rate", 1.0)),
        edge_persistent_worker=bool(tts.edge_persistent_worker),
        edge_prefetch=bool(tts.edge_prefetch),
        edge_connection_reuse=bool(tts.edge_connection_reuse),
    )


def clamp_google_speaking_rate(value: object) -> float:
    """Clamp Google Cloud TTS speakingRate to [0.25, 4.0]."""
    return google_engine.clamp_speaking_rate(value)


GOOGLE_LOCALE_VOICE_PREFIXES: dict[str, str] = {
    "zh-TW": "cmn-TW-",
    "en-US": "en-US-",
}
GOOGLE_LOCALE_DEFAULT_VOICES: dict[str, str] = {
    "zh-TW": DEFAULT_GOOGLE_VOICE,
    "en-US": DEFAULT_GOOGLE_EN_US_VOICE,
}


def is_usable_google_voice(voice_name: str) -> bool:
    """Return whether voice_name is a valid Google Cloud TTS voice ID."""
    return google_engine.is_usable_google_voice(voice_name)


def is_google_voice_for_locale(voice_name: object, locale: str) -> bool:
    """Return whether voice_name is a usable Google Cloud TTS voice ID for locale."""
    prefix = GOOGLE_LOCALE_VOICE_PREFIXES.get(locale)
    if prefix is None:
        return False
    name = str(voice_name or "").strip()
    return is_usable_google_voice(name) and name.startswith(prefix)


def is_google_zh_tw_voice(voice_name: object) -> bool:
    """Return whether voice_name is a usable Google Cloud TTS zh-TW voice ID."""
    return is_google_voice_for_locale(voice_name, "zh-TW")


def is_google_en_us_voice(voice_name: object) -> bool:
    """Return whether voice_name is a usable Google Cloud TTS en-US voice ID."""
    return is_google_voice_for_locale(voice_name, "en-US")


def resolve_google_voice_for_locale(
    *candidates: object,
    locale: str,
    default: str | None = None,
) -> str:
    """Return the first usable Google Cloud TTS voice in candidates matching locale."""
    for candidate in candidates:
        name = str(candidate or "").strip()
        if is_google_voice_for_locale(name, locale):
            return name
    if default is not None:
        return default
    return GOOGLE_LOCALE_DEFAULT_VOICES.get(locale, DEFAULT_GOOGLE_VOICE)


def resolve_google_bilingual_voices(
    *,
    zh_tw: tuple[object, ...] = (),
    en_us: tuple[object, ...] = (),
    default_zh_tw: str | None = None,
    default_en_us: str | None = None,
) -> tuple[str, str]:
    """Resolve (voice_zh_tw, voice_en_us) from ordered candidates with locale defaults."""
    return (
        resolve_google_voice_for_locale(*zh_tw, locale="zh-TW", default=default_zh_tw),
        resolve_google_voice_for_locale(*en_us, locale="en-US", default=default_en_us),
    )


def google_credentials_status(*, project_root: Path | None = None) -> dict[str, Any]:
    """Return server-side Google Cloud TTS credentials readiness without leaking secrets."""
    return google_auth.credentials_status(project_root=project_root)


def list_google_voices(refresh: bool = False) -> dict[str, Any]:
    """Return bilingual Google Cloud TTS voices with their model tier."""
    return google_engine.list_google_voices(refresh=refresh)


def clear_google_voices_cache() -> None:
    """Clear the cached Google Cloud TTS voice catalog."""
    google_engine.clear_google_voices_cache()


def google_voice_tier(voice_name: str) -> str:
    """Return the model tier of a Google Cloud TTS voice name, or "unknown"."""
    return voice_catalog.classify_google_voice_tier(voice_name)


def engine_settings(config: Any) -> TtsEngineSettings:
    """What every voice of the process shares, from ``audio`` and ``pronunciations``."""
    return TtsEngineSettings(
        frames_per_second=int(config.audio.fps),
        pronunciations=tuple(PronunciationRule(**rule) for rule in getattr(config, "pronunciations", ())),
    )


MAX_PRONUNCIATIONS = 200
MAX_PRONUNCIATION_CHARS = 50


def validate_pronunciations(rules: Any) -> list[dict[str, str]]:
    """The ``pronunciations`` section, trimmed; ``ValueError`` text is for the administrator."""
    if not isinstance(rules, list):
        raise ValueError("發音替換格式不正確")
    if len(rules) > MAX_PRONUNCIATIONS:
        raise ValueError(f"發音替換最多 {MAX_PRONUNCIATIONS} 筆")
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for rule in rules:
        if not isinstance(rule, dict) or not all(isinstance(rule.get(key), str) for key in ("source", "spoken")):
            raise ValueError("發音替換格式不正確")
        source, spoken = rule["source"].strip(), rule["spoken"].strip()
        try:
            (source + spoken).encode("utf-8")
        except UnicodeEncodeError:
            # A lone surrogate survives YAML but not the contract, so it would stop the next start.
            raise ValueError("發音替換格式不正確") from None
        # A replacement with nothing to say would leave its fragment without audio.
        if not all(any(char.isalnum() for char in value) for value in (source, spoken)):
            raise ValueError("發音替換的原文與替代寫法都要填寫可唸的文字")
        if max(len(source), len(spoken)) > MAX_PRONUNCIATION_CHARS:
            raise ValueError(f"發音替換每欄最多 {MAX_PRONUNCIATION_CHARS} 字")
        if source == spoken:
            raise ValueError(f"發音替換的原文與替代寫法不能相同：{source}")
        if source.lower() in seen:
            raise ValueError(f"發音替換的原文重複：{source}")
        seen.add(source.lower())
        result.append({"source": source, "spoken": spoken})
    return result
