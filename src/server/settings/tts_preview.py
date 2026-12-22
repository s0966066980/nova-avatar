# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""TTS voice resolution, Google Cloud TTS validation, and audio preview synthesis."""
from __future__ import annotations

import base64
import math
from copy import deepcopy
from io import BytesIO
from typing import Any, Dict
import wave

from src.config.locale import (
    DEFAULT_MAGPIETTS_VOICE,
    EDGE_TTS_VOICE_IDS_BY_LOCALE,
    LOCALE_REGISTRY,
    LOCALE_SPECS,
    MELOTTS_VOICE_IDS_BY_LOCALE,
    VOICE_FIELDS,
    canonical_magpietts_voice,
    locale_for_edge_voice,
    locale_for_google_voice,
    locale_for_melotts_voice,
    normalize_locale,
    preview_text_for_voice,
    resolve_effective_tts_for_locale,
)
from src.server.settings.common import SettingsError, register_dep
from src.tts import google_auth
from src.tts.engines.google import (
    MAX_SPEAKING_RATE,
    MIN_SPEAKING_RATE,
    _is_usable_google_voice,
    classify_voice_tier,
    list_google_voices,
)


def _google_credentials_hint(cred_status: Dict[str, Any]) -> str:
    if cred_status.get("ready"):
        return f"已就緒（來源：{cred_status.get('source') or '伺服器端憑證'}）"
    if cred_status.get("configured"):
        source = cred_status.get("source") or "config/google_tts.env"
        msg = cred_status.get("message") or "請檢查 Service Account JSON"
        return f"憑證設定異常（來源：{source}）：{msg}"
    return (
        "請在伺服器端設定 config/google_tts.env（參考 config/google_tts.env.example）"
        "或設定 NOVA_GOOGLE_TTS_CREDENTIALS / GOOGLE_APPLICATION_CREDENTIALS 指向 Service Account JSON"
    )


def _resolve_google_voice_default(raw_voice: object, ref_file: str, *, locale: str) -> str:
    spec = LOCALE_REGISTRY[normalize_locale(locale)]
    candidate = str(raw_voice or "").strip()
    if _is_usable_google_voice(candidate) and candidate.startswith(spec.google_prefix):
        return candidate
    if _is_usable_google_voice(ref_file) and ref_file.startswith(spec.google_prefix):
        return ref_file
    return spec.default_google_voice


def _resolve_edge_voice_default(raw_voice: object, ref_file: str, *, locale: str) -> str:
    spec = LOCALE_REGISTRY[normalize_locale(locale)]
    candidate = str(raw_voice or "").strip()
    if candidate:
        return candidate
    if ref_file in EDGE_TTS_VOICE_IDS_BY_LOCALE[spec.code]:
        return ref_file
    return spec.default_edge_voice


def _resolve_melotts_voice_default(raw_voice: object, ref_file: str, *, locale: str) -> str:
    spec = LOCALE_REGISTRY[normalize_locale(locale)]
    allowed = MELOTTS_VOICE_IDS_BY_LOCALE[spec.code]
    candidate = str(raw_voice or "").strip()
    if candidate in allowed:
        return candidate
    if ref_file in allowed:
        return ref_file
    return spec.default_melotts_voice


def _resolve_neural_voice_default(
    raw_voice: object,
    ref_file: str,
    *,
    custom_voice_ids: set[str] | frozenset[str] = frozenset(),
) -> str:
    for item in (raw_voice, ref_file):
        candidate = str(item or "").strip()
        if candidate and candidate in custom_voice_ids:
            return candidate
    return ""


def _resolve_magpietts_voice_default(raw_voice: object, ref_file: str) -> str:
    for item in (raw_voice, ref_file):
        canonical = canonical_magpietts_voice(item)
        if canonical is not None:
            return canonical
    return DEFAULT_MAGPIETTS_VOICE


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
    spec = LOCALE_REGISTRY[normalize_locale(locale)]
    if not _is_usable_google_voice(voice) or not voice.startswith(spec.google_prefix):
        raise SettingsError(f"請選擇可用的 Google Cloud TTS {spec.zh_label}聲線（{spec.google_prefix}*）")
    known_ids = {item["id"] for item in catalog.get(spec.code, ())}
    tier = classify_voice_tier(voice)
    if voice not in known_ids and (catalog.get("source") == "api" or tier is None):
        raise SettingsError(f"無法辨識的 Google Cloud TTS {spec.zh_label}聲線：{voice}")


def _pick_preview_voice(
    resolved: dict[str, str],
    previous: dict[str, str],
    *,
    active_locale: str,
) -> str:
    active_field = LOCALE_REGISTRY[active_locale].voice_field
    changed = [
        spec.voice_field
        for spec in LOCALE_SPECS
        if resolved[spec.voice_field] != previous[spec.voice_field]
    ]
    if len(changed) == 1:
        return resolved[changed[0]]
    if active_field in changed:
        return resolved[active_field]
    if changed:
        return resolved[changed[0]]
    return resolved[active_field]


def _resolve_google_tts_settings(
    config,
    params: Dict[str, Any],
    *,
    ref_file: str,
    neural_override_locales: set[str] | frozenset[str] = frozenset(),
    validate_neural_voice=None,
) -> tuple[str, str, dict[str, str], float]:
    cred = google_auth.credentials_status()
    if not cred.get("ready"):
        raise SettingsError(
            f"Google Cloud TTS 憑證尚未就緒：{_google_credentials_hint(cred)}",
            status=400,
            extra={"reason": "google_credentials_not_ready"},
        )
    speaking_rate = _parse_google_speaking_rate(
        params.get("speaking_rate", getattr(config.tts, "speaking_rate", 1.0))
    )
    catalog = list_google_voices(refresh=False)
    conv = getattr(config, "conversation", None)
    locale = normalize_locale(getattr(conv, "locale", None))
    active_spec = LOCALE_REGISTRY[locale]
    prev_voices = {
        spec.voice_field: (
            str(getattr(conv, spec.voice_field, "") or "").strip()
            if spec.code in neural_override_locales
            else _resolve_google_voice_default(
                getattr(conv, spec.voice_field, None), "", locale=spec.code
            )
        )
        for spec in LOCALE_SPECS
    }
    has_voice_params = any(field in params for field in VOICE_FIELDS)

    if has_voice_params:
        resolved = dict(prev_voices)
        for spec in LOCALE_SPECS:
            if spec.voice_field in params:
                if spec.code in neural_override_locales and callable(validate_neural_voice):
                    resolved[spec.voice_field] = validate_neural_voice(params.get(spec.voice_field))
                else:
                    candidate = str(params.get(spec.voice_field) or "").strip()
                    _validate_google_voice_choice(candidate, locale=spec.code, catalog=catalog)
                    resolved[spec.voice_field] = candidate
            elif (
                spec.code == "zh-TW"
                and spec.code not in neural_override_locales
                and _is_usable_google_voice(ref_file)
                and ref_file.startswith(spec.google_prefix)
            ):
                resolved[spec.voice_field] = ref_file
        preview_ref_file = _pick_preview_voice(resolved, prev_voices, active_locale=locale)
        preview_locale = locale_for_google_voice(preview_ref_file) or locale
        if preview_locale not in neural_override_locales:
            _validate_google_voice_choice(preview_ref_file, locale=preview_locale, catalog=catalog)
        final_ref_file = resolved[active_spec.voice_field]
        return final_ref_file, preview_ref_file, resolved, speaking_rate

    if "ref_file" in params and ref_file:
        target_locale = locale_for_google_voice(ref_file)
        if target_locale is None:
            raise SettingsError("請選擇可用的 Google Cloud TTS 支援語系聲線")
        _validate_google_voice_choice(ref_file, locale=target_locale, catalog=catalog)
        resolved = dict(prev_voices)
        resolved[LOCALE_REGISTRY[target_locale].voice_field] = ref_file
        return ref_file, ref_file, resolved, speaking_rate

    final_ref_file = prev_voices[active_spec.voice_field]
    target_locale = locale_for_google_voice(final_ref_file) or locale
    _validate_google_voice_choice(final_ref_file, locale=target_locale, catalog=catalog)
    return final_ref_file, final_ref_file, prev_voices, speaking_rate


def _preview_wav_data_uri(wav_bytes: bytes) -> str:
    try:
        with wave.open(BytesIO(wav_bytes), "rb") as wf:
            has_audio = wf.getnframes() > 0
    except Exception:
        has_audio = False
    if not has_audio:
        raise SettingsError("TTS 試聽沒有產生音訊，請檢查服務與參考資料", status=502)
    return "data:audio/wav;base64," + base64.b64encode(wav_bytes).decode("ascii")


def _preview_tts(
    config,
    *,
    engine: str,
    ref_file: str,
    ref_text: str,
    tts_server: str,
    model: str,
    mode: str,
    language: str,
    speaker: str,
    instruct: str,
    device: str,
    speaking_rate: float = 1.0,
    variant: str = "",
    locale_overrides: Dict[str, Dict[str, str]] | None = None,
    preview_locale: str | None = None,
) -> str:
    """Run the real engine against a bounded phrase and return a WAV data URI."""
    pending = deepcopy(config)
    pending.tts.type = engine
    pending.tts.variant = variant
    pending.tts.locale_overrides = deepcopy(locale_overrides or {})
    pending.tts.ref_file = ref_file
    pending.tts.ref_text = ref_text or None
    pending.tts.tts_server = tts_server
    pending.tts.model = model
    pending.tts.mode = mode
    pending.tts.language = language
    pending.tts.speaker = speaker
    pending.tts.instruct = instruct
    pending.tts.device = device
    pending.tts.speaking_rate = speaking_rate

    conv_locale = normalize_locale(getattr(getattr(pending, "conversation", None), "locale", None))
    if isinstance(preview_locale, str) and preview_locale.strip():
        target_locale = normalize_locale(preview_locale, default=conv_locale)
        if hasattr(pending, "conversation"):
            pending.conversation.locale = target_locale
        preview_text = LOCALE_REGISTRY[target_locale].preview_text
    else:
        inferred = (
            locale_for_edge_voice(ref_file)
            or locale_for_google_voice(ref_file)
            or locale_for_melotts_voice(ref_file)
        )
        target_locale = inferred or conv_locale
        preview_text = preview_text_for_voice(ref_file)

    if pending.tts.locale_overrides:
        effective = resolve_effective_tts_for_locale(pending, target_locale, main_engine=engine)
        eff_engine = effective.type
        eff_variant = effective.variant
        if effective.overridden:
            eff_ref = (
                ref_file
                if preview_locale is not None
                else (effective.ref_file if effective.has_explicit_ref else "")
            )
        else:
            eff_ref = ref_file or effective.ref_file
    else:
        eff_engine = engine
        eff_variant = variant
        eff_ref = ref_file

    if eff_engine == "chatterbox":
        from src.tts.engines.chatterbox import synthesize_wav_bytes as chatterbox_synthesize_wav

        try:
            wav_bytes = chatterbox_synthesize_wav(
                preview_text,
                config=pending,
                variant=eff_variant or "multilingual",
                locale=target_locale,
                voice=eff_ref,
            )
        except Exception as exc:
            raise SettingsError(f"TTS 連線或試聽失敗: {exc}", status=502) from exc
        return _preview_wav_data_uri(wav_bytes)

    if eff_engine == "magpietts":
        from src.tts.engines.magpie import synthesize_wav_bytes as magpie_synthesize_wav

        try:
            wav_bytes = magpie_synthesize_wav(
                preview_text,
                config=pending,
                locale=target_locale,
                voice=eff_ref,
            )
        except Exception as exc:
            raise SettingsError(f"TTS 連線或試聽失敗: {exc}", status=502) from exc
        return _preview_wav_data_uri(wav_bytes)

    pending.tts.type = eff_engine
    pending.tts.variant = eff_variant
    pending.tts.locale_overrides = {}
    pending.tts.ref_file = eff_ref

    class PreviewSink:
        def __init__(self):
            self.frames = []

        def put_audio_frame(self, audio_chunk, datainfo=None):
            if sum(len(item) for item in self.frames) < 16000 * 5:
                self.frames.append(np.asarray(audio_chunk, dtype=np.float32))

    import numpy as np
    from src.tts.factory import create_tts_engine

    sink = PreviewSink()
    try:
        candidate = create_tts_engine(eff_engine, pending, sink)
        candidate.txt_to_audio((preview_text, {"preview": True, "locale": target_locale}))
    except Exception as exc:
        raise SettingsError(f"TTS 連線或試聽失敗: {exc}", status=502) from exc
    if not sink.frames:
        raise SettingsError("TTS 試聽沒有產生音訊，請檢查服務與參考資料", status=502)
    audio = np.concatenate(sink.frames)[: 16000 * 5]
    wav = BytesIO()
    import soundfile as sf

    sf.write(wav, audio, 16000, format="WAV", subtype="PCM_16")
    return "data:audio/wav;base64," + base64.b64encode(wav.getvalue()).decode("ascii")


register_dep("_preview_tts", _preview_tts)
