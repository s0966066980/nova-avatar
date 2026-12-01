# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
# The configuration dataclasses below were moved here from core/nova_core/config/schema.py,
# which is derived from Kedreamix/Linly-Talker-Stream (Apache-2.0) and modified by
# HongXian0903, 2026. See LICENSE and NOTICE.

"""The TTS layer's rules for its configuration sections, for the core.

The layer owns the ``tts`` and ``matcha`` sections and the ``tts`` part of
every role profile. ``migrate_config`` cleans a saved ``tts`` section before it
is built, ``validate_config`` checks the built ``matcha`` section, and
``migrate_voice_sources`` / ``migrate_profile_voice`` bring saved voices under the
current engines (a removed engine becomes Edge TTS) once a configuration file or
role library is loaded. ``voice`` and ``engine_settings`` turn the sections into the
contract's DTOs.

The checks here name voice-model IDs, so some of them read the layer's catalog
on disk. Refusals are ``ValueError`` whose text is shown to the administrator.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from nova_contracts.tts import TtsEngineSettings, TtsVoice
from nova_tts import google_auth, google_quota, voice_catalog
from nova_tts.engines import google as google_engine
from nova_tts.google_auth import GoogleAuthError
from nova_tts.google_quota import GoogleTTSQuotaExceededError
from nova_tts.training.asr import WHISPER_MODELS
from nova_tts.voice_catalog import REMOVED_TTS_FIELDS, migrate_tts_config


@dataclass
class TTSConfig:
    voice_en_us: str = "en-US-JennyNeural"
    """TTS 配置"""
    type: str = "edgetts"  # edgetts | matcha | googletts
    # Edge 聲線名稱、Google Cloud 聲線名稱，或 Matcha 的聲線模型 ID（models/tts/<id>）
    ref_file: str = "zh-TW-HsiaoChenNeural"
    speaking_rate: float = 1.0
    edge_persistent_worker: bool = True
    edge_prefetch: bool = True
    edge_connection_reuse: bool = True


@dataclass
class MatchaConfig:
    """Matcha-TTS 的伺服器設定，所有數位人設定檔共用（不屬於任何設定檔）"""
    num_threads: int = 4  # sherpa-onnx 在 CPU 上合成的執行緒數
    training_min_free_vram_gb: float = 8.0  # 聲線訓練：剩餘顯存低於此值（GB）時拒絕開始
    training_whisper_model: str = "small"  # 訓練前逐字稿比對用的 faster-whisper 大小（在 CPU 執行）


# What each engine speaks with, which the console uses to show the right voice picker:
# an Edge voice name, a Google Cloud voice name, or one of the installed voice models (Matcha).
# A new engine declares its kind here.
VOICE_SOURCE_EDGE = "edge_voice"
VOICE_SOURCE_MODEL = "voice_model"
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
    "matcha": {
        "label": "Matcha-TTS (Research / Non-commercial)",
        "module": "sherpa_onnx",
        "description": (
            "僅限非商用：本機 CPU 合成（sherpa-onnx），一個聲線模型同時說台灣華語與英文，"
            "各聲線模型另有使用限制標示"
        ),
        "setup": "把聲線模型（含 voice.json 使用限制標示）手動複製到 models/tts/<聲線模型 ID>/",
        "voice_source": VOICE_SOURCE_MODEL,
    },
    "googletts": {
        "label": "Google Cloud TTS (Paid API)",
        "module": "requests",
        "description": (
            "雲端商用 API：Google Cloud Text-to-Speech，支援台灣華語與美式英語，"
            "建議於伺服器端設定 Service Account JSON（NOVA_GOOGLE_TTS_CREDENTIALS 或 config/google_tts.env），"
            "亦相容 API 金鑰，並內建本機免費額度護欄"
        ),
        "setup": "執行 uv run python services/tts/scripts/configure-google-tts.py 設定 Service Account JSON 或 API 金鑰",
        "voice_source": VOICE_SOURCE_GOOGLE,
    },
}


# sherpa-onnx CPU threads for Matcha-TTS; more than the cores only adds contention.
MAX_MATCHA_THREADS = 64
MAX_TRAINING_VRAM_GB = 1024

# Every engine a configuration may name; the console lists only voice_catalog.TTS_ENGINES.
ENGINES = voice_catalog.CONFIGURABLE_TTS_ENGINES
# Engines whose ``ref_file`` is a voice-model ID.
VOICE_MODEL_ENGINES = voice_catalog.VOICE_MODEL_ENGINES
# Engines that speak en-US as well as zh-TW.
ENGLISH_ENGINES = voice_catalog.ENGLISH_TTS_ENGINES
# The Edge voices a conversation may switch to, for zh-TW and for en-US.
EDGE_CHINESE_VOICES = voice_catalog.EDGE_TTS_ZH_TW_VOICES
EDGE_ENGLISH_VOICES = voice_catalog.EDGE_TTS_EN_US_VOICES
# The Google Cloud TTS voices offered in the profile voice picker.
GOOGLE_CHINESE_VOICES = voice_catalog.GOOGLE_TTS_ZH_TW_VOICES
GOOGLE_ENGLISH_VOICES = voice_catalog.GOOGLE_TTS_EN_US_VOICES
DEFAULT_GOOGLE_VOICE = voice_catalog.DEFAULT_GOOGLE_VOICE
DEFAULT_GOOGLE_EN_US_VOICE = voice_catalog.DEFAULT_GOOGLE_EN_US_VOICE


def migrate_config(section: dict[str, Any]) -> dict[str, Any]:
    """Return a saved ``tts`` section without the fields of removed engines."""
    return {key: value for key, value in section.items() if key not in REMOVED_TTS_FIELDS}


def validate_config(matcha: Any) -> None:
    """Raise ValueError when the ``matcha`` section breaks a limit."""
    threads = matcha.num_threads
    if type(threads) is not int or not 1 <= threads <= MAX_MATCHA_THREADS:
        raise ValueError(f"matcha.num_threads 必須是 1–{MAX_MATCHA_THREADS} 的整數：{threads!r}")
    vram = matcha.training_min_free_vram_gb
    if type(vram) not in (int, float) or not 0 < vram <= MAX_TRAINING_VRAM_GB:
        raise ValueError(f"matcha.training_min_free_vram_gb 必須是 0–{MAX_TRAINING_VRAM_GB} GB 的數字：{vram!r}")
    if matcha.training_whisper_model not in WHISPER_MODELS:
        raise ValueError(
            f"matcha.training_whisper_model 必須是 {', '.join(WHISPER_MODELS)} 之一："
            f"{matcha.training_whisper_model!r}"
        )


def migrate_voice_sources(tts: Any, *, where: str) -> bool:
    """Apply the settings-request rules to a loaded ``tts`` section (see migrate_tts_config)."""
    return migrate_tts_config(tts, where=where)


def migrate_profile_voice(values: dict, *, where: str) -> bool:
    """``migrate_voice_sources`` for a role profile's saved ``tts`` mapping; mutates it."""
    return voice_catalog.migrate_tts_values(values, where=where)


def check_voice(engine: str, ref_file: Any) -> str:
    """``ref_file`` of a ``tts`` section, normalized: a voice-model ID (format only)
    or an Edge voice name."""
    return voice_catalog.check_reference(engine, ref_file)


def check_voice_model_installed(voice_id: str) -> None:
    """Refuse a voice-model ID that is not installed under ``models/tts`` now."""
    voice_catalog.check_voice_model_installed(voice_id)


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


def google_quota_snapshot(*, now: datetime | None = None) -> dict[str, Any]:
    """Return the current monthly Google Cloud TTS quota snapshot."""
    return google_quota.quota_snapshot(now=now)


def update_google_quota_settings(
    *,
    allow_overage: bool | None = None,
    tier: str | None = None,
    used_offset: int | None = None,
    locked: bool | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Atomically update Google Cloud TTS quota guard settings."""
    return google_quota.update_quota_settings(
        allow_overage=allow_overage,
        tier=tier,
        used_offset=used_offset,
        locked=locked,
        now=now,
    )


def list_google_voices(refresh: bool = False) -> dict[str, Any]:
    """Return bilingual Google Cloud TTS voices annotated with live quota guard status."""
    return google_engine.list_google_voices(refresh=refresh)


def clear_google_voices_cache() -> None:
    """Clear the cached Google Cloud TTS voice catalog."""
    google_engine.clear_google_voices_cache()


def check_google_voice_ready(voice_name: str, *, char_count: int = 0) -> dict[str, Any]:
    """Validate Google Cloud TTS credentials and local quota guard for voice_name."""
    status = google_auth.credentials_status()
    if not status.get("ready"):
        raise GoogleAuthError(
            str(status.get("reason") or "Google Cloud TTS server credentials are not ready.")
        )
    target_voice = str(voice_name or "").strip() or DEFAULT_GOOGLE_VOICE
    return google_quota.check_quota(target_voice, char_count)


def engine_settings(config: Any) -> TtsEngineSettings:
    """What every voice of the process shares, from ``audio`` and ``matcha``."""
    matcha = config.matcha
    return TtsEngineSettings(
        frames_per_second=int(config.audio.fps),
        matcha_threads=int(matcha.num_threads),
        training_min_free_vram_gb=float(matcha.training_min_free_vram_gb),
        training_whisper_model=str(matcha.training_whisper_model),
    )
