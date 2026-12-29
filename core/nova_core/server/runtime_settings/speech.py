# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""執行時設定：語音辨識（STT）、語音活動偵測（VAD）與語音合成（TTS）目錄、套用與試聽。"""
from __future__ import annotations

import base64
from io import BytesIO
import math
from dataclasses import replace
from typing import Any, Dict
from nova_contracts.common import ServiceError
from nova_contracts.locales import LOCALES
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
    """VAD 當前配置 + 是否真的會生效"""
    vad = getattr(config, "vad", None)
    if vad is None:
        return {"supported": False, "engines": list_vad_engines()}

    return {
        "supported": True,
        "enabled": bool(vad.enabled),
        "type": vad.type,
        "threshold": float(vad.threshold),
        "min_speech_ms": int(vad.min_speech_ms),
        "min_silence_ms": int(vad.min_silence_ms),
        "speech_pad_ms": int(vad.speech_pad_ms),
        "sample_rate": int(vad.sample_rate),
        "engines": list_vad_engines(),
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
STT_DEVICES = stt_section.DEVICES


# The TTS engines are described by the TTS layer (nova_tts.config_section.ENGINE_META).
TTS_ENGINE_META = tts_section.ENGINE_META

MIN_SPEAKING_RATE = 0.25
MAX_SPEAKING_RATE = 4.0


def _engine_unavailable_reason(item: Dict[str, Any]) -> str:
    if not _module_installed(item["module"]):
        return f"缺少依賴：{item['module']}"
    return item["unavailable"]() if "unavailable" in item else ""


def _engine_available(item: Dict[str, Any]) -> bool:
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
        "device": asr.device,
        "engines": _stt_catalog(),
        "model_sizes": list(STT_MODEL_SIZES),
        "models_by_engine": {
            key: list(values) for key, values in STT_MODELS_BY_ENGINE.items()
        },
        "devices": list(STT_DEVICES),
    }


def speech_snapshot(config, *, tts: TtsService) -> Dict[str, Any]:
    cred_status = tts_section.google_credentials_status()
    google_voices = tts_section.list_google_voices(refresh=False)
    return {
        "stt": stt_snapshot(config),
        # Only what a role profile's voice is chosen from: the default voice
        # is the main role's, so there is no global voice to report.
        "tts": {
            "engines": _catalog(TTS_ENGINE_META),
            "edge_voices": {locale: [dict(voice) for voice in voices]
                            for locale, voices in tts_section.EDGE_VOICES.items()},
            "google_voices": {locale: list(google_voices[locale]) for locale in LOCALES},
            "magpie_voices": {locale: [dict(voice) for voice in voices]
                              for locale, voices in tts_section.MAGPIE_VOICES.items()},
            "google_voices_source": google_voices["source"],
            "google_tts_credentials": cred_status,
            "google_credentials_ready": bool(cred_status.get("ready", False)),
            "google_credentials_hint": _google_credentials_hint(cred_status),
            # Saved settings that named a removed engine and now use Edge TTS.
            "notice": tts_section.removed_engine_notice(),
            "pronunciations": pronunciations_snapshot(config),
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
    if device not in STT_DEVICES:
        raise SettingsError(f"不支援的運算裝置: {device}")

    try:
        stt.apply_engine(SttEngineSettings(engine=engine, model_size=model_size, device=device))
    except ServiceError as exc:
        raise SettingsError(f"STT 預熱失敗: {exc}", status=500) from exc

    config.asr.type = engine
    config.asr.model_size = model_size
    config.asr.device = device
    shared.persist_runtime_overrides(config)
    return stt_snapshot(config)


def pronunciations_snapshot(config) -> list[dict[str, str]]:
    return [dict(rule) for rule in getattr(config, "pronunciations", ())]


def apply_pronunciations(config, params: Any, *, tts: TtsService) -> Dict[str, Any]:
    """Save the pronunciation rules; each conversation uses them from its next turn."""
    try:
        rules = tts_section.validate_pronunciations(params.get("pronunciations") if isinstance(params, dict) else None)
    except ValueError as exc:
        raise SettingsError(str(exc)) from None
    previous = config.pronunciations
    config.pronunciations = rules
    try:
        # Built first: rules the TTS layer refuses must never reach the saved file.
        settings = tts_section.engine_settings(config)
        shared.persist_runtime_overrides(config)
    except Exception:
        config.pronunciations = previous
        raise
    tts.apply_engine(settings)
    return {"pronunciations": pronunciations_snapshot(config)}


def validate_tts_sources(config, params: Dict[str, Any]) -> Dict[str, str]:
    """Check the TTS field that names a voice.

    ``ref_file`` must be a well-formed voice name. Runs
    before a request is applied or saved for later.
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


def _validate_google_voice_choice(
    voice: str,
    *,
    locale: str,
    catalog: Dict[str, Any],
) -> None:
    prefix = tts_section.GOOGLE_LOCALE_VOICE_PREFIXES[locale]
    locale_label = LOCALES[locale].label
    if not tts_section.is_google_voice_for_locale(voice, locale):
        raise SettingsError(f"請選擇可用的 Google Cloud TTS {locale_label}聲線（{prefix}*）")
    known_ids = {item["id"] for item in catalog.get(locale, ())}
    if voice not in known_ids and catalog.get("source") == "api":
        raise SettingsError(f"無法辨識的 Google Cloud TTS {locale_label}聲線：{voice}")
    if voice not in known_ids and tts_section.google_voice_tier(voice) == "unknown":
        raise SettingsError(f"無法辨識的 Google Cloud TTS {locale_label}聲線：{voice}")


def _require_google_credentials() -> None:
    cred = tts_section.google_credentials_status()
    if not cred.get("ready"):
        raise SettingsError(
            f"Google Cloud TTS 憑證尚未就緒：{_google_credentials_hint(cred)}",
            status=400,
            extra={"reason": "google_credentials_not_ready"},
        )


def validate_role_tts_settings(config, params: Dict[str, Any], *, retained_edge: Dict[str, Any] | None = None) -> None:
    """Validate a role voice without synthesis or changing runtime defaults."""
    sources = validate_tts_sources(config, params)
    engine = sources["type"]
    meta = TTS_ENGINE_META[engine]
    if not _engine_available(meta):
        raise SettingsError(
            f"{meta['label']} 無法使用：{_engine_unavailable_reason(meta)}",
            extra={"missing_package": meta["module"]},
        )
    saved = tts_section.conversation_voices(replace(config.tts, type=engine))
    voices = {code: sources["ref_file"] if code == "zh-TW" else params.get(item.tts_field, saved[item.voice_key])
              for code, item in LOCALES.items()}
    if _voice_source(engine) == tts_section.VOICE_SOURCE_GOOGLE:
        _require_google_credentials()
        _parse_google_speaking_rate(params.get("speaking_rate", config.tts.speaking_rate))
        catalog = tts_section.list_google_voices(refresh=False)
        for locale, voice in voices.items():
            _validate_google_voice_choice(voice, locale=locale, catalog=catalog)
    elif _voice_source(engine) == tts_section.VOICE_SOURCE_EDGE:
        retained = retained_edge or {}
        for locale, voice in voices.items():
            item = LOCALES[locale]
            if not voice or voice in {known["id"] for known in tts_section.EDGE_VOICES[locale]}:
                continue
            if voice != retained.get(item.tts_field) or not tts_section.is_edge_voice_for_locale(voice, locale):
                raise SettingsError(f"請選擇可用的 Edge TTS {item.label}聲線")
    elif _voice_source(engine) == tts_section.VOICE_SOURCE_MAGPIE:
        for locale, voice in voices.items():
            if not tts_section.is_magpie_voice_for_locale(voice, locale):
                raise SettingsError(f"請選擇可用的 MagpieTTS {LOCALES[locale].label}聲線")


def _preview_tts(
    config,
    *,
    engine: str,
    ref_file: str,
    tts: TtsService,
    text: str,
    speaking_rate: float | None = None,
    as_written: bool = False,
) -> str:
    """Have the TTS layer speak a bounded phrase in the voice; a WAV data URI."""
    import numpy as np
    import soundfile as sf

    request = SynthesisRequest(
        fragment=PlayableFragment(envelope=FragmentEnvelope(turn_id="preview", generation=0, sequence=0),
                                  text=text, estimated_seconds=0),
        voice=_voice(config, engine=engine, ref_file=ref_file, speaking_rate=speaking_rate),
        max_seconds=WORD_PREVIEW_SECONDS if as_written else PREVIEW_SECONDS,
        apply_pronunciations=not as_written,
    )
    try:
        pcm = b"".join(tts.synthesize(request))
    except TtsError as exc:
        raise SettingsError(f"TTS 連線或試聽失敗: {exc.message}", status=exc.status or 502, extra=exc.extra or None) from exc
    if not pcm:
        raise SettingsError("TTS 試聽沒有產生音訊，請檢查語音服務與聲線設定", status=502)
    wav = BytesIO()
    sf.write(wav, np.frombuffer(pcm, dtype="<i2"), 16000, format="WAV", subtype="PCM_16")
    return "data:audio/wav;base64," + base64.b64encode(wav.getvalue()).decode("ascii")


# Short enough to fit the 5 s preview; what a visitor would hear first.
PREVIEW_SECONDS = 5.0
# Long enough for the longest word a pronunciation rule may hold.
WORD_PREVIEW_SECONDS = 20.0


PROFILE_PREVIEW_TEXTS = {
    "zh-TW": "您好，歡迎光臨，很高興為您服務。",
    "en-US": "Hello, welcome! I am glad to assist you.",
    "ja-JP": "こんにちは、ようこそ。ご案内いたします。",
    "ko-KR": "안녕하세요, 환영합니다. 무엇을 도와드릴까요?",
}
WORD_PREVIEW_TEXT = "我想說的是{0}這個詞。"


def preview_profile_voice(config, params: Dict[str, Any], *, tts: TtsService, word: Any = None) -> str:
    """Greet in the language of a profile's (unsaved) voice; a WAV data URI.

    ``word`` is spoken in a fixed Chinese sentence instead, exactly as written.

    Only the voice fields are read, as server-managed IDs.
    """
    if word is not None:
        if not isinstance(word, str) or not any(char.isalnum() for char in word):
            raise SettingsError("請提供要試聽的詞")
        if len(word.strip()) > tts_section.MAX_PRONUNCIATION_CHARS:
            raise SettingsError(f"發音替換每欄最多 {tts_section.MAX_PRONUNCIATION_CHARS} 字")
    sources = validate_tts_sources(config, params)
    engine, ref_file = sources["type"], sources["ref_file"]
    meta = TTS_ENGINE_META[engine]
    if not _engine_available(meta):
        raise SettingsError(f"{meta['label']} 無法使用：{_engine_unavailable_reason(meta)}", extra={"missing_package": meta["module"]})
    speaking_rate: float | None = None
    locale = None
    if _voice_source(engine) == tts_section.VOICE_SOURCE_EDGE:
        if not ref_file:
            raise SettingsError("請先填寫 Edge TTS 聲線")
        locale = tts_section.edge_voice_locale(ref_file)
    elif _voice_source(engine) == tts_section.VOICE_SOURCE_GOOGLE:
        _require_google_credentials()
        speaking_rate = _parse_google_speaking_rate(params.get("speaking_rate", 1.0))
        if not ref_file:
            raise SettingsError("請選擇 Google Cloud TTS 聲線")
        locale = tts_section.google_voice_locale(ref_file) or "zh-TW"
        catalog = tts_section.list_google_voices(refresh=False)
        _validate_google_voice_choice(
            ref_file, locale=locale, catalog=catalog
        )
    elif _voice_source(engine) == tts_section.VOICE_SOURCE_MAGPIE:
        locale = next((code for code in LOCALES if tts_section.is_magpie_voice_for_locale(ref_file, code)), None)
        if locale is None:
            raise SettingsError("請選擇 MagpieTTS 聲線")
    return _preview_tts(
        config,
        engine=engine,
        ref_file=ref_file,
        tts=tts,
        text=PROFILE_PREVIEW_TEXTS[locale or "zh-TW"] if word is None else WORD_PREVIEW_TEXT.format(word.strip()),
        speaking_rate=speaking_rate,
        as_written=word is not None,
    )
