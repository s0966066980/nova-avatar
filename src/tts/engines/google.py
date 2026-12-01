# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Google Cloud Text-to-Speech runtime engine and bilingual voice catalog."""

from __future__ import annotations

import base64
import io
import threading
import time
import wave
from typing import Any, Callable, Optional

import numpy as np
import requests

from src.server.reply_streaming.channel import PlayableFragment
from src.tts import google_auth, google_quota
from src.tts.base import BaseTTS, State, sanitize_speech_text
from src.tts.google_quota import GoogleTTSQuotaExceededError, classify_voice_tier
from src.tts.pcm_emitter import TurnPCMEmitter
from src.utils.logging import logger

GOOGLE_TTS_SYNTHESIZE_URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
GOOGLE_TTS_VOICES_URL = "https://texttospeech.googleapis.com/v1/voices"

DEFAULT_VOICE_ZH_TW = "cmn-TW-Standard-A"
DEFAULT_VOICE_EN_US = "en-US-Standard-C"
MIN_SPEAKING_RATE = 0.25
MAX_SPEAKING_RATE = 4.0
DEFAULT_HTTP_TIMEOUT_SECONDS = 15.0
VOICE_CACHE_TTL_SECONDS = 300.0

STATIC_GOOGLE_VOICES: dict[str, tuple[dict[str, str], ...]] = {
    "zh-TW": (
        {"name": "cmn-TW-Standard-A", "language_code": "cmn-TW", "gender": "female"},
        {"name": "cmn-TW-Standard-B", "language_code": "cmn-TW", "gender": "male"},
        {"name": "cmn-TW-Standard-C", "language_code": "cmn-TW", "gender": "male"},
        {"name": "cmn-TW-Wavenet-A", "language_code": "cmn-TW", "gender": "female"},
        {"name": "cmn-TW-Wavenet-B", "language_code": "cmn-TW", "gender": "male"},
        {"name": "cmn-TW-Wavenet-C", "language_code": "cmn-TW", "gender": "male"},
    ),
    "en-US": (
        {"name": "en-US-Standard-A", "language_code": "en-US", "gender": "male"},
        {"name": "en-US-Standard-C", "language_code": "en-US", "gender": "female"},
        {"name": "en-US-Standard-D", "language_code": "en-US", "gender": "male"},
        {"name": "en-US-Standard-F", "language_code": "en-US", "gender": "female"},
        {"name": "en-US-Wavenet-A", "language_code": "en-US", "gender": "male"},
        {"name": "en-US-Wavenet-C", "language_code": "en-US", "gender": "female"},
        {"name": "en-US-Wavenet-D", "language_code": "en-US", "gender": "male"},
        {"name": "en-US-Wavenet-F", "language_code": "en-US", "gender": "female"},
        {"name": "en-US-Neural2-A", "language_code": "en-US", "gender": "male"},
        {"name": "en-US-Neural2-C", "language_code": "en-US", "gender": "female"},
        {"name": "en-US-Neural2-D", "language_code": "en-US", "gender": "male"},
        {"name": "en-US-Neural2-F", "language_code": "en-US", "gender": "female"},
    ),
}

_VOICE_CACHE_LOCK = threading.Lock()
_VOICE_CACHE: dict[str, Any] = {
    "expires_at": 0.0,
    "voices": None,
}


def clear_google_voices_cache() -> None:
    """Clear the in-memory Google Cloud TTS voice catalog cache."""
    with _VOICE_CACHE_LOCK:
        _VOICE_CACHE["expires_at"] = 0.0
        _VOICE_CACHE["voices"] = None


def _normalize_gender(raw_gender: object) -> str:
    value = str(raw_gender or "").strip().lower()
    if value in {"female", "male", "neutral"}:
        return value
    return "neutral"


def _format_voice_label(name: str, *, gender: str, tier: str) -> str:
    gender_label = {"female": "女聲", "male": "男聲"}.get(gender, "中性")
    return f"{name}（{gender_label} · {tier}）"


def _parse_remote_voices(payload: Any) -> dict[str, list[dict[str, str]]]:
    raw_list = payload.get("voices") if isinstance(payload, dict) else None
    if not isinstance(raw_list, list):
        return {"zh-TW": [], "en-US": []}

    grouped: dict[str, dict[str, dict[str, str]]] = {"zh-TW": {}, "en-US": {}}
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        lang_codes = [
            str(code).strip()
            for code in (item.get("languageCodes") or [])
            if str(code).strip()
        ]
        gender = _normalize_gender(item.get("ssmlGender"))

        if "cmn-TW" in lang_codes or name.startswith("cmn-TW-"):
            grouped["zh-TW"][name] = {
                "name": name,
                "language_code": "cmn-TW",
                "gender": gender,
            }
        elif "en-US" in lang_codes or name.startswith("en-US-"):
            grouped["en-US"][name] = {
                "name": name,
                "language_code": "en-US",
                "gender": gender,
            }

    return {
        locale: [entries[key] for key in sorted(entries)]
        for locale, entries in grouped.items()
    }


def _fetch_remote_voices(timeout_seconds: float = DEFAULT_HTTP_TIMEOUT_SECONDS) -> dict[str, list[dict[str, str]]]:
    for attempt in range(2):
        if attempt > 0:
            google_auth.clear_token_cache()
        token = google_auth.get_access_token(force_refresh=(attempt > 0))
        response = requests.get(
            GOOGLE_TTS_VOICES_URL,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout_seconds,
        )
        status_code = getattr(response, "status_code", None)
        if status_code == 401 and attempt == 0:
            continue
        if status_code != 200:
            raise RuntimeError(f"Google Cloud TTS voices fetch failed (HTTP {status_code})")
        return _parse_remote_voices(response.json())
    raise RuntimeError("Google Cloud TTS voices fetch failed after token refresh")


def _annotate_voices_with_quota(
    raw_voices: dict[str, Any],
    snapshot: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    tiers = snapshot.get("tiers") or {}
    allow_overage = bool(snapshot.get("allow_overage", False))
    annotated: dict[str, list[dict[str, Any]]] = {"zh-TW": [], "en-US": []}

    for locale in ("zh-TW", "en-US"):
        for entry in raw_voices.get(locale, ()):
            name = str(entry["name"])
            gender = _normalize_gender(entry.get("gender"))
            tier = classify_voice_tier(name)
            tier_info = tiers.get(tier) or {}
            annotated[locale].append(
                {
                    "id": name,
                    "name": name,
                    "label": _format_voice_label(name, gender=gender, tier=tier),
                    "locale": locale,
                    "language_code": str(entry.get("language_code") or language_code_from_voice(name)),
                    "gender": gender,
                    "tier": tier,
                    "free_limit": int(tier_info.get("free_limit", 0)),
                    "used": int(tier_info.get("used", 0)),
                    "remaining": int(tier_info.get("remaining", 0)),
                    "remaining_pct": float(tier_info.get("remaining_pct", 0.0)),
                    "warning_active": bool(tier_info.get("warning_active", False)),
                    "hard_stop_active": bool(tier_info.get("hard_stop_active", False)),
                    "manually_locked": bool(tier_info.get("manually_locked", False)),
                    "blocked": bool(tier_info.get("blocked", False)),
                    "allow_overage": allow_overage,
                }
            )
    return annotated


def list_google_voices(
    refresh: bool = False,
    *,
    ttl_seconds: float = VOICE_CACHE_TTL_SECONDS,
    timeout_seconds: float = DEFAULT_HTTP_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Return bilingual Google Cloud TTS voices with tier and live quota guard state."""
    cred_state = google_auth.credentials_status()
    raw_voices: dict[str, Any] | None = None
    source = "fallback"
    cached = False

    if cred_state.get("ready"):
        now = time.monotonic()
        if not refresh:
            with _VOICE_CACHE_LOCK:
                cached_voices = _VOICE_CACHE.get("voices")
                if cached_voices is not None and now < float(_VOICE_CACHE.get("expires_at", 0.0)):
                    raw_voices = cached_voices
                    source = "api"
                    cached = True

        if raw_voices is None:
            try:
                fetched = _fetch_remote_voices(timeout_seconds=timeout_seconds)
                if fetched.get("zh-TW") or fetched.get("en-US"):
                    with _VOICE_CACHE_LOCK:
                        _VOICE_CACHE["voices"] = fetched
                        _VOICE_CACHE["expires_at"] = time.monotonic() + max(0.0, float(ttl_seconds))
                    raw_voices = fetched
                    source = "api"
                    cached = False
            except Exception as exc:
                logger.warning("Falling back to static Google Cloud TTS voice catalog: %s", exc)

    if raw_voices is None:
        raw_voices = {
            locale: [dict(item) for item in items]
            for locale, items in STATIC_GOOGLE_VOICES.items()
        }
        source = "fallback"
        cached = False

    quota = google_quota.quota_snapshot()
    annotated = _annotate_voices_with_quota(raw_voices, quota)
    return {
        "zh-TW": annotated["zh-TW"],
        "en-US": annotated["en-US"],
        "source": source,
        "cached": cached,
    }


def _is_usable_google_voice(voice_name: str) -> bool:
    name = voice_name.strip()
    if not name or "-" not in name:
        return False
    # Ignore Edge TTS defaults such as zh-TW-HsiaoChenNeural / en-US-JennyNeural.
    if name.endswith("Neural"):
        return False
    return True


def language_code_from_voice(voice_name: str, *, default: str = "cmn-TW") -> str:
    """Derive BCP-47 languageCode (first two '-' segments) from a Google voice name."""
    parts = [part.strip() for part in str(voice_name or "").split("-") if part.strip()]
    if len(parts) >= 2:
        return f"{parts[0]}-{parts[1]}"
    return default


def clamp_speaking_rate(value: object) -> float:
    """Clamp speakingRate to Google Cloud TTS API bounds [0.25, 4.0]."""
    try:
        rate = 1.0 if value is None else float(value)
    except (TypeError, ValueError):
        rate = 1.0
    return max(MIN_SPEAKING_RATE, min(MAX_SPEAKING_RATE, rate))


def decode_linear16_audio(audio_b64: str, target_sample_rate: int = 16000) -> np.ndarray:
    """Decode base64 WAV or raw LINEAR16 PCM bytes to mono float32 in [-1, 1]."""
    if not audio_b64:
        return np.empty(0, dtype=np.float32)
    raw_bytes = base64.b64decode(audio_b64)
    if not raw_bytes:
        return np.empty(0, dtype=np.float32)

    sample_rate = target_sample_rate
    channels = 1
    sampwidth = 2
    pcm_bytes = raw_bytes

    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(raw_bytes), "rb") as wf:
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                sample_rate = wf.getframerate()
                pcm_bytes = wf.readframes(wf.getnframes())
        except wave.Error:
            # Fallback to stripping standard 44-byte WAV header if RIFF chunks are non-standard.
            pcm_bytes = raw_bytes[44:] if len(raw_bytes) > 44 else b""

    if not pcm_bytes or sampwidth != 2:
        if sampwidth != 2:
            raise ValueError(f"Unsupported LINEAR16 sample width: {sampwidth} bytes")
        return np.empty(0, dtype=np.float32)

    aligned_len = len(pcm_bytes) - (len(pcm_bytes) % (2 * max(1, channels)))
    if aligned_len <= 0:
        return np.empty(0, dtype=np.float32)
    samples = np.frombuffer(pcm_bytes[:aligned_len], dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1).astype(np.float32, copy=False)
    samples = np.clip(samples, -1.0, 1.0)

    if samples.size and sample_rate != target_sample_rate:
        import resampy

        samples = resampy.resample(samples, sample_rate, target_sample_rate).astype(
            np.float32, copy=False
        )
        samples = np.clip(samples, -1.0, 1.0)
    return samples


class GoogleCloudTTS(BaseTTS):
    """Runtime Google Cloud Text-to-Speech engine using REST v1 and quota guard."""

    def __init__(
        self,
        config,
        parent,
        *,
        timeout_seconds: float = DEFAULT_HTTP_TIMEOUT_SECONDS,
    ) -> None:
        super().__init__(config, parent)
        self._timeout_seconds = max(1.0, float(timeout_seconds))

    def _resolve_voice(self) -> tuple[str, str]:
        tts_cfg = getattr(self.config, "tts", None)
        conv_cfg = getattr(self.config, "conversation", None)
        locale = str(getattr(conv_cfg, "locale", "zh-TW") or "zh-TW").strip()

        ref_file = str(getattr(tts_cfg, "ref_file", "") or "").strip()
        if _is_usable_google_voice(ref_file):
            return ref_file, language_code_from_voice(ref_file)

        conv_key = "voice_en_us" if locale == "en-US" else "voice_zh_tw"
        conv_voice = str(getattr(conv_cfg, conv_key, "") or "").strip()
        if _is_usable_google_voice(conv_voice):
            return conv_voice, language_code_from_voice(conv_voice)

        fallback = DEFAULT_VOICE_EN_US if locale == "en-US" else DEFAULT_VOICE_ZH_TW
        return fallback, language_code_from_voice(fallback)

    def _synthesize_pcm(self, text: str) -> np.ndarray:
        voice_name, language_code = self._resolve_voice()
        speaking_rate = clamp_speaking_rate(
            getattr(getattr(self.config, "tts", None), "speaking_rate", 1.0)
        )
        payload = {
            "input": {"text": text},
            "voice": {
                "languageCode": language_code,
                "name": voice_name,
            },
            "audioConfig": {
                "audioEncoding": "LINEAR16",
                "sampleRateHertz": self.sample_rate,
                "speakingRate": speaking_rate,
            },
        }

        response = None
        for attempt in range(2):
            if self.state != State.RUNNING:
                return np.empty(0, dtype=np.float32)

            status = google_quota.reserve(voice_name, len(text))
            if status.get("warning_active"):
                logger.warning(
                    "Google Cloud TTS quota warning: tier=%s used=%s/%s (remaining=%.1f%%)",
                    status.get("tier"),
                    status.get("used"),
                    status.get("free_limit"),
                    float(status.get("remaining_pct", 0.0)),
                )

            if attempt > 0:
                google_auth.clear_token_cache()
            token = google_auth.get_access_token(force_refresh=(attempt > 0))
            response = requests.post(
                GOOGLE_TTS_SYNTHESIZE_URL,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json; charset=utf-8",
                },
                json=payload,
                timeout=self._timeout_seconds,
            )
            status_code = getattr(response, "status_code", None)
            if status_code == 401 and attempt == 0:
                logger.warning("Google Cloud TTS returned HTTP 401; refreshing OAuth2 token")
                continue
            if status_code != 200:
                raise RuntimeError(f"Google Cloud TTS synthesis failed (HTTP {status_code})")
            break

        if response is None:
            return np.empty(0, dtype=np.float32)
        data = response.json()
        audio_b64 = data.get("audioContent", "") if isinstance(data, dict) else ""
        return decode_linear16_audio(audio_b64, target_sample_rate=self.sample_rate)

    def _emit_synthesized(
        self,
        text: str,
        textevent: dict,
        *,
        chunk_guard: Optional[Callable[[int], bool]] = None,
        discard_uncommitted: Optional[Callable[[], bool]] = None,
    ) -> None:
        is_preview = bool(textevent.get("preview"))
        speech_text = sanitize_speech_text(text)
        if not speech_text:
            if is_preview:
                raise RuntimeError("Google Cloud TTS preview text is empty")
            self.notify_fragment_synthesis_failed(textevent, "tts_empty_audio")
            return
        if self.state != State.RUNNING or (
            discard_uncommitted is not None and discard_uncommitted()
        ):
            return

        samples = self._synthesize_pcm(speech_text)
        if self.state != State.RUNNING or (
            discard_uncommitted is not None and discard_uncommitted()
        ):
            return
        if samples.size == 0:
            if is_preview:
                raise RuntimeError("Google Cloud TTS returned empty audio")
            self.notify_fragment_synthesis_failed(textevent, "tts_empty_audio")
            return

        emitter = TurnPCMEmitter(
            self,
            speech_text,
            textevent,
            chunk_guard=chunk_guard,
        )
        slice_size = max(self.chunk * 4, 1280)
        for offset in range(0, samples.size, slice_size):
            if self.state != State.RUNNING or emitter.cancelled:
                return
            emitter.feed_pcm(samples[offset : offset + slice_size])
        if self.state == State.RUNNING and not emitter.cancelled:
            emitter.finish_pcm()
        if (
            not emitter.emitted
            and self.state == State.RUNNING
            and not emitter.cancelled
        ):
            if is_preview:
                raise RuntimeError("Google Cloud TTS returned silent audio")
            self.notify_fragment_synthesis_failed(textevent, "tts_empty_audio")

    def _execute_synthesis(
        self,
        text: str,
        textevent: dict,
        *,
        chunk_guard: Optional[Callable[[int], bool]] = None,
        discard_uncommitted: Optional[Callable[[], bool]] = None,
    ) -> None:
        is_preview = bool(textevent.get("preview"))
        try:
            self._emit_synthesized(
                text,
                textevent,
                chunk_guard=chunk_guard,
                discard_uncommitted=discard_uncommitted,
            )
        except GoogleTTSQuotaExceededError as exc:
            logger.warning(
                "Google Cloud TTS quota exceeded: tier=%s voice=%s reason=%s used=%s/%s",
                exc.tier,
                exc.voice_name,
                exc.reason,
                exc.used,
                exc.hard_stop_limit,
            )
            if is_preview:
                raise
            self.notify_fragment_synthesis_failed(
                textevent,
                "google_tts_quota_exceeded",
            )
        except Exception:
            logger.exception("Google Cloud TTS synthesis failed")
            if is_preview:
                raise
            self.notify_fragment_synthesis_failed(
                textevent,
                "tts_exhausted_before_audio",
            )

    def txt_to_audio(self, msg: tuple[str, dict]) -> None:
        text, raw_event = msg
        textevent = dict(raw_event or {})
        started_at = time.perf_counter()
        try:
            self._execute_synthesis(text, textevent)
        finally:
            logger.info(
                "-------google tts total time:%.4fs",
                time.perf_counter() - started_at,
            )

    def synthesize_fragment(
        self,
        fragment: PlayableFragment,
        *,
        chunk_guard: Callable[[int], bool],
        retry_budget=None,
        fragment_committed=None,
        discard_uncommitted: Optional[Callable[[], bool]] = None,
    ) -> None:
        """Synchronously synthesize one fenced fragment into 20ms PCM frames."""
        del retry_budget, fragment_committed
        envelope = fragment.envelope
        textevent = {
            "turn_id": envelope.turn_id,
            "generation": envelope.generation,
            "fragment_sequence": envelope.sequence,
        }
        self._execute_synthesis(
            fragment.text,
            textevent,
            chunk_guard=chunk_guard,
            discard_uncommitted=discard_uncommitted,
        )
