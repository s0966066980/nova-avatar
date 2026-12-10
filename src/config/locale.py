# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Canonical 4-locale registry and table-driven helpers for Nova Avatar."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LocaleSpec:
    """Metadata and voice/STT defaults for one supported stage locale."""

    code: str
    label: str
    zh_label: str
    whisper_language: str
    voice_field: str
    edge_prefix: str
    google_prefix: str
    google_language_code: str
    default_edge_voice: str
    default_google_voice: str
    default_melotts_voice: str
    prewarm_text: str
    preview_text: str


DEFAULT_LOCALE = "zh-TW"

LOCALE_SPECS: tuple[LocaleSpec, ...] = (
    LocaleSpec(
        code="zh-TW",
        label="繁體中文",
        zh_label="台灣華語",
        whisper_language="zh",
        voice_field="voice_zh_tw",
        edge_prefix="zh-TW-",
        google_prefix="cmn-TW-",
        google_language_code="cmn-TW",
        default_edge_voice="zh-TW-HsiaoChenNeural",
        default_google_voice="cmn-TW-Standard-A",
        default_melotts_voice="ZH",
        prewarm_text="語音連線準備完成。",
        preview_text="語音設定完成",
    ),
    LocaleSpec(
        code="en-US",
        label="English",
        zh_label="美式英語",
        whisper_language="en",
        voice_field="voice_en_us",
        edge_prefix="en-US-",
        google_prefix="en-US-",
        google_language_code="en-US",
        default_edge_voice="en-US-JennyNeural",
        default_google_voice="en-US-Standard-C",
        default_melotts_voice="EN-US",
        prewarm_text="Speech connection is ready.",
        preview_text="Voice configuration complete",
    ),
    LocaleSpec(
        code="ja-JP",
        label="日本語",
        zh_label="日語",
        whisper_language="ja",
        voice_field="voice_ja_jp",
        edge_prefix="ja-JP-",
        google_prefix="ja-JP-",
        google_language_code="ja-JP",
        default_edge_voice="ja-JP-NanamiNeural",
        default_google_voice="ja-JP-Standard-A",
        default_melotts_voice="JP",
        prewarm_text="音声接続の準備が整いました。",
        preview_text="音声設定が完了しました",
    ),
    LocaleSpec(
        code="ko-KR",
        label="한국어",
        zh_label="韓語",
        whisper_language="ko",
        voice_field="voice_ko_kr",
        edge_prefix="ko-KR-",
        google_prefix="ko-KR-",
        google_language_code="ko-KR",
        default_edge_voice="ko-KR-SunHiNeural",
        default_google_voice="ko-KR-Standard-A",
        default_melotts_voice="KR",
        prewarm_text="음성 연결이 준비되었습니다.",
        preview_text="음성 설정이 완료되었습니다",
    ),
)

SUPPORTED_LOCALES: tuple[str, ...] = tuple(spec.code for spec in LOCALE_SPECS)
LOCALE_REGISTRY: dict[str, LocaleSpec] = {spec.code: spec for spec in LOCALE_SPECS}
_LOCALE_BY_CASEFOLD: dict[str, str] = {spec.code.lower(): spec.code for spec in LOCALE_SPECS}
VOICE_FIELDS: tuple[str, ...] = tuple(spec.voice_field for spec in LOCALE_SPECS)

EDGE_TTS_VOICES_BY_LOCALE: dict[str, tuple[dict[str, str], ...]] = {
    "zh-TW": (
        {"id": "zh-TW-HsiaoChenNeural", "name": "HsiaoChen", "label": "曉臻 HsiaoChen（女聲）", "gender": "female", "locale": "zh-TW"},
        {"id": "zh-TW-HsiaoYuNeural", "name": "HsiaoYu", "label": "曉雨 HsiaoYu（女聲）", "gender": "female", "locale": "zh-TW"},
        {"id": "zh-TW-YunJheNeural", "name": "YunJhe", "label": "雲哲 YunJhe（男聲）", "gender": "male", "locale": "zh-TW"},
    ),
    "en-US": (
        {"id": "en-US-JennyNeural", "name": "Jenny", "label": "Jenny（美式女聲）", "gender": "female", "locale": "en-US"},
        {"id": "en-US-AriaNeural", "name": "Aria", "label": "Aria（美式女聲）", "gender": "female", "locale": "en-US"},
        {"id": "en-US-GuyNeural", "name": "Guy", "label": "Guy（美式男聲）", "gender": "male", "locale": "en-US"},
    ),
    "ja-JP": (
        {"id": "ja-JP-NanamiNeural", "name": "Nanami", "label": "Nanami（日語女聲）", "gender": "female", "locale": "ja-JP"},
        {"id": "ja-JP-KeitaNeural", "name": "Keita", "label": "Keita（日語男聲）", "gender": "male", "locale": "ja-JP"},
    ),
    "ko-KR": (
        {"id": "ko-KR-SunHiNeural", "name": "SunHi", "label": "SunHi（韓語女聲）", "gender": "female", "locale": "ko-KR"},
        {"id": "ko-KR-InJoonNeural", "name": "InJoon", "label": "InJoon（韓語男聲）", "gender": "male", "locale": "ko-KR"},
        {"id": "ko-KR-HyunsuMultilingualNeural", "name": "HyunsuMultilingual", "label": "Hyunsu（韓語多語男聲）", "gender": "male", "locale": "ko-KR"},
    ),
}
EDGE_TTS_VOICES: tuple[dict[str, str], ...] = tuple(
    voice for locale in SUPPORTED_LOCALES for voice in EDGE_TTS_VOICES_BY_LOCALE[locale]
)
EDGE_TTS_VOICE_IDS_BY_LOCALE: dict[str, frozenset[str]] = {
    locale: frozenset(voice["id"] for voice in items)
    for locale, items in EDGE_TTS_VOICES_BY_LOCALE.items()
}
EDGE_TTS_VOICE_IDS: frozenset[str] = frozenset().union(*EDGE_TTS_VOICE_IDS_BY_LOCALE.values())

MELOTTS_VOICES_BY_LOCALE: dict[str, tuple[dict[str, str], ...]] = {
    "zh-TW": (
        {"id": "ZH", "name": "ZH", "label": "MeloTTS 中文（ZH）", "gender": "female", "locale": "zh-TW"},
    ),
    "en-US": (
        {"id": "EN-US", "name": "EN-US", "label": "MeloTTS 美式英語（EN-US）", "gender": "female", "locale": "en-US"},
        {"id": "EN-BR", "name": "EN-BR", "label": "MeloTTS 英式英語（EN-BR）", "gender": "female", "locale": "en-US"},
        {"id": "EN-AU", "name": "EN-AU", "label": "MeloTTS 澳式英語（EN-AU）", "gender": "female", "locale": "en-US"},
        {"id": "EN-Default", "name": "EN-Default", "label": "MeloTTS 預設英語（EN-Default）", "gender": "female", "locale": "en-US"},
    ),
    "ja-JP": (
        {"id": "JP", "name": "JP", "label": "MeloTTS 日語（JP）", "gender": "female", "locale": "ja-JP"},
    ),
    "ko-KR": (
        {"id": "KR", "name": "KR", "label": "MeloTTS 韓語（KR）", "gender": "female", "locale": "ko-KR"},
    ),
}
MELOTTS_VOICES: tuple[dict[str, str], ...] = tuple(
    voice for locale in SUPPORTED_LOCALES for voice in MELOTTS_VOICES_BY_LOCALE[locale]
)
MELOTTS_VOICE_IDS_BY_LOCALE: dict[str, frozenset[str]] = {
    locale: frozenset(voice["id"] for voice in items)
    for locale, items in MELOTTS_VOICES_BY_LOCALE.items()
}
MELOTTS_VOICE_IDS: frozenset[str] = frozenset().union(*MELOTTS_VOICE_IDS_BY_LOCALE.values())
_MELOTTS_LOCALE_BY_VOICE: dict[str, str] = {
    voice["id"]: locale
    for locale, items in MELOTTS_VOICES_BY_LOCALE.items()
    for voice in items
}


def is_supported_locale(value: object) -> bool:
    """Return True if value matches one of SUPPORTED_LOCALES (case/underscore tolerant)."""
    if not isinstance(value, str):
        return False
    cleaned = value.strip().replace("_", "-").lower()
    return cleaned in _LOCALE_BY_CASEFOLD


def normalize_locale(value: object, *, default: str = DEFAULT_LOCALE) -> str:
    """Normalize a locale string to its canonical code, or return default."""
    if isinstance(value, str):
        cleaned = value.strip().replace("_", "-").lower()
        if cleaned in _LOCALE_BY_CASEFOLD:
            return _LOCALE_BY_CASEFOLD[cleaned]
    return default


def validate_locale(value: object) -> str:
    """Validate and normalize a locale string, raising ValueError if unsupported."""
    if isinstance(value, str):
        cleaned = value.strip().replace("_", "-").lower()
        if cleaned in _LOCALE_BY_CASEFOLD:
            return _LOCALE_BY_CASEFOLD[cleaned]
    raise ValueError("不支援的語系")


def get_locale_spec(locale: object) -> LocaleSpec:
    """Return the LocaleSpec for a supported locale (or raise ValueError)."""
    return LOCALE_REGISTRY[validate_locale(locale)]


def voice_field_for_locale(locale: object) -> str:
    """Return the ConversationConfig voice field name for a locale."""
    return LOCALE_REGISTRY[normalize_locale(locale)].voice_field


def whisper_language_for_locale(locale: object) -> str:
    """Return the faster-whisper language code for a locale."""
    return LOCALE_REGISTRY[normalize_locale(locale)].whisper_language


def _locale_for_voice_prefix(voice_name: object, prefix_attr: str) -> str | None:
    name = str(voice_name or "").strip()
    for spec in LOCALE_SPECS:
        if name.startswith(getattr(spec, prefix_attr)):
            return spec.code
    return None


PROXIMITY_INITIAL_GREETINGS_BY_LOCALE: dict[str, str] = {
    "zh-TW": "您好，歡迎蒞臨！請選擇您慣用的語言。",
    "en-US": "Hello, welcome! Please choose your preferred language.",
    "ja-JP": "いらっしゃいませ。ご希望の言語をお選びください。",
    "ko-KR": "안녕하세요, 환영합니다. 원하시는 언어를 선택해 주세요.",
}


PROXIMITY_GREETINGS_BY_LOCALE: dict[str, str] = {
    "zh-TW": "您好，歡迎蒞臨，請問有什麼可以協助您的嗎？",
    "en-US": "Hello, welcome! How can I help you today?",
    "ja-JP": "いらっしゃいませ。何かお手伝いできることはありますか？",
    "ko-KR": "안녕하세요, 환영합니다. 무엇을 도와드릴까요?",
}


def locale_for_google_voice(voice_name: object) -> str | None:
    """Infer canonical locale from a Google Cloud TTS voice name prefix."""
    return _locale_for_voice_prefix(voice_name, "google_prefix")


def locale_for_edge_voice(voice_name: object) -> str | None:
    """Infer canonical locale from an Edge TTS voice name prefix."""
    return _locale_for_voice_prefix(voice_name, "edge_prefix")


def locale_for_melotts_voice(voice_name: object) -> str | None:
    """Infer canonical locale from a MeloTTS voice/speaker identifier."""
    return _MELOTTS_LOCALE_BY_VOICE.get(str(voice_name or "").strip())


def prewarm_text_for_voice(voice_name: object) -> str:
    """Return a short locale-appropriate prewarm phrase for an Edge/Google/MeloTTS voice."""
    name = str(voice_name or "").strip()
    melo_locale = locale_for_melotts_voice(name)
    if melo_locale is not None:
        return LOCALE_REGISTRY[melo_locale].prewarm_text
    for spec in LOCALE_SPECS:
        if name.startswith(spec.edge_prefix) or name.startswith(spec.google_prefix):
            return spec.prewarm_text
    if name.startswith("zh-"):
        return LOCALE_REGISTRY["zh-TW"].prewarm_text
    return LOCALE_REGISTRY["en-US"].prewarm_text


def preview_text_for_voice(voice_name: object) -> str:
    """Return a short locale-appropriate preview phrase for a voice."""
    name = str(voice_name or "").strip()
    melo_locale = locale_for_melotts_voice(name)
    if melo_locale is not None:
        return LOCALE_REGISTRY[melo_locale].preview_text
    for spec in LOCALE_SPECS:
        if name.startswith(spec.edge_prefix) or name.startswith(spec.google_prefix):
            return spec.preview_text
    return LOCALE_REGISTRY["zh-TW"].preview_text


def supported_locales_payload() -> list[dict[str, str]]:
    """Return UI/API metadata list for all supported stage locales."""
    return [
        {
            "code": spec.code,
            "label": spec.label,
            "zh_label": spec.zh_label,
            "whisper_language": spec.whisper_language,
            "voice_field": spec.voice_field,
            "default_edge_voice": spec.default_edge_voice,
            "default_google_voice": spec.default_google_voice,
            "default_melotts_voice": spec.default_melotts_voice,
        }
        for spec in LOCALE_SPECS
    ]
