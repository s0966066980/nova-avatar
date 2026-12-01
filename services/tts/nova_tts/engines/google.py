# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Google Cloud Text-to-Speech engine over the REST API.

Reads the API key from the environment (``NOVA_GOOGLE_TTS_API_KEY`` or
``GOOGLE_TTS_API_KEY``) or the Git-ignored ``config/google_tts.env``, or falls
back to Application Default Credentials when ``google-auth`` is installed.
"""

from __future__ import annotations

import base64
import io
import os
from typing import Any, Callable

import numpy as np
import requests
import soundfile as sf

from nova_contracts.tts import strip_visual_markup
from nova_core.utils.logging import logger
from nova_core.utils.paths import CONFIG_DIR
from nova_tts.engines.prefetching import PrefetchingTTS
from nova_tts.voice_catalog import DEFAULT_GOOGLE_VOICE

ENDPOINT = "https://texttospeech.googleapis.com/v1/text:synthesize"
KEY_NAMES = ("NOVA_GOOGLE_TTS_API_KEY", "GOOGLE_TTS_API_KEY")
REQUEST_TIMEOUT = (5.0, 20.0)


class GoogleTtsUnavailable(RuntimeError):
    """Google Cloud TTS cannot synthesize; the message says what to fix."""


def google_tts_key() -> str:
    """The Google Cloud TTS API key from env or the Git-ignored ``config/google_tts.env``."""
    for name in KEY_NAMES:
        value = os.getenv(name, "").strip()
        if value:
            return value
    path = CONFIG_DIR / "google_tts.env"
    if path.is_symlink():
        return ""
    try:
        for line in path.read_text("utf-8").splitlines():
            name, _, content = line.partition("=")
            if name.strip() in KEY_NAMES:
                return content.strip().strip("\"'")
    except OSError:
        pass
    return ""


def _bearer_token() -> str:
    """Return an OAuth bearer token from ADC when ``google-auth`` is installed."""
    try:
        import google.auth
        from google.auth.transport.requests import Request
    except ImportError:
        return ""
    try:
        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        if not credentials.valid:
            credentials.refresh(Request())
        return str(credentials.token or "")
    except Exception as exc:
        logger.debug("Google ADC token lookup failed: %s", exc)
        return ""


def _language_code(voice_name: str) -> str:
    """Extract BCP-47 language code (e.g. ``cmn-TW`` or ``en-US``) from a Google voice ID."""
    parts = voice_name.split("-")
    if len(parts) >= 2 and parts[0] and parts[1]:
        return f"{parts[0]}-{parts[1]}"
    return "cmn-TW"


def _auth_headers() -> dict[str, str]:
    api_key = google_tts_key()
    if api_key:
        return {"X-Goog-Api-Key": api_key}
    token = _bearer_token()
    if token:
        return {"Authorization": f"Bearer {token}"}
    raise GoogleTtsUnavailable(
        "尚未設定 Google Cloud TTS 金鑰（請執行 services/tts/scripts/configure-google-tts.py "
        "或設定 NOVA_GOOGLE_TTS_API_KEY 環境變數）"
    )


def _decode_audio(audio_bytes: bytes, target_rate: int) -> np.ndarray:
    samples, rate = sf.read(io.BytesIO(audio_bytes), dtype="float32")
    samples = np.asarray(samples, dtype=np.float32)
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    if samples.size and rate != target_rate:
        import resampy

        samples = resampy.resample(samples, rate, target_rate).astype(np.float32, copy=False)
    return samples.reshape(-1)


class GoogleCloudTTS(PrefetchingTTS):
    """Speaks with Google Cloud Text-to-Speech via the REST API."""

    LOG_NAME = "googletts"

    def __init__(self, config, sink, *, session: requests.Session | None = None) -> None:
        super().__init__(config, sink)
        self._session = session or requests.Session()

    def _voice_name(self) -> str:
        configured = str(getattr(self.config.tts, "ref_file", "") or "").strip()
        return configured or DEFAULT_GOOGLE_VOICE

    def _synthesize_fragment(
        self, text: str, textevent: dict, alive: Callable[[], bool] | None = None
    ) -> np.ndarray:
        cleaned = strip_visual_markup(text)
        if not cleaned:
            return np.empty(0, dtype=np.float32)
        if alive is not None and not alive():
            return np.empty(0, dtype=np.float32)

        voice_name = self._voice_name()
        headers = {"Content-Type": "application/json; charset=utf-8", **_auth_headers()}
        body: dict[str, Any] = {
            "input": {"text": cleaned},
            "voice": {
                "languageCode": _language_code(voice_name),
                "name": voice_name,
            },
            "audioConfig": {
                "audioEncoding": "LINEAR16",
                "sampleRateHertz": self.sample_rate,
            },
        }
        try:
            response = self._session.post(ENDPOINT, json=body, headers=headers, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as exc:
            raise GoogleTtsUnavailable(f"Google Cloud TTS 連線失敗：{type(exc).__name__}") from exc

        if alive is not None and not alive():
            return np.empty(0, dtype=np.float32)

        if response.status_code in (401, 403):
            raise GoogleTtsUnavailable("Google Cloud TTS 金鑰無效或無權限")
        if response.status_code == 429:
            raise GoogleTtsUnavailable("Google Cloud TTS 請求過於頻繁，請稍後再試")
        if response.status_code >= 400:
            raise GoogleTtsUnavailable(f"Google Cloud TTS 請求失敗（HTTP {response.status_code}）")

        try:
            payload = response.json()
            audio_b64 = payload["audioContent"]
            audio_bytes = base64.b64decode(audio_b64)
        except Exception as exc:
            raise GoogleTtsUnavailable("Google Cloud TTS 回傳音訊格式無效") from exc

        return _decode_audio(audio_bytes, self.sample_rate)
