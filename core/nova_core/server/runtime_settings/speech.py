# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""執行時設定：語音辨識（STT）、語音活動偵測（VAD）與語音合成（TTS）目錄、套用與試聽。"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from io import BytesIO
import math
from typing import Any, Dict
from nova_contracts.common import ServiceError
from nova_contracts.stt import SttEngineSettings, SttService
from nova_contracts.tts import (
    FragmentEnvelope,
    PlayableFragment,
    SynthesisRequest,
    TtsError,
    TtsService,
    TtsVoice,
)
from nova_stt import config_section as stt_section
from nova_tts import config_section as tts_section
from nova_core.utils.logging import logger
from nova_core.server.runtime_settings import shared
from nova_core.server.runtime_settings.shared import SettingsError


VAD_ENGINE_META = {
    "silero": {
        "label": "Silero VAD",
        "package": "silero-vad",
        "module": "silero_vad",
        "install": 'uv pip install "silero-vad>=5.1"',
        "description": "神經網路，抗噪更好，適合真實麥克風",
    },
}


# 前端可調的 VAD 數值引數與取值範圍
VAD_RANGES = {
    "threshold": (0.1, 0.95),
    "aggressiveness": (0, 3),
    "min_speech_ms": (50, 2000),
    "min_silence_ms": (100, 3000),
    "speech_pad_ms": (0, 1000),
}


def _module_installed(module: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(module) is not None


def list_vad_engines() -> list:
    """The microphone endpoint detector is intentionally Silero-only."""
    return [
        {
            "id": engine_id,
            "label": meta["label"],
            "description": meta.get("description", ""),
            "package": meta["package"],
            "install": meta["install"],
            "available": _module_installed(meta["module"]),
        }
        for engine_id, meta in VAD_ENGINE_META.items()
    ]


def vad_snapshot(config) -> Dict[str, Any]:
    """VAD 當前配置 + 是否真的會生效（瀏覽器識別時服務端拿不到音訊）"""
    vad = getattr(config, "vad", None)
    asr_mode = "server"
    if vad is None:
        return {"supported": False, "engines": list_vad_engines(), "asr_mode": asr_mode}

    return {
        "supported": True,
        "enabled": bool(vad.enabled),
        "type": vad.type,
        "threshold": float(vad.threshold),
        "aggressiveness": int(vad.aggressiveness),
        "min_speech_ms": int(vad.min_speech_ms),
        "min_silence_ms": int(vad.min_silence_ms),
        "speech_pad_ms": int(vad.speech_pad_ms),
        "sample_rate": int(vad.sample_rate),
        "engines": list_vad_engines(),
        "asr_mode": asr_mode,
        # 只有音訊送到後端（服務端識別）時，服務端 VAD 才有音訊可分析
        "effective": bool(vad.enabled),
    }


def _clamp_number(name: str, value, current):
    low, high = VAD_RANGES[name]
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SettingsError(f"{name} 需要是數字")
    number = max(low, min(high, number))
    return number if isinstance(current, float) else int(round(number))


def apply_vad_settings(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """
    應用 Silero VAD 開關、閾值與端點引數，並立即重建、預熱引擎。
    """
    vad = getattr(config, "vad", None)
    if vad is None:
        raise SettingsError("當前配置不支援 VAD，請更新 config.yaml", status=400)

    requested_type = str(params.get("type", "silero") or "silero").strip().lower()
    if requested_type != "silero":
        raise SettingsError("VAD 固定使用 Silero；WebRTC 只負責音訊傳輸")
    engine_type = "silero"

    enabled = bool(params.get("enabled", vad.enabled))
    if enabled and not _module_installed(VAD_ENGINE_META[engine_type]["module"]):
        meta = VAD_ENGINE_META[engine_type]
        raise SettingsError(
            f"{meta['label']} 依賴未安裝，請先執行：{meta['install']}",
            extra={"missing_package": meta["package"]},
        )

    previous = f"{vad.type}({'on' if vad.enabled else 'off'})"

    vad.type = engine_type
    vad.enabled = enabled
    for name in VAD_RANGES:
        if name in params and params[name] is not None:
            setattr(vad, name, _clamp_number(name, params[name], getattr(vad, name)))
    config.asr.mode = "server"

    # 引擎引數變了就重建單例；順手預熱，避免第一次識別時才報缺依賴
    warmup_error = ""
    from nova_core.vad import get_vad_engine_from_config, release_vad_engine

    release_vad_engine()
    if enabled:
        try:
            get_vad_engine_from_config(vad, config=config).ensure_ready()
        except Exception as exc:
            warmup_error = str(exc)
            logger.warning(f"[VAD] 預熱 {engine_type} 失敗: {exc}")

    shared.persist_runtime_overrides(config)
    logger.info(f"VAD 已更新: {previous} -> {vad.type}({'on' if vad.enabled else 'off'})")

    snapshot = vad_snapshot(config)
    snapshot["warmup_error"] = warmup_error
    return snapshot


# The STT engines are described by the STT layer (nova_stt.config_section).
STT_ENGINE_META = stt_section.ENGINE_META
STT_MODEL_SIZES = stt_section.MODEL_SIZES
STT_MODELS_BY_ENGINE = stt_section.MODELS_BY_ENGINE
STT_LANGUAGES = stt_section.LANGUAGES
STT_DEVICES = stt_section.DEVICES


# The TTS engines are described by the TTS layer (nova_tts.config_section.ENGINE_META).
TTS_ENGINE_META = tts_section.ENGINE_META


EDGE_TTS_ZH_TW_VOICES = tuple(
    {"id": voice["id"], "name": voice["name"], "gender": voice["gender"]}
    for voice in tts_section.EDGE_CHINESE_VOICES
)


EDGE_TTS_ZH_TW_VOICE_IDS = frozenset(
    voice["id"] for voice in EDGE_TTS_ZH_TW_VOICES
)
EDGE_TTS_EN_US_VOICE_IDS = frozenset(
    voice["id"] for voice in tts_section.EDGE_ENGLISH_VOICES
)
MIN_SPEAKING_RATE = 0.25
MAX_SPEAKING_RATE = 4.0


MATCHA_VOICE_MODEL_REQUIRED = "Matcha 需要選擇聲線模型（models/tts 中附使用限制標示的聲線模型）"


def _engine_unavailable_reason(item: Dict[str, str]) -> str:
    return "" if _module_installed(item["module"]) else f"缺少依賴：{item['module']}"


def _engine_available(item: Dict[str, str]) -> bool:
    return not _engine_unavailable_reason(item)


def _google_credentials_hint(cred_status: Dict[str, Any]) -> str:
    if cred_status.get("ready"):
        return f"已就緒（來源：{cred_status.get('source') or '伺服器端憑證'}）"
    if cred_status.get("configured"):
        source = cred_status.get("source") or "config/google_tts.env"
        msg = cred_status.get("reason") or cred_status.get("message") or "請檢查 Service Account JSON"
        return f"憑證設定異常（來源：{source}）：{msg}"
    return (
        "請在伺服器端設定 config/google_tts.env（參考 config/google_tts.env.example）"
        "或設定 NOVA_GOOGLE_TTS_CREDENTIALS / GOOGLE_APPLICATION_CREDENTIALS 指向 Service Account JSON"
    )


def _catalog(meta: Dict[str, Dict[str, str]]) -> list:
    items = []
    for engine_id, item in meta.items():
        reason = _engine_unavailable_reason(item)
        entry: Dict[str, Any] = {
            "id": engine_id,
            "label": item["label"],
            "description": item.get("description", ""),
            "setup": item.get("setup", ""),
            "voice_source": item.get("voice_source", ""),
            "available": not reason,
            "message": reason,
            "install": item.get("install", ""),
        }
        if engine_id == "googletts":
            cred = tts_section.google_credentials_status()
            cred_ready = bool(cred.get("ready"))
            entry["credentials_ready"] = cred_ready
            entry["available"] = (not reason) and cred_ready
            if not reason and not cred_ready:
                entry["message"] = _google_credentials_hint(cred)
        items.append(entry)
    return items


def _stt_catalog() -> list:
    """STT engines with what the console form needs to render each of them."""
    items = _catalog(STT_ENGINE_META)
    for item in items:
        item["models"] = list(STT_MODELS_BY_ENGINE.get(item["id"], ()))
    return items


def stt_snapshot(config) -> Dict[str, Any]:
    asr = config.asr
    return {
        "type": asr.type,
        "model_size": asr.model_size,
        "language": asr.language,
        "device": asr.device,
        "mode": "server",
        "engines": _stt_catalog(),
        "model_sizes": list(STT_MODEL_SIZES),
        "models_by_engine": {
            key: list(values) for key, values in STT_MODELS_BY_ENGINE.items()
        },
        "languages": list(STT_LANGUAGES),
        "devices": list(STT_DEVICES),
    }


def speech_snapshot(config, *, tts: TtsService) -> Dict[str, Any]:
    catalog = tts.catalog()
    cred_status = tts_section.google_credentials_status()
    quota_snap = tts_section.google_quota_snapshot()
    google_voices = tts_section.list_google_voices(refresh=False)
    return {
        "stt": stt_snapshot(config),
        # Only what a role profile's voice is chosen from: the default voice
        # is the main role's, so there is no global voice to report.
        "tts": {
            "engines": _catalog(TTS_ENGINE_META),
            "edge_voices": [dict(voice) for voice in EDGE_TTS_ZH_TW_VOICES],
            "edge_english_voices": [dict(voice) for voice in tts_section.EDGE_ENGLISH_VOICES],
            "google_voices": list(google_voices["zh-TW"]),
            "google_english_voices": list(google_voices["en-US"]),
            "google_voices_source": google_voices["source"],
            "google_tts_credentials": cred_status,
            "google_credentials_ready": bool(cred_status.get("ready", False)),
            "google_credentials_hint": _google_credentials_hint(cred_status),
            "google_tts_quota": quota_snap,
            # Matcha voice models with their usage labels; profiles name one by ID.
            "voice_models": [model.model_dump(mode="json") for model in catalog.voice_models],
            # Saved settings that named a removed engine and now use Edge TTS.
            "notice": tts_section.removed_engine_notice(),
        },
    }


def _require_no_sessions(session_count: int) -> None:
    if session_count:
        raise SettingsError(
            "請先斷開當前連線，再套用語音引擎",
            status=409,
            extra={"sessions": session_count, "need_disconnect": True},
        )


def apply_stt_settings(
    config, params: Dict[str, Any], *, session_count: int, stt: SttService,
) -> Dict[str, Any]:
    """Validate a keyless STT engine and have the STT service load it before committing it."""
    _require_no_sessions(session_count)
    engine = str(params.get("type", config.asr.type)).strip().lower()
    model_size = str(params.get("model_size", config.asr.model_size)).strip()
    language = str(params.get("language", config.asr.language)).strip().lower()
    device = str(params.get("device", config.asr.device)).strip().lower()
    if engine not in STT_ENGINE_META:
        raise SettingsError(f"不支援的 STT 引擎: {engine}")
    unavailable = _engine_unavailable_reason(STT_ENGINE_META[engine])
    if unavailable:
        raise SettingsError(
            f"{STT_ENGINE_META[engine]['label']} 無法使用：{unavailable}",
            extra={"missing_package": STT_ENGINE_META[engine]["module"]},
        )
    if model_size not in STT_MODELS_BY_ENGINE[engine]:
        raise SettingsError(f"不支援的 {STT_ENGINE_META[engine]['label']} 模型: {model_size}")
    if language not in STT_LANGUAGES:
        raise SettingsError(f"不支援的識別語言: {language}")
    if device not in STT_DEVICES:
        raise SettingsError(f"不支援的運算裝置: {device}")

    try:
        stt.apply_engine(SttEngineSettings(engine=engine, model_size=model_size, device=device))
    except ServiceError as exc:
        raise SettingsError(f"STT 預熱失敗: {exc}", status=500) from exc

    config.asr.mode = "server"
    config.asr.type = engine
    config.asr.model_size = model_size
    config.asr.language = language
    config.asr.device = device
    shared.persist_runtime_overrides(config)
    return stt_snapshot(config)


def validate_tts_sources(config, params: Dict[str, Any]) -> Dict[str, str]:
    """Check the TTS field that names a voice.

    ``ref_file`` must be a voice-model ID (Matcha; apply and preview also
    require it to be installed) or an Edge voice name. Runs before a request
    is applied or saved for later.
    """
    if not isinstance(params, dict):
        raise SettingsError("設定格式不正確")
    engine = str(params.get("type", config.tts.type)).strip().lower()
    if engine not in TTS_ENGINE_META:
        raise SettingsError(f"不支援的 TTS 引擎: {engine}")
    ref_file = params.get("ref_file", config.tts.ref_file)
    if ref_file is not None and not isinstance(ref_file, str):
        raise SettingsError("ref_file 格式不正確")
    try:
        ref_file = tts_section.check_voice(engine, (ref_file or "").strip())
    except ValueError as exc:
        raise SettingsError(str(exc)) from None
    return {"type": engine, "ref_file": ref_file}


def _voice_source(engine: str) -> str:
    """What the engine's voice is chosen from, as its entry in the engine catalog declares."""
    return TTS_ENGINE_META[engine]["voice_source"]


def _require_matcha_voice_model(ref_file: str) -> None:
    """Before a Matcha apply or preview: a voice model is chosen and installed now."""
    if not ref_file:
        raise SettingsError(MATCHA_VOICE_MODEL_REQUIRED)
    try:
        tts_section.check_voice_model_installed(ref_file)
    except ValueError as exc:
        raise SettingsError(str(exc)) from None


def _voice(
    config,
    *,
    engine: str,
    ref_file: str,
    speaking_rate: float | None = None,
) -> TtsVoice:
    """``config``'s voice with the given engine and voice (the Edge options stay)."""
    updates: dict[str, Any] = {"engine": engine, "voice": ref_file}
    if speaking_rate is not None:
        updates["speaking_rate"] = speaking_rate
    return tts_section.voice(config.tts).model_copy(update=updates)


def _parse_google_speaking_rate(raw_value: object) -> float:
    if raw_value is None:
        return 1.0
    if isinstance(raw_value, bool):
        raise SettingsError("Google Cloud TTS 語速倍率須為數字")
    try:
        rate = float(raw_value)
    except (TypeError, ValueError) as exc:
        raise SettingsError("Google Cloud TTS 語速倍率須為數字") from exc
    if not math.isfinite(rate) or not (MIN_SPEAKING_RATE <= rate <= MAX_SPEAKING_RATE):
        raise SettingsError(
            f"Google Cloud TTS speaking_rate 須介於 {MIN_SPEAKING_RATE} 與 {MAX_SPEAKING_RATE} 之間"
        )
    return rate


@dataclass(frozen=True)
class _ResolvedGoogleTtsSettings:
    ref_file: str
    preview_ref_file: str
    voice_zh_tw: str
    voice_en_us: str
    speaking_rate: float


def _resolve_google_voice_default(raw_voice: object, ref_file: str, *, locale: str) -> str:
    return tts_section.resolve_google_voice_for_locale(
        raw_voice,
        ref_file,
        locale=locale,
    )


def _validate_google_voice_choice(
    voice: str,
    *,
    locale: str,
    catalog: Dict[str, Any],
    cred_status: Dict[str, Any],
) -> None:
    prefix = tts_section.GOOGLE_LOCALE_VOICE_PREFIXES.get(locale, "cmn-TW-")
    locale_label = "美式英語" if locale == "en-US" else "台灣華語"
    if not tts_section.is_google_voice_for_locale(voice, locale):
        raise SettingsError(f"請選擇可用的 Google Cloud TTS {locale_label}聲線（{prefix}*）")
    known_ids = {item["id"] for item in catalog.get(locale, ())}
    if voice not in known_ids and catalog.get("source") == "api":
        raise SettingsError(f"無法辨識的 Google Cloud TTS {locale_label}聲線：{voice}")
    try:
        tier_status = tts_section.check_google_voice_ready(voice, char_count=0)
    except tts_section.GoogleAuthError as exc:
        raise SettingsError(
            f"Google Cloud TTS 憑證尚未就緒：{_google_credentials_hint(cred_status)}",
            status=400,
            extra={"reason": "google_credentials_not_ready"},
        ) from exc
    except tts_section.GoogleTTSQuotaExceededError as exc:
        raise SettingsError(
            f"Google Cloud TTS 聲線階級（{exc.tier}）目前受額度鎖定或已達上限，請切換其他階級聲線或於額度設定調整",
            status=429,
            extra={"reason": "google_tts_quota_exceeded", "tier": exc.tier, "voice": exc.voice_name},
        ) from exc
    if voice not in known_ids and tier_status.get("tier") == "unknown":
        raise SettingsError(f"無法辨識的 Google Cloud TTS {locale_label}聲線：{voice}")


def _resolve_google_tts_settings(
    config,
    params: Dict[str, Any],
    *,
    ref_file: str,
) -> _ResolvedGoogleTtsSettings:
    cred = tts_section.google_credentials_status()
    if not cred.get("ready"):
        raise SettingsError(
            f"Google Cloud TTS 憑證尚未就緒：{_google_credentials_hint(cred)}",
            status=400,
            extra={"reason": "google_credentials_not_ready"},
        )
    speaking_rate = _parse_google_speaking_rate(
        params.get("speaking_rate", getattr(config.tts, "speaking_rate", 1.0))
    )
    catalog = tts_section.list_google_voices(refresh=False)
    conv = getattr(config, "conversation", None)
    locale = str(getattr(conv, "locale", "zh-TW") or "zh-TW").strip()
    prev_zh = _resolve_google_voice_default(getattr(conv, "voice_zh_tw", None), "", locale="zh-TW")
    prev_en = _resolve_google_voice_default(
        getattr(conv, "voice_en_us", None),
        str(getattr(config.tts, "voice_en_us", "") or "").strip(),
        locale="en-US",
    )
    has_dual_voices = "voice_zh_tw" in params or "voice_en_us" in params

    if has_dual_voices:
        if "voice_zh_tw" in params:
            voice_zh_tw = str(params.get("voice_zh_tw") or "").strip()
            _validate_google_voice_choice(
                voice_zh_tw, locale="zh-TW", catalog=catalog, cred_status=cred
            )
        elif "ref_file" in params and ref_file:
            _validate_google_voice_choice(
                ref_file, locale="zh-TW", catalog=catalog, cred_status=cred
            )
            voice_zh_tw = ref_file
        else:
            voice_zh_tw = prev_zh
            _validate_google_voice_choice(
                voice_zh_tw, locale="zh-TW", catalog=catalog, cred_status=cred
            )
        if "voice_en_us" in params:
            voice_en_us = str(params.get("voice_en_us") or "").strip()
            _validate_google_voice_choice(
                voice_en_us, locale="en-US", catalog=catalog, cred_status=cred
            )
        else:
            voice_en_us = prev_en
        if voice_en_us != prev_en and voice_zh_tw == prev_zh:
            preview_ref_file = voice_en_us
        elif locale == "en-US" and voice_en_us != prev_en:
            preview_ref_file = voice_en_us
        else:
            preview_ref_file = voice_zh_tw
        preview_locale = "en-US" if tts_section.is_google_en_us_voice(preview_ref_file) else "zh-TW"
        _validate_google_voice_choice(
            preview_ref_file, locale=preview_locale, catalog=catalog, cred_status=cred
        )
        final_ref_file = voice_en_us if locale == "en-US" else voice_zh_tw
        return _ResolvedGoogleTtsSettings(
            ref_file=final_ref_file,
            preview_ref_file=preview_ref_file,
            voice_zh_tw=voice_zh_tw,
            voice_en_us=voice_en_us,
            speaking_rate=speaking_rate,
        )

    if "ref_file" in params and ref_file:
        if tts_section.is_google_en_us_voice(ref_file):
            _validate_google_voice_choice(
                ref_file, locale="en-US", catalog=catalog, cred_status=cred
            )
            voice_en_us = ref_file
            voice_zh_tw = prev_zh
        elif tts_section.is_google_zh_tw_voice(ref_file):
            _validate_google_voice_choice(
                ref_file, locale="zh-TW", catalog=catalog, cred_status=cred
            )
            voice_zh_tw = ref_file
            voice_en_us = prev_en
        else:
            raise SettingsError("請選擇可用的 Google Cloud TTS 台灣華語或美式英語聲線")
        return _ResolvedGoogleTtsSettings(
            ref_file=ref_file,
            preview_ref_file=ref_file,
            voice_zh_tw=voice_zh_tw,
            voice_en_us=voice_en_us,
            speaking_rate=speaking_rate,
        )

    voice_zh_tw = prev_zh
    voice_en_us = prev_en
    final_ref_file = voice_en_us if locale == "en-US" else voice_zh_tw
    target_locale = "en-US" if tts_section.is_google_en_us_voice(final_ref_file) else "zh-TW"
    _validate_google_voice_choice(
        final_ref_file, locale=target_locale, catalog=catalog, cred_status=cred
    )
    return _ResolvedGoogleTtsSettings(
        ref_file=final_ref_file,
        preview_ref_file=final_ref_file,
        voice_zh_tw=voice_zh_tw,
        voice_en_us=voice_en_us,
        speaking_rate=speaking_rate,
    )


def validate_google_tts_settings(config, params: Dict[str, Any]) -> None:
    """Validate Google Cloud TTS profile settings (voices, rate, credentials, quota) without preview."""
    sources = validate_tts_sources(config, params)
    engine = sources["type"]
    meta = TTS_ENGINE_META[engine]
    if not _engine_available(meta):
        raise SettingsError(
            f"{meta['label']} 依賴未安裝",
            extra={"missing_package": meta["module"]},
        )
    if _voice_source(engine) == tts_section.VOICE_SOURCE_GOOGLE:
        _resolve_google_tts_settings(config, params, ref_file=sources["ref_file"])


def apply_tts_settings(
    config, params: Dict[str, Any], *, session_count: int, tts: TtsService,
) -> Dict[str, Any]:
    """Validate the voice and synthesize a short preview before commit."""
    _require_no_sessions(session_count)
    sources = validate_tts_sources(config, params)
    engine = sources["type"]
    meta = TTS_ENGINE_META[engine]
    if not _engine_available(meta):
        raise SettingsError(
            f"{meta['label']} 依賴未安裝",
            extra={"missing_package": meta["module"]},
        )
    ref_file = sources["ref_file"]
    preview_ref_file = ref_file
    speaking_rate = float(getattr(config.tts, "speaking_rate", 1.0) or 1.0)
    conv = getattr(config, "conversation", None)
    voice_zh_tw = str(getattr(conv, "voice_zh_tw", "") or "zh-TW-HsiaoChenNeural")
    voice_en_us = str(getattr(conv, "voice_en_us", "") or "en-US-JennyNeural")
    has_dual_voices = "voice_zh_tw" in params or "voice_en_us" in params

    if _voice_source(engine) == tts_section.VOICE_SOURCE_EDGE:
        if ref_file not in EDGE_TTS_ZH_TW_VOICE_IDS:
            raise SettingsError("請選擇可用的 Edge TTS 台灣華語聲線")
        voice_zh_tw = ref_file
    elif _voice_source(engine) == tts_section.VOICE_SOURCE_GOOGLE:
        resolved = _resolve_google_tts_settings(config, params, ref_file=ref_file)
        ref_file = resolved.ref_file
        preview_ref_file = resolved.preview_ref_file
        voice_zh_tw = resolved.voice_zh_tw
        voice_en_us = resolved.voice_en_us
        speaking_rate = resolved.speaking_rate
    else:
        _require_matcha_voice_model(ref_file)

    is_english_preview = (
        (engine == "edgetts" and preview_ref_file in EDGE_TTS_EN_US_VOICE_IDS)
        or (engine == "googletts" and tts_section.is_google_en_us_voice(preview_ref_file))
    )
    preview_text = "Voice configuration complete" if is_english_preview else "語音設定完成"
    preview_audio = _preview_tts(
        config,
        engine=engine,
        ref_file=preview_ref_file if engine in {"edgetts", "googletts"} else ref_file,
        tts=tts,
        text=preview_text,
        speaking_rate=speaking_rate,
    )

    config.tts.type = engine
    config.tts.ref_file = ref_file
    config.tts.speaking_rate = speaking_rate
    if engine == "googletts":
        config.tts.voice_en_us = voice_en_us
    if conv is not None and engine in {"edgetts", "googletts"}:
        conv.voice_zh_tw = voice_zh_tw
        conv.voice_en_us = voice_en_us
        if not has_dual_voices:
            is_en = (
                ref_file in EDGE_TTS_EN_US_VOICE_IDS
                if engine == "edgetts"
                else tts_section.is_google_en_us_voice(ref_file) and "ref_file" in params
            )
            is_zh = (
                ref_file in EDGE_TTS_ZH_TW_VOICE_IDS
                if engine == "edgetts"
                else tts_section.is_google_zh_tw_voice(ref_file) and "ref_file" in params
            )
            if is_en:
                conv.locale = "en-US"
                config.llm.assistant_profile.output_locale = "en-US"
            elif is_zh:
                conv.locale = "zh-TW"
                config.llm.assistant_profile.output_locale = "zh-TW"
    shared.persist_runtime_overrides(config)
    tts_section.clear_removed_engine_notice()
    result = speech_snapshot(config, tts=tts)["tts"]
    result["preview_audio"] = preview_audio
    return result


def _preview_tts(
    config,
    *,
    engine: str,
    ref_file: str,
    tts: TtsService,
    text: str = "語音設定完成",
    speaking_rate: float | None = None,
) -> str:
    """Have the TTS layer speak a bounded phrase in the voice; a WAV data URI."""
    import numpy as np
    import soundfile as sf

    request = SynthesisRequest(
        fragment=PlayableFragment(envelope=FragmentEnvelope(turn_id="preview", generation=0, sequence=0),
                                  text=text, estimated_seconds=0),
        voice=_voice(config, engine=engine, ref_file=ref_file, speaking_rate=speaking_rate),
        max_seconds=PREVIEW_SECONDS,
    )
    try:
        pcm = b"".join(tts.synthesize(request))
    except TtsError as exc:
        if exc.extra.get("reason") == "google_tts_quota_exceeded":
            msg = (
                f"Google Cloud TTS 聲線階級（{exc.extra.get('tier', '')}）"
                f"額度已達上限或已鎖定，請切換其他階級聲線或於額度設定調整：{exc.message}"
            )
        else:
            msg = f"TTS 連線或試聽失敗: {exc.message}"
        raise SettingsError(msg, status=exc.status or 502, extra=exc.extra or None) from exc
    if not pcm:
        raise SettingsError("TTS 試聽沒有產生音訊，請檢查語音服務與聲線設定", status=502)
    wav = BytesIO()
    sf.write(wav, np.frombuffer(pcm, dtype="<i2"), 16000, format="WAV", subtype="PCM_16")
    return "data:audio/wav;base64," + base64.b64encode(wav.getvalue()).decode("ascii")


# Short enough to fit the 5 s preview; what a visitor would hear first.
PREVIEW_SECONDS = 5.0


PROFILE_PREVIEW_TEXT = "您好，歡迎光臨，很高興為您服務。"
PROFILE_PREVIEW_TEXT_EN = "Hello, welcome! I am glad to assist you."


def preview_profile_voice(config, params: Dict[str, Any], *, tts: TtsService) -> str:
    """Synthesize PROFILE_PREVIEW_TEXT with a profile's (unsaved) voice; a WAV data URI.

    Only the voice fields are read, as server-managed IDs.
    """
    sources = validate_tts_sources(config, params)
    engine, ref_file = sources["type"], sources["ref_file"]
    meta = TTS_ENGINE_META[engine]
    if not _engine_available(meta):
        raise SettingsError(f"{meta['label']} 依賴未安裝", extra={"missing_package": meta["module"]})
    speaking_rate: float | None = None
    preview_text = PROFILE_PREVIEW_TEXT
    if _voice_source(engine) == tts_section.VOICE_SOURCE_EDGE:
        if not ref_file:
            raise SettingsError("請先填寫 Edge TTS 聲線")
    elif _voice_source(engine) == tts_section.VOICE_SOURCE_GOOGLE:
        cred = tts_section.google_credentials_status()
        if not cred.get("ready"):
            raise SettingsError(
                f"Google Cloud TTS 憑證尚未就緒：{_google_credentials_hint(cred)}",
                status=400,
                extra={"reason": "google_credentials_not_ready"},
            )
        speaking_rate = _parse_google_speaking_rate(params.get("speaking_rate", 1.0))
        if not ref_file:
            raise SettingsError("請選擇 Google Cloud TTS 聲線")
        locale = "en-US" if tts_section.is_google_en_us_voice(ref_file) else "zh-TW"
        catalog = tts_section.list_google_voices(refresh=False)
        _validate_google_voice_choice(
            ref_file, locale=locale, catalog=catalog, cred_status=cred
        )
        if locale == "en-US":
            preview_text = PROFILE_PREVIEW_TEXT_EN
    else:
        _require_matcha_voice_model(ref_file)
    return _preview_tts(
        config,
        engine=engine,
        ref_file=ref_file,
        tts=tts,
        text=preview_text,
        speaking_rate=speaking_rate,
    )
