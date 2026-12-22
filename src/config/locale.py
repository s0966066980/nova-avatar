# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Canonical 4-locale registry and table-driven helpers for Nova Avatar."""

from __future__ import annotations

from collections.abc import Mapping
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

DEFAULT_MAGPIETTS_VOICE = "Aria"
MAGPIETTS_SPEAKERS: tuple[dict[str, str], ...] = (
    {"id": "Aria", "name": "Aria", "label": "Aria（女聲 · 多語）", "gender": "female"},
    {"id": "Sofia", "name": "Sofia", "label": "Sofia（女聲 · 多語）", "gender": "female"},
    {"id": "Jason", "name": "Jason", "label": "Jason（男聲 · 多語）", "gender": "male"},
    {"id": "John", "name": "John", "label": "John（男聲 · 多語）", "gender": "male"},
    {"id": "Leo", "name": "Leo", "label": "Leo（男聲 · 多語）", "gender": "male"},
)
MAGPIETTS_VOICES_BY_LOCALE: dict[str, tuple[dict[str, str], ...]] = {
    locale: tuple({**speaker, "locale": locale} for speaker in MAGPIETTS_SPEAKERS)
    for locale in SUPPORTED_LOCALES
}
MAGPIETTS_VOICES: tuple[dict[str, str], ...] = tuple(dict(speaker) for speaker in MAGPIETTS_SPEAKERS)
MAGPIETTS_VOICE_IDS: frozenset[str] = frozenset(speaker["id"] for speaker in MAGPIETTS_SPEAKERS)
_MAGPIETTS_CANONICAL_BY_CASEFOLD: dict[str, str] = {
    speaker["id"].lower(): speaker["id"] for speaker in MAGPIETTS_SPEAKERS
}


def canonical_magpietts_voice(value: object) -> str | None:
    """Return canonical MagpieTTS built-in speaker name, or None if unrecognized."""
    cleaned = str(value or "").strip().lower()
    if not cleaned:
        return None
    return _MAGPIETTS_CANONICAL_BY_CASEFOLD.get(cleaned)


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
    "zh-TW": "請選擇使用語言",
    "en-US": "Please choose your language.",
    "ja-JP": "言語を選択してください。",
    "ko-KR": "언어를 선택해 주세요.",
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


FOUR_LOCALE_MAIN_TTS_ENGINES: tuple[str, ...] = (
    "edgetts",
    "googletts",
    "melotts",
    "chatterbox",
    "magpietts",
)

TTS_OVERRIDE_ALLOWED_LOCALES: dict[tuple[str, str], frozenset[str]] = {
    ("edgetts", ""): frozenset(SUPPORTED_LOCALES),
    ("googletts", ""): frozenset(SUPPORTED_LOCALES),
    ("melotts", ""): frozenset(SUPPORTED_LOCALES),
    ("chatterbox", ""): frozenset(SUPPORTED_LOCALES),
    ("chatterbox", "multilingual"): frozenset(SUPPORTED_LOCALES),
    ("chatterbox", "turbo"): frozenset({"en-US"}),
    ("magpietts", ""): frozenset(SUPPORTED_LOCALES),
}


def validate_tts_locale_overrides(
    main_engine: object,
    overrides: object,
    *,
    main_variant: object = "",
) -> dict[str, dict[str, str]]:
    """Validate main TTS engine and per-locale override compatibility rules."""
    engine = str(main_engine or "").strip().lower()
    variant = str(main_variant or "").strip().lower()
    if engine not in FOUR_LOCALE_MAIN_TTS_ENGINES:
        raise ValueError(
            f"主 TTS 引擎僅支援四語系引擎 {FOUR_LOCALE_MAIN_TTS_ENGINES}，不可使用 {main_engine!r}"
        )
    allowed_main_locales = TTS_OVERRIDE_ALLOWED_LOCALES.get((engine, variant))
    if allowed_main_locales != frozenset(SUPPORTED_LOCALES):
        raise ValueError(
            f"主 TTS 引擎組合 ({engine!r}, {variant!r}) 不支援全部四個舞台語系"
        )

    if overrides is None or overrides == {}:
        return {}
    if not isinstance(overrides, Mapping):
        raise ValueError("語系語音覆寫設定須為字典")

    normalized: dict[str, dict[str, str]] = {}
    for raw_locale, raw_entry in overrides.items():
        locale = validate_locale(raw_locale)
        if raw_entry is None:
            continue
        if not isinstance(raw_entry, Mapping):
            raise ValueError(f"語系 {locale} 的覆寫設定須為字典")
        if not raw_entry:
            continue

        ov_engine = str(raw_entry.get("type") or "").strip().lower()
        ov_variant = str(raw_entry.get("variant") or "").strip().lower()
        if not ov_engine:
            if ov_variant or any(
                v is not None and str(v).strip() for v in raw_entry.values()
            ):
                raise ValueError(f"語系 {locale} 的覆寫設定缺少引擎 type")
            continue

        allowed_locales = TTS_OVERRIDE_ALLOWED_LOCALES.get((ov_engine, ov_variant))
        if allowed_locales is None:
            raise ValueError(
                f"不支援的語系覆寫引擎或變體: ({ov_engine!r}, {ov_variant!r})"
            )
        if locale not in allowed_locales:
            raise ValueError(
                f"引擎 ({ov_engine}, {ov_variant or 'default'}) 僅支援 {sorted(allowed_locales)}，不可覆寫 {locale}"
            )

        entry: dict[str, str] = {"type": ov_engine}
        if ov_variant:
            entry["variant"] = ov_variant
        for extra_key in ("ref_file", "voice"):
            extra_val = raw_entry.get(extra_key)
            if extra_val is not None and str(extra_val).strip():
                entry[extra_key] = str(extra_val).strip()
        normalized[locale] = entry

    return normalized


@dataclass(frozen=True)
class EffectiveTTSSpec:
    """Resolved TTS engine, variant, and voice reference for one stage locale."""

    locale: str
    type: str
    variant: str = ""
    overridden: bool = False
    ref_file: str = ""
    has_explicit_ref: bool = False

    @property
    def signature(self) -> tuple[str, str]:
        """Return the cache key for lazy child engine instantiation."""
        return (self.type, self.variant)


def resolve_effective_tts_for_locale(
    config: object,
    locale: object = None,
    *,
    main_engine: str | None = None,
) -> EffectiveTTSSpec:
    """Resolve the effective TTS engine and variant for a target stage locale."""
    tts_cfg = getattr(config, "tts", None)
    conv_cfg = getattr(config, "conversation", None)
    conv_locale = normalize_locale(getattr(conv_cfg, "locale", None))
    target_locale = (
        normalize_locale(locale, default=conv_locale)
        if isinstance(locale, str) and locale.strip()
        else conv_locale
    )

    resolved_main = str(
        main_engine if main_engine is not None else getattr(tts_cfg, "type", "edgetts") or "edgetts"
    ).strip().lower()
    main_variant = str(getattr(tts_cfg, "variant", "") or "").strip().lower()
    raw_overrides = getattr(tts_cfg, "locale_overrides", None) or {}
    normalized_overrides = validate_tts_locale_overrides(
        resolved_main,
        raw_overrides,
        main_variant=main_variant,
    )

    voice_field = voice_field_for_locale(target_locale)
    default_ref = str(
        getattr(conv_cfg, voice_field, "") or getattr(tts_cfg, "ref_file", "") or ""
    ).strip()

    override_entry = normalized_overrides.get(target_locale)
    if override_entry is not None:
        explicit_ref = str(
            override_entry.get("ref_file") or override_entry.get("voice") or ""
        ).strip()
        return EffectiveTTSSpec(
            locale=target_locale,
            type=override_entry["type"],
            variant=override_entry.get("variant", ""),
            overridden=True,
            ref_file=explicit_ref or default_ref,
            has_explicit_ref=bool(explicit_ref),
        )

    return EffectiveTTSSpec(
        locale=target_locale,
        type=resolved_main,
        variant=main_variant,
        overridden=False,
        ref_file=default_ref,
        has_explicit_ref=False,
    )
