# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""ASR/STT (Whisper), Silero VAD, and TTS settings."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict

from src.asr.factory import activate_asr_engine, create_asr_engine
from src.config.locale import (
    DEFAULT_MAGPIETTS_VOICE,
    EDGE_TTS_VOICES,
    EDGE_TTS_VOICES_BY_LOCALE,
    EDGE_TTS_VOICE_IDS,
    EDGE_TTS_VOICE_IDS_BY_LOCALE,
    FOUR_LOCALE_MAIN_TTS_ENGINES,
    LOCALE_REGISTRY,
    LOCALE_SPECS,
    MAGPIETTS_VOICES,
    MAGPIETTS_VOICES_BY_LOCALE,
    MELOTTS_VOICES,
    MELOTTS_VOICES_BY_LOCALE,
    MELOTTS_VOICE_IDS,
    MELOTTS_VOICE_IDS_BY_LOCALE,
    SUPPORTED_LOCALES,
    VOICE_FIELDS,
    canonical_magpietts_voice,
    locale_for_edge_voice,
    locale_for_google_voice,
    locale_for_melotts_voice,
    normalize_locale,
    resolve_effective_tts_for_locale,
    supported_locales_payload,
    validate_tts_locale_overrides,
)
from src.server.settings.common import (
    SettingsError,
    persist_overrides,
    register_dep,
    resolve_dep,
)
from src.server.settings.tts_preview import (
    _google_credentials_hint,
    _parse_google_speaking_rate,
    _pick_preview_voice,
    _preview_tts,
    _resolve_edge_voice_default,
    _resolve_google_tts_settings,
    _resolve_google_voice_default,
    _resolve_magpietts_voice_default,
    _resolve_melotts_voice_default,
    _resolve_neural_voice_default,
    _validate_google_voice_choice,
)
from src.server.settings.vad import (  # noqa: F401
    VAD_ENGINE_META,
    VAD_RANGES,
    _clamp_number,
    _module_installed,
    apply_vad_settings,
    list_vad_engines,
    vad_snapshot,
)
from src.tts import google_auth, voice_store
from src.tts.engines.google import list_google_voices

STT_ENGINE_META = {
    "whisper": {
        "label": "faster-whisper",
        "module": "faster_whisper",
        "install": 'uv pip install "faster-whisper>=1.1"',
        "description": "CTranslate2 Whisper，GPU FP16 / CPU INT8",
    },
}

TTS_ENGINE_META = {
    "edgetts": {
        "label": "Edge TTS",
        "module": "edge_tts",
        "description": "免金鑰雲端語音；預設繁體中文女聲",
        "setup": "",
    },
    "googletts": {
        "label": "Google Cloud TTS",
        "module": "cryptography",
        "description": "Google Cloud 多語雲端語音（中／英／日／韓）",
        "setup": "在伺服器端設定 config/google_tts.env 或環境變數 NOVA_GOOGLE_TTS_CREDENTIALS",
    },
    "melotts": {
        "label": "MeloTTS（本機離線）",
        "module": "melotts_worker",
        "description": "MIT 授權本機離線多語 TTS（中／英／日／韓）；獨立 .venv-melotts",
        "setup": "執行 bash scripts/ops/setup-melotts.sh 安裝獨立 MeloTTS 環境",
    },
    "chatterbox": {
        "label": "Chatterbox TTS（本機離線）",
        "module": "chatterbox_worker",
        "description": "MIT 授權本機離線神經語音；Multilingual 支援四語、Turbo 支援英語低延遲（可選自訂參考聲線）",
        "setup": "執行 bash scripts/ops/setup-neural-tts.sh 安裝獨立 .venv-neural-tts 環境",
        "override_only": False,
        "variants": ["multilingual", "turbo"],
    },
    "magpietts": {
        "label": "NVIDIA MagpieTTS（本機超低延遲）",
        "module": "magpietts_worker",
        "description": "NVIDIA Open Model License 本機串流神經語音（中／英／日／韓，5 位固定跨語系聲線，無自訂聲線複製）",
        "setup": "執行 bash scripts/ops/setup-magpie-tts.sh 編譯 NeMo-Speech.cpp 並下載權重",
        "override_only": False,
    },
}

STT_MODEL_SIZES = ("tiny", "base", "small", "medium", "large-v3", "turbo")
STT_MODELS_BY_ENGINE = {"whisper": STT_MODEL_SIZES}
STT_LANGUAGES = ("zh", "en", "auto")
STT_DEVICES = ("auto", "cpu", "cuda")


def _engine_available(item: Dict[str, Any]) -> bool:
    module_name = item["module"]
    if module_name == "melotts_worker":
        from src.tts.engines.melo import resolve_melotts_python

        return resolve_melotts_python() is not None
    if module_name == "chatterbox_worker":
        from src.tts.engines.chatterbox import resolve_chatterbox_python

        return resolve_chatterbox_python() is not None
    if module_name == "magpietts_worker":
        from src.tts.engines.magpie import resolve_magpietts_runtime

        return resolve_magpietts_runtime() is not None
    return resolve_dep("_module_installed", _module_installed)(module_name)


register_dep("_engine_available", _engine_available)
register_dep("create_asr_engine", create_asr_engine)
register_dep("activate_asr_engine", activate_asr_engine)


def _catalog(meta: Dict[str, Dict[str, Any]]) -> list:
    check_engine = resolve_dep("_engine_available", _engine_available)
    items = []
    for engine_id, item in meta.items():
        deps_ready = check_engine(item)
        available = deps_ready
        message = "" if deps_ready else f"缺少依賴：{item['module']}"
        entry: Dict[str, Any] = {
            "id": engine_id,
            "label": item["label"],
            "description": item.get("description", ""),
            "setup": item.get("setup", ""),
            "available": available,
            "message": message,
            "install": item.get("install", ""),
        }
        if meta is TTS_ENGINE_META:
            entry["override_only"] = bool(item.get("override_only", False))
        if "locales" in item:
            entry["locales"] = list(item["locales"])
        if "variants" in item:
            entry["variants"] = list(item["variants"])
        if engine_id == "googletts":
            cred = google_auth.credentials_status()
            cred_ready = bool(cred.get("ready"))
            entry["credentials_ready"] = cred_ready
            entry["available"] = deps_ready and cred_ready
            if deps_ready and not cred_ready:
                entry["message"] = _google_credentials_hint(cred)
        items.append(entry)
    return items


def _resolve_snapshot_voices(
    config,
    *,
    tts_type: str,
    ref_file: str,
    raw_overrides: dict[str, dict[str, str]],
    custom_voice_ids: set[str],
) -> dict[str, str]:
    conv = getattr(config, "conversation", None)
    voices_by_field: dict[str, str] = {}
    for spec in LOCALE_SPECS:
        ov_entry = raw_overrides.get(spec.code) if isinstance(raw_overrides, dict) else None
        eff_type = (
            str(ov_entry.get("type") or "").strip().lower()
            if isinstance(ov_entry, dict) and ov_entry.get("type")
            else tts_type
        )
        raw_voice = getattr(conv, spec.voice_field, None)
        if eff_type == "chatterbox":
            ov_ref = (
                str(ov_entry.get("ref_file") or ov_entry.get("voice") or "").strip()
                if isinstance(ov_entry, dict)
                else ""
            )
            voices_by_field[spec.voice_field] = _resolve_neural_voice_default(
                ov_ref or raw_voice,
                ref_file,
                custom_voice_ids=custom_voice_ids,
            )
        elif eff_type == "googletts":
            voices_by_field[spec.voice_field] = _resolve_google_voice_default(
                raw_voice, ref_file, locale=spec.code
            )
        elif eff_type == "melotts":
            voices_by_field[spec.voice_field] = _resolve_melotts_voice_default(
                raw_voice, ref_file, locale=spec.code
            )
        elif eff_type == "magpietts":
            voices_by_field[spec.voice_field] = _resolve_magpietts_voice_default(
                raw_voice, ref_file
            )
        else:
            voices_by_field[spec.voice_field] = _resolve_edge_voice_default(
                raw_voice, ref_file, locale=spec.code
            )
    return voices_by_field


def speech_snapshot(config) -> Dict[str, Any]:
    asr = config.asr
    tts = config.tts
    tts_type = str(getattr(tts, "type", "edgetts") or "edgetts").strip().lower()
    variant = str(getattr(tts, "variant", "") or "").strip().lower()
    raw_overrides = deepcopy(getattr(tts, "locale_overrides", None) or {})
    ref_file = str(getattr(tts, "ref_file", "") or "").strip()
    custom_voices = voice_store.list_voices()
    custom_voice_ids = {item["voice_id"] for item in custom_voices}
    voices_by_field = _resolve_snapshot_voices(
        config,
        tts_type=tts_type,
        ref_file=ref_file,
        raw_overrides=raw_overrides,
        custom_voice_ids=custom_voice_ids,
    )
    cred_status = google_auth.credentials_status()
    google_voices = list_google_voices(refresh=False)
    raw_speaking_rate = getattr(tts, "speaking_rate", 1.0)
    speaking_rate = float(1.0 if raw_speaking_rate is None else raw_speaking_rate)
    return {
        "stt": {
            "type": asr.type,
            "model_size": asr.model_size,
            "language": asr.language,
            "device": asr.device,
            "mode": "server",
            "engines": _catalog(STT_ENGINE_META),
            "model_sizes": list(STT_MODEL_SIZES),
            "models_by_engine": {key: list(values) for key, values in STT_MODELS_BY_ENGINE.items()},
            "languages": list(STT_LANGUAGES),
            "devices": list(STT_DEVICES),
        },
        "tts": {
            "type": tts.type,
            "variant": variant,
            "locale_overrides": raw_overrides,
            "custom_voices": custom_voices,
            "mode": getattr(tts, "mode", "auto"),
            "ref_file": tts.ref_file,
            **voices_by_field,
            "ref_text": tts.ref_text or "",
            "tts_server": tts.tts_server,
            "model": tts.model,
            "language": tts.language,
            "speaker": tts.speaker,
            "instruct": tts.instruct,
            "device": tts.device,
            "speaking_rate": speaking_rate,
            "supported_locales": supported_locales_payload(),
            "engines": _catalog(TTS_ENGINE_META),
            "models": [],
            "models_by_engine": {
                "edgetts": [],
                "googletts": [],
                "melotts": [],
                "chatterbox": ["multilingual", "turbo"],
                "magpietts": [],
            },
            "languages": [],
            "speakers": [],
            "edge_voices": [dict(voice) for voice in EDGE_TTS_VOICES],
            "edge_voices_by_locale": {
                locale: [dict(voice) for voice in items]
                for locale, items in EDGE_TTS_VOICES_BY_LOCALE.items()
            },
            "melotts_voices": [dict(voice) for voice in MELOTTS_VOICES],
            "melotts_voices_by_locale": {
                locale: [dict(voice) for voice in items]
                for locale, items in MELOTTS_VOICES_BY_LOCALE.items()
            },
            "magpietts_voices": [dict(voice) for voice in MAGPIETTS_VOICES],
            "magpietts_voices_by_locale": {
                locale: [dict(voice) for voice in items]
                for locale, items in MAGPIETTS_VOICES_BY_LOCALE.items()
            },
            "edge_voices_zh_tw": [dict(voice) for voice in EDGE_TTS_VOICES_BY_LOCALE["zh-TW"]],
            "edge_voices_en_us": [dict(voice) for voice in EDGE_TTS_VOICES_BY_LOCALE["en-US"]],
            "edge_voices_ja_jp": [dict(voice) for voice in EDGE_TTS_VOICES_BY_LOCALE["ja-JP"]],
            "edge_voices_ko_kr": [dict(voice) for voice in EDGE_TTS_VOICES_BY_LOCALE["ko-KR"]],
            "google_credentials_ready": bool(cred_status.get("ready", False)),
            "google_credentials_hint": _google_credentials_hint(cred_status),
            "google_credentials": cred_status,
            "google_voices": {locale: google_voices[locale] for locale in SUPPORTED_LOCALES},
            "google_voices_zh_tw": google_voices["zh-TW"],
            "google_voices_en_us": google_voices["en-US"],
            "google_voices_ja_jp": google_voices["ja-JP"],
            "google_voices_ko_kr": google_voices["ko-KR"],
            "google_voices_source": google_voices["source"],
            "devices": list(STT_DEVICES),
        },
    }


def _require_no_sessions(session_count: int) -> None:
    if session_count:
        raise SettingsError(
            "請先斷開當前連線，再套用語音引擎",
            status=409,
            extra={"sessions": session_count, "need_disconnect": True},
        )


def _validate_main_tts_engine_and_variant(engine: str, raw_variant: object) -> str:
    if engine not in TTS_ENGINE_META:
        raise SettingsError(f"不支援的 TTS 引擎: {engine}")
    if engine not in FOUR_LOCALE_MAIN_TTS_ENGINES:
        raise SettingsError(
            f"{TTS_ENGINE_META[engine]['label']} 僅支援特定語系覆寫，不可設為全站主引擎",
            status=400,
        )
    variant = str(raw_variant or "").strip().lower()
    if engine == "chatterbox":
        if not variant:
            variant = "multilingual"
        if variant == "turbo":
            raise SettingsError(
                "Chatterbox-Turbo 僅支援 en-US，不可設為全站主引擎，請改於語系語音覆寫啟用",
                status=400,
            )
        if variant != "multilingual":
            raise SettingsError(f"不支援的 Chatterbox 主引擎變體: {variant}", status=400)
    elif variant:
        raise SettingsError(f"TTS 引擎 {engine} 不支援變體 {variant}", status=400)
    return variant


def _validate_neural_voice_choice(raw_voice: object) -> str:
    from src.tts.voice_store import VoiceStoreError

    cleaned = str(raw_voice or "").strip()
    if not cleaned or cleaned.lower() in {"default", "chatterbox", "multilingual", "turbo"}:
        return ""
    try:
        voice_store.resolve_reference_wav(cleaned)
    except VoiceStoreError as exc:
        raise SettingsError(exc.message, status=exc.status) from exc
    return cleaned


def _validate_magpietts_voice_choice(raw_voice: object) -> str:
    cleaned = str(raw_voice or "").strip()
    if not cleaned or cleaned.lower() in {"default", "magpie", "magpietts"}:
        return DEFAULT_MAGPIETTS_VOICE
    canonical = canonical_magpietts_voice(cleaned)
    if canonical is None:
        raise SettingsError(
            "請選擇可用的 MagpieTTS 聲線（Aria / Sofia / Jason / John / Leo）",
            status=400,
        )
    return canonical


def _validate_override_readiness(validated_overrides: dict[str, dict[str, str]]) -> None:
    check_engine = resolve_dep("_engine_available", _engine_available)
    for ov_locale, ov_entry in validated_overrides.items():
        ov_engine = ov_entry["type"]
        if ov_engine not in TTS_ENGINE_META:
            raise SettingsError(f"不支援的語系覆寫引擎: {ov_engine}", status=400)
        ov_meta = TTS_ENGINE_META[ov_engine]
        if not check_engine(ov_meta):
            raise SettingsError(
                f"{ov_meta['label']} 依賴未安裝（語系覆寫 {ov_locale}）",
                status=400,
                extra={"missing_package": ov_meta["module"]},
            )
        if ov_engine == "googletts":
            cred = google_auth.credentials_status()
            if not cred.get("ready"):
                raise SettingsError(
                    f"Google Cloud TTS 憑證尚未就緒：{_google_credentials_hint(cred)}",
                    status=400,
                    extra={"reason": "google_credentials_not_ready"},
                )
        elif ov_engine == "chatterbox":
            explicit_ref = ov_entry.get("ref_file") or ov_entry.get("voice") or ""
            if explicit_ref:
                _validate_neural_voice_choice(explicit_ref)
        elif ov_engine == "magpietts":
            explicit_ref = ov_entry.get("ref_file") or ov_entry.get("voice") or ""
            if explicit_ref:
                _validate_magpietts_voice_choice(explicit_ref)


def apply_stt_settings(config, params: Dict[str, Any], *, session_count: int) -> Dict[str, Any]:
    """Validate and prewarm a keyless STT engine before committing it."""
    _require_no_sessions(session_count)
    engine = str(params.get("type", config.asr.type)).strip().lower()
    model_size = str(params.get("model_size", config.asr.model_size)).strip()
    language = str(params.get("language", config.asr.language)).strip().lower()
    device = str(params.get("device", config.asr.device)).strip().lower()
    if engine not in STT_ENGINE_META:
        raise SettingsError(f"不支援的 STT 引擎: {engine}")
    if not resolve_dep("_engine_available", _engine_available)(STT_ENGINE_META[engine]):
        raise SettingsError(
            f"{STT_ENGINE_META[engine]['label']} 依賴未安裝",
            extra={"missing_package": STT_ENGINE_META[engine]["module"]},
        )
    if engine == "whisper" and model_size not in STT_MODEL_SIZES:
        raise SettingsError(f"不支援的 faster-whisper 模型: {model_size}")
    if language not in STT_LANGUAGES:
        raise SettingsError(f"不支援的識別語言: {language}")
    if device not in STT_DEVICES:
        raise SettingsError(f"不支援的運算裝置: {device}")

    pending = deepcopy(config)
    pending.asr.mode = "server"
    pending.asr.type = engine
    pending.asr.model_size = model_size
    pending.asr.language = language
    pending.asr.device = device
    candidate = resolve_dep("create_asr_engine", create_asr_engine)(
        engine, config=pending, model_size=model_size
    )
    candidate.set_language(language)
    try:
        candidate.ensure_ready()
    except Exception as exc:
        raise SettingsError(f"STT 預熱失敗: {exc}", status=500) from exc

    config.asr.mode = "server"
    config.asr.type = engine
    config.asr.model_size = model_size
    config.asr.language = language
    config.asr.device = device
    candidate.config = config
    resolve_dep("activate_asr_engine", activate_asr_engine)(
        candidate,
        asr_type=engine,
        model_size=model_size,
        config=config,
    )
    persist_overrides(config)
    return speech_snapshot(config)["stt"]


def _active_neural_tts_engines(tts_type: object, locale_overrides: object) -> set[str]:
    neural = {"chatterbox", "magpietts"}
    active: set[str] = set()
    main = str(tts_type or "").strip().lower()
    if main in neural:
        active.add(main)
    if isinstance(locale_overrides, dict):
        for entry in locale_overrides.values():
            if not isinstance(entry, dict):
                continue
            ov_type = str(entry.get("type") or "").strip().lower()
            if ov_type in neural:
                active.add(ov_type)
    return active


def _unload_deactivated_neural_engines(active_before: set[str], active_after: set[str]) -> None:
    if "chatterbox" in active_before and "chatterbox" not in active_after:
        try:
            from src.tts.engines.chatterbox import unload_chatterbox_tts

            unload_chatterbox_tts()
        except Exception:
            pass
    if "magpietts" in active_before and "magpietts" not in active_after:
        try:
            from src.tts.engines.magpie import unload_magpietts

            unload_magpietts()
        except Exception:
            pass


def apply_tts_settings(config, params: Dict[str, Any], *, session_count: int) -> Dict[str, Any]:
    """Validate reference/connectivity and synthesize a short preview before commit."""
    _require_no_sessions(session_count)
    engine = str(params.get("type", config.tts.type)).strip().lower()
    raw_variant = params.get("variant") if "variant" in params else getattr(config.tts, "variant", "")
    variant = _validate_main_tts_engine_and_variant(engine, raw_variant)
    meta = TTS_ENGINE_META[engine]
    if not resolve_dep("_engine_available", _engine_available)(meta):
        raise SettingsError(
            f"{meta['label']} 依賴未安裝",
            extra={"missing_package": meta["module"]},
        )

    raw_overrides = (
        params.get("locale_overrides")
        if "locale_overrides" in params
        else getattr(config.tts, "locale_overrides", {})
    )
    try:
        validated_overrides = validate_tts_locale_overrides(
            engine,
            raw_overrides,
            main_variant=variant,
        )
    except ValueError as exc:
        raise SettingsError(str(exc), status=400) from exc
    _validate_override_readiness(validated_overrides)

    ref_file = str(params.get("ref_file", config.tts.ref_file) or "").strip()
    ref_text = str(params.get("ref_text", config.tts.ref_text) or "").strip()
    tts_server = str(params.get("tts_server", config.tts.tts_server) or "").strip()
    model = str(params.get("model", config.tts.model) or "").strip()
    mode = str(params.get("mode", getattr(config.tts, "mode", "auto")) or "auto").strip().lower()
    language = str(params.get("language", config.tts.language) or "Auto").strip()
    speaker = str(params.get("speaker", config.tts.speaker) or "").strip()
    instruct = str(params.get("instruct", config.tts.instruct) or "").strip()
    device = str(params.get("device", config.tts.device) or "auto").strip().lower()
    raw_speaking_rate = getattr(config.tts, "speaking_rate", 1.0)
    speaking_rate = float(1.0 if raw_speaking_rate is None else raw_speaking_rate)
    conv = getattr(config, "conversation", None)
    active_locale = normalize_locale(getattr(conv, "locale", None))
    raw_preview_locale = params.get("preview_locale") or params.get("locale")
    explicit_preview_locale = (
        normalize_locale(raw_preview_locale, default=active_locale)
        if isinstance(raw_preview_locale, str) and raw_preview_locale.strip()
        else None
    )
    preview_locale = explicit_preview_locale
    has_voice_params = any(field in params for field in VOICE_FIELDS)
    prev_type = str(getattr(config.tts, "type", "edgetts") or "edgetts").strip().lower()
    prev_overrides = getattr(config.tts, "locale_overrides", None) or {}
    prev_ref_file = str(getattr(config.tts, "ref_file", "") or "").strip()
    custom_voice_ids = {item["voice_id"] for item in voice_store.list_voices()}
    baseline_voices = _resolve_snapshot_voices(
        config,
        tts_type=prev_type,
        ref_file=prev_ref_file,
        raw_overrides=prev_overrides,
        custom_voice_ids=custom_voice_ids,
    )
    prev_voices = {
        spec.voice_field: (
            baseline_voices[spec.voice_field]
            if (isinstance(prev_overrides, dict) and prev_overrides.get(spec.code, {}).get("type") in {"chatterbox", "magpietts"})
            else str(getattr(conv, spec.voice_field, spec.default_edge_voice) or spec.default_edge_voice).strip()
        )
        for spec in LOCALE_SPECS
    }
    voices_by_field = {
        spec.voice_field: str(
            params[spec.voice_field] if spec.voice_field in params else prev_voices[spec.voice_field]
        ).strip()
        for spec in LOCALE_SPECS
    }
    preview_ref_file = ref_file

    def _override_type(locale_code: str) -> str:
        ov = validated_overrides.get(locale_code)
        return str(ov.get("type") or "").strip().lower() if isinstance(ov, dict) else ""

    def _is_neural_override(locale_code: str) -> bool:
        return _override_type(locale_code) == "chatterbox"

    def _has_locale_override(locale_code: str) -> bool:
        return _override_type(locale_code) in {"chatterbox", "magpietts"}

    neural_override_locales = {spec.code for spec in LOCALE_SPECS if _is_neural_override(spec.code)}
    override_preview_only = bool(
        explicit_preview_locale and _has_locale_override(explicit_preview_locale) and bool(params.get("preview_only"))
    )

    if override_preview_only:
        assert explicit_preview_locale is not None
        ov_entry = validated_overrides[explicit_preview_locale]
        explicit_ov_ref = ov_entry.get("ref_file") or ov_entry.get("voice") or ""
        candidate_ref = ref_file if "ref_file" in params else explicit_ov_ref
        if _override_type(explicit_preview_locale) == "magpietts":
            preview_ref_file = _validate_magpietts_voice_choice(candidate_ref)
        else:
            preview_ref_file = _validate_neural_voice_choice(candidate_ref)
    elif engine == "edgetts":
        if has_voice_params:
            for spec in LOCALE_SPECS:
                if spec.voice_field in params:
                    ov_t = _override_type(spec.code)
                    if ov_t == "chatterbox":
                        voices_by_field[spec.voice_field] = _validate_neural_voice_choice(params.get(spec.voice_field))
                    elif ov_t == "magpietts":
                        voices_by_field[spec.voice_field] = _validate_magpietts_voice_choice(params.get(spec.voice_field))
                    elif voices_by_field[spec.voice_field] not in EDGE_TTS_VOICE_IDS_BY_LOCALE[spec.code]:
                        raise SettingsError(f"請選擇可用的 Edge TTS {spec.zh_label}聲線")
                elif not _has_locale_override(spec.code) and voices_by_field[spec.voice_field] not in EDGE_TTS_VOICE_IDS_BY_LOCALE[spec.code]:
                    voices_by_field[spec.voice_field] = spec.default_edge_voice
            if (
                not _has_locale_override("zh-TW")
                and ref_file in EDGE_TTS_VOICE_IDS_BY_LOCALE["zh-TW"]
                and "voice_zh_tw" not in params
            ):
                voices_by_field["voice_zh_tw"] = ref_file
            preview_ref_file = _pick_preview_voice(voices_by_field, prev_voices, active_locale=active_locale)
            ref_file = voices_by_field[LOCALE_REGISTRY[active_locale].voice_field]
        else:
            if ref_file not in EDGE_TTS_VOICE_IDS:
                raise SettingsError("請選擇可用的 Edge TTS 台灣華語聲線、美式英語、日語或韓語聲線")
            preview_ref_file = ref_file
            detected_locale = locale_for_edge_voice(ref_file)
            if detected_locale is not None:
                voices_by_field[LOCALE_REGISTRY[detected_locale].voice_field] = ref_file
    elif engine == "googletts":
        ref_file, preview_ref_file, voices_by_field, speaking_rate = _resolve_google_tts_settings(
            config,
            params,
            ref_file=ref_file,
            neural_override_locales=neural_override_locales,
            validate_neural_voice=_validate_neural_voice_choice,
        )
    elif engine == "melotts":
        speaking_rate = _parse_google_speaking_rate(
            params.get("speaking_rate", getattr(config.tts, "speaking_rate", 1.0))
        )
        melo_prev = {
            spec.voice_field: (
                baseline_voices[spec.voice_field]
                if _has_locale_override(spec.code)
                else _resolve_melotts_voice_default(getattr(conv, spec.voice_field, None), "", locale=spec.code)
            )
            for spec in LOCALE_SPECS
        }
        if has_voice_params:
            voices_by_field = dict(melo_prev)
            for spec in LOCALE_SPECS:
                if spec.voice_field in params:
                    ov_t = _override_type(spec.code)
                    if ov_t == "chatterbox":
                        voices_by_field[spec.voice_field] = _validate_neural_voice_choice(params.get(spec.voice_field))
                    elif ov_t == "magpietts":
                        voices_by_field[spec.voice_field] = _validate_magpietts_voice_choice(params.get(spec.voice_field))
                    else:
                        candidate = str(params.get(spec.voice_field) or "").strip()
                        if candidate not in MELOTTS_VOICE_IDS_BY_LOCALE[spec.code]:
                            raise SettingsError(f"請選擇可用的 MeloTTS {spec.zh_label}聲線")
                        voices_by_field[spec.voice_field] = candidate
            preview_ref_file = _pick_preview_voice(voices_by_field, melo_prev, active_locale=active_locale)
            ref_file = voices_by_field[LOCALE_REGISTRY[active_locale].voice_field]
        else:
            if ref_file not in MELOTTS_VOICE_IDS:
                raise SettingsError("請選擇可用的 MeloTTS 聲線（ZH / EN-US / JP / KR）")
            preview_ref_file = ref_file
            voices_by_field = dict(melo_prev)
            detected_locale = locale_for_melotts_voice(ref_file)
            if detected_locale is not None:
                voices_by_field[LOCALE_REGISTRY[detected_locale].voice_field] = ref_file
    elif engine == "chatterbox":
        speaking_rate = _parse_google_speaking_rate(
            params.get("speaking_rate", getattr(config.tts, "speaking_rate", 1.0))
        )
        cb_prev = {
            spec.voice_field: (
                _resolve_magpietts_voice_default(getattr(conv, spec.voice_field, None), "")
                if _override_type(spec.code) == "magpietts"
                else _resolve_neural_voice_default(
                    getattr(conv, spec.voice_field, None),
                    "",
                    custom_voice_ids=custom_voice_ids,
                )
            )
            for spec in LOCALE_SPECS
        }
        if bool(params.get("apply_voice_to_all_locales")):
            raw_unified = (
                params.get("ref_file")
                if "ref_file" in params
                else params.get(LOCALE_REGISTRY[active_locale].voice_field, "")
            )
            unified_voice = _validate_neural_voice_choice(raw_unified)
            voices_by_field = dict(cb_prev)
            for spec in LOCALE_SPECS:
                ov_entry = validated_overrides.get(spec.code)
                eff_loc_engine = (
                    str(ov_entry.get("type") or "").strip().lower()
                    if isinstance(ov_entry, dict) and ov_entry.get("type")
                    else engine
                )
                if eff_loc_engine == "chatterbox":
                    voices_by_field[spec.voice_field] = unified_voice
                    if isinstance(ov_entry, dict):
                        if unified_voice:
                            ov_entry["ref_file"] = unified_voice
                        else:
                            ov_entry.pop("ref_file", None)
            ref_file = unified_voice
            preview_ref_file = unified_voice
            if preview_locale is None:
                preview_locale = active_locale
        elif has_voice_params:
            voices_by_field = dict(cb_prev)
            for spec in LOCALE_SPECS:
                if spec.voice_field in params:
                    if _override_type(spec.code) == "magpietts":
                        voices_by_field[spec.voice_field] = _validate_magpietts_voice_choice(params.get(spec.voice_field))
                    else:
                        voices_by_field[spec.voice_field] = _validate_neural_voice_choice(params.get(spec.voice_field))
            preview_ref_file = _pick_preview_voice(voices_by_field, cb_prev, active_locale=active_locale)
            ref_file = voices_by_field[LOCALE_REGISTRY[active_locale].voice_field]
        else:
            validated_ref = _validate_neural_voice_choice(ref_file if "ref_file" in params else "")
            preview_ref_file = validated_ref
            voices_by_field = dict(cb_prev)
            target_loc = preview_locale or active_locale
            voices_by_field[LOCALE_REGISTRY[target_loc].voice_field] = validated_ref
            ref_file = validated_ref
            if preview_locale is None:
                preview_locale = active_locale
    elif engine == "magpietts":
        magpie_prev = {
            spec.voice_field: (
                baseline_voices[spec.voice_field]
                if _is_neural_override(spec.code)
                else _resolve_magpietts_voice_default(getattr(conv, spec.voice_field, None), "")
            )
            for spec in LOCALE_SPECS
        }
        if has_voice_params:
            voices_by_field = dict(magpie_prev)
            for spec in LOCALE_SPECS:
                if spec.voice_field in params:
                    if _is_neural_override(spec.code):
                        voices_by_field[spec.voice_field] = _validate_neural_voice_choice(params.get(spec.voice_field))
                    else:
                        voices_by_field[spec.voice_field] = _validate_magpietts_voice_choice(params.get(spec.voice_field))
            preview_ref_file = _pick_preview_voice(voices_by_field, magpie_prev, active_locale=active_locale)
            ref_file = voices_by_field[LOCALE_REGISTRY[active_locale].voice_field]
        else:
            validated_speaker = _validate_magpietts_voice_choice(
                ref_file if "ref_file" in params else magpie_prev[LOCALE_REGISTRY[active_locale].voice_field]
            )
            preview_ref_file = validated_speaker
            voices_by_field = dict(magpie_prev)
            target_loc = preview_locale or active_locale
            voices_by_field[LOCALE_REGISTRY[target_loc].voice_field] = validated_speaker
            ref_file = validated_speaker
            if preview_locale is None:
                preview_locale = active_locale

    if not override_preview_only:
        changed_overrides = [
            spec.code
            for spec in LOCALE_SPECS
            if validated_overrides.get(spec.code) != prev_overrides.get(spec.code)
        ]
        if preview_locale is None:
            changed_fields = (
                [
                    spec.code
                    for spec in LOCALE_SPECS
                    if voices_by_field[spec.voice_field] != baseline_voices[spec.voice_field]
                ]
                if has_voice_params
                else []
            )
            if len(changed_fields) == 1:
                preview_locale = changed_fields[0]
            elif active_locale in changed_fields:
                preview_locale = active_locale
            elif changed_fields:
                preview_locale = changed_fields[0]
            elif len(changed_overrides) == 1:
                preview_locale = changed_overrides[0]
            elif active_locale in changed_overrides:
                preview_locale = active_locale
            elif changed_overrides:
                preview_locale = changed_overrides[0]
            elif engine in {"chatterbox", "magpietts"}:
                preview_locale = active_locale
        if preview_locale is not None:
            if has_voice_params:
                preview_ref_file = voices_by_field[LOCALE_REGISTRY[preview_locale].voice_field]
            elif changed_overrides and preview_locale in validated_overrides and "ref_file" not in params:
                ov_entry = validated_overrides[preview_locale]
                preview_ref_file = ov_entry.get("ref_file") or ov_entry.get("voice") or ""

    preview_audio = resolve_dep("_preview_tts", _preview_tts)(
        config,
        engine=engine,
        ref_file=preview_ref_file if engine in FOUR_LOCALE_MAIN_TTS_ENGINES else ref_file,
        ref_text=ref_text,
        tts_server=tts_server,
        model=model,
        mode=mode,
        language=language,
        speaker=speaker,
        instruct=instruct,
        device=device,
        speaking_rate=speaking_rate,
        variant=variant,
        locale_overrides=validated_overrides,
        preview_locale=preview_locale,
    )

    if bool(params.get("preview_only")):
        result = speech_snapshot(config)["tts"]
        result["preview_audio"] = preview_audio
        return result

    active_before = _active_neural_tts_engines(
        getattr(config.tts, "type", ""),
        getattr(config.tts, "locale_overrides", {}),
    )
    config.tts.type = engine
    config.tts.variant = variant
    config.tts.locale_overrides = deepcopy(validated_overrides)
    config.tts.ref_file = ref_file
    config.tts.ref_text = ref_text or None
    config.tts.tts_server = tts_server
    config.tts.model = model
    config.tts.mode = mode
    config.tts.language = language
    config.tts.speaker = speaker
    config.tts.instruct = instruct
    config.tts.device = device
    config.tts.speaking_rate = speaking_rate
    if engine in FOUR_LOCALE_MAIN_TTS_ENGINES and hasattr(config, "conversation"):
        for field, voice in voices_by_field.items():
            setattr(config.conversation, field, voice)
        if not has_voice_params:
            if engine == "edgetts":
                detected_locale = locale_for_edge_voice(ref_file)
            elif engine == "melotts":
                detected_locale = locale_for_melotts_voice(ref_file)
            elif engine == "googletts":
                detected_locale = locale_for_google_voice(ref_file) if "ref_file" in params else None
            else:
                detected_locale = None
            if detected_locale is not None:
                config.conversation.locale = detected_locale
                config.llm.assistant_profile.output_locale = detected_locale
    persist_overrides(config)
    active_after = _active_neural_tts_engines(engine, validated_overrides)
    _unload_deactivated_neural_engines(active_before, active_after)
    result = speech_snapshot(config)["tts"]
    result["preview_audio"] = preview_audio
    return result
