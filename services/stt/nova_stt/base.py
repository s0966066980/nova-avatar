# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""What every speech recognizer shares: one-time loading, warm-up and the entry point."""
from __future__ import annotations

import os
import tempfile
import time
from abc import ABC, abstractmethod
from io import BytesIO
from threading import RLock
from typing import Any

import numpy as np
import soundfile as sf

from nova_core.utils.logging import logger

# Languages "auto" recognition always chooses between, beside the conversation's
# own. Visitors switch language within one conversation, so speech turns detect
# rather than follow the locale (Q24).
SPEECH_LANGUAGES = ("zh", "en")
WARM_UP_SAMPLE_RATE = 16000


def silent_wav(seconds: float = 1.0) -> bytes:
    """A silent recording to run inference on before anyone speaks."""
    wav = BytesIO()
    sf.write(wav, np.zeros(round(seconds * WARM_UP_SAMPLE_RATE), dtype=np.float32), WARM_UP_SAMPLE_RATE,
             format="WAV", subtype="PCM_16")
    return wav.getvalue()


class BaseASR(ABC):
    """A recognizer. Engines implement ``_load_model`` and ``_transcribe``.

    Results are dictionaries with ``text`` and, when known, ``language`` and
    ``confidence``.
    """

    # Whether ``_transcribe`` takes ``language`` and ``conversation_language``.
    supports_language_options = False

    def __init__(self) -> None:
        self.language = "zh"
        self._initialized = False
        self._prewarmed = False
        self._ready_lock = RLock()
        logger.info("[ASR] 初始化 %s", type(self).__name__)

    @abstractmethod
    def _load_model(self) -> None:
        """Load the model; called once."""

    @abstractmethod
    def _transcribe(self, audio_path: str, **options: Any) -> dict[str, Any]:
        """Recognize one audio file."""

    def ensure_ready(self) -> None:
        """Load the recognizer once so connection setup can fail before listening starts."""
        with self._ready_lock:
            if not self._initialized:
                self._load_model()
                self._initialized = True

    def prewarm(self) -> None:
        """Run the real inference path once; no utterance or history is created."""
        with self._ready_lock:
            self.ensure_ready()
            if self._prewarmed:
                return
            started = time.perf_counter()
            self._warm_up()
            # Failed warmups remain retryable at session preparation.
            self._prewarmed = True
            logger.info("[ASR] inference prewarm ready engine=%s elapsed=%.3fs",
                        type(self).__name__, time.perf_counter() - started)

    def _warm_up(self) -> None:
        self.transcribe(silent_wav())

    def transcribe(self, audio_bytes: bytes, *, language: str | None = None,
                   conversation_language: str = "zh") -> dict[str, Any]:
        """Recognize one encoded recording."""
        self.ensure_ready()
        options: dict[str, Any] = {}
        if self.supports_language_options:
            options = {"language": language, "conversation_language": conversation_language}
        result = self._transcribe_bytes(audio_bytes, **options)
        logger.info("[ASR] transcription completed language=%s", result.get("language", "unknown"))
        return result

    def _transcribe_bytes(self, audio_bytes: bytes, **options: Any) -> dict[str, Any]:
        """Through a temporary file; engines that decode in memory override this."""
        path = self._save_temp_audio(audio_bytes)
        try:
            return self._transcribe(path, **options)
        finally:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                logger.warning("[ASR] 清理臨時檔案失敗: %s", exc)

    @staticmethod
    def _save_temp_audio(audio_bytes: bytes) -> str:
        """Write the recording as WAV, or unchanged when libsndfile cannot read it."""
        try:
            samples, sample_rate = sf.read(BytesIO(audio_bytes))
        except Exception as exc:
            logger.warning("[ASR] 音訊格式轉換失敗，儲存原始格式: %s", exc)
            with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as file:
                file.write(audio_bytes)
            return file.name
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as file:
            sf.write(file, samples, sample_rate, format="WAV")
        return file.name


__all__ = ["BaseASR", "SPEECH_LANGUAGES"]
