# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""TTS services for core tests, and Google Cloud TTS answers and credentials."""
from __future__ import annotations

import base64
import io
from unittest.mock import patch

import numpy as np

from nova_contracts.tts import TtsEngineSettings


def in_process_tts():
    """The real in-process TTS service; tests patch the layer's internals under it.

    For core tests whose behaviour (voice checks, previews)
    now happens behind ``TtsService``.
    """
    from nova_tts.adapter import InProcessTtsService

    return InProcessTtsService(TtsEngineSettings())


class FakeResponse:
    """What ``requests`` returns: a status code and a JSON body."""

    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        return self._payload


def wav_b64(samples: np.ndarray, rate: int = 16000) -> str:
    """``samples`` as the base64 WAV Google puts in ``audioContent``."""
    import soundfile

    buffer = io.BytesIO()
    soundfile.write(buffer, samples, rate, format="WAV", subtype="PCM_16")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def tone_wav_b64(seconds: float = 0.2) -> str:
    """A 440 Hz tone as ``wav_b64`` audio."""
    return wav_b64((0.35 * np.sin(2.0 * np.pi * 440.0 * np.arange(int(seconds * 16000)) / 16000)).astype(np.float32))


READY_CREDS = {
    "configured": True,
    "ready": True,
    "source": "file",
    "reason": "Google Cloud TTS server credentials are ready.",
    "error": None,
    "message": "Google Cloud TTS server credentials are ready.",
}
MISSING_CREDS = {
    "configured": False,
    "ready": False,
    "source": "none",
    "reason": "Google Cloud TTS server credentials are not configured.",
    "error": None,
    "message": "Google Cloud TTS server credentials are not configured.",
}


def google_credentials(status: dict):
    """Patch what the server's Google credentials report."""
    from nova_tts import google_auth

    return patch.object(google_auth, "credentials_status", return_value=status)
