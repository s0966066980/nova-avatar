# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the Google Cloud Text-to-Speech engine."""

from __future__ import annotations

import base64
import io
from types import SimpleNamespace

import numpy as np
import pytest
import requests
import soundfile as sf

from nova_tts.engines import google as google_engine
from nova_tts.engines.google import GoogleCloudTTS, GoogleTtsUnavailable
from nova_tts.factory import create_tts_engine

pytestmark = pytest.mark.speech


class _Sink:
    def __init__(self):
        self.frames = []
        self.failed = []

    def put_audio_frame(self, samples, eventpoint):
        self.frames.append((np.asarray(samples, dtype=np.float32), dict(eventpoint)))
        return True

    def accepts_media(self, eventpoint, stage):
        return True

    def fragment_playback_committed(self, eventpoint):
        return True

    def fragment_playback_ended(self, eventpoint):
        return True

    def notify_fragment_synthesis_failed(self, eventpoint, reason):
        self.failed.append((dict(eventpoint), reason))

    def observe_tts_onset_preroll_ms(self, milliseconds):
        pass

    def observe_tts_retry(self, *, after_commit):
        pass

    def mark_stage_end(self, stage):
        pass


def _wav_b64(samples: np.ndarray, rate: int = 16000) -> str:
    buf = io.BytesIO()
    sf.write(buf, samples, rate, format="WAV", subtype="PCM_16")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _config(voice: str = "cmn-TW-Wavenet-A"):
    return SimpleNamespace(
        audio=SimpleNamespace(fps=50),
        tts=SimpleNamespace(type="googletts", ref_file=voice),
    )


def test_factory_builds_google_cloud_tts():
    engine = create_tts_engine("googletts", _config(), _Sink())
    assert isinstance(engine, GoogleCloudTTS)


def test_google_tts_key_reads_env_and_file(tmp_path, monkeypatch):
    monkeypatch.setattr(google_engine, "CONFIG_DIR", tmp_path)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_TTS_API_KEY", raising=False)
    assert google_engine.google_tts_key() == ""

    (tmp_path / "google_tts.env").write_text('NOVA_GOOGLE_TTS_API_KEY="FILE-SECRET"\n', "utf-8")
    assert google_engine.google_tts_key() == "FILE-SECRET"

    monkeypatch.setenv("NOVA_GOOGLE_TTS_API_KEY", "ENV-SECRET")
    assert google_engine.google_tts_key() == "ENV-SECRET"


def test_synthesize_posts_to_rest_api_and_emits_16khz_pcm(monkeypatch):
    monkeypatch.setenv("NOVA_GOOGLE_TTS_API_KEY", "test-api-key")
    tone = np.full(640, 0.25, dtype=np.float32)
    captured = {}

    class _Response:
        status_code = 200

        @staticmethod
        def json():
            return {"audioContent": _wav_b64(tone, 16000)}

    class _Session:
        def post(self, url, *, json, headers, timeout):
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            captured["timeout"] = timeout
            return _Response()

    sink = _Sink()
    engine = GoogleCloudTTS(_config("cmn-TW-Wavenet-B"), sink, session=_Session())
    engine.txt_to_audio(("**你好**！", {"turn_id": "t1"}))

    assert captured["url"] == google_engine.ENDPOINT
    assert captured["headers"]["X-Goog-Api-Key"] == "test-api-key"
    assert captured["json"]["input"]["text"] == "你好！"
    assert captured["json"]["voice"] == {"languageCode": "cmn-TW", "name": "cmn-TW-Wavenet-B"}
    assert captured["json"]["audioConfig"] == {"audioEncoding": "LINEAR16", "sampleRateHertz": 16000}
    assert len(sink.frames) == 2
    assert all(frame.shape == (320,) for frame, _ in sink.frames)


def test_missing_credentials_fails_with_clear_error_without_leaking_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(google_engine, "CONFIG_DIR", tmp_path)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_TTS_API_KEY", raising=False)
    monkeypatch.setattr(google_engine, "_bearer_token", lambda: "")

    sink = _Sink()
    engine = GoogleCloudTTS(_config(), sink)
    with pytest.raises(GoogleTtsUnavailable, match="尚未設定 Google Cloud TTS 金鑰"):
        engine.txt_to_audio(("你好", {"turn_id": "t1"}))
    assert sink.failed == [({"turn_id": "t1"}, "tts_exhausted_before_audio")]


def test_http_errors_and_network_errors_raise_google_tts_unavailable(monkeypatch):
    monkeypatch.setenv("NOVA_GOOGLE_TTS_API_KEY", "secret-key-value")

    class _UnauthorizedSession:
        def post(self, *args, **kwargs):
            return SimpleNamespace(status_code=403)

    engine = GoogleCloudTTS(_config(), _Sink(), session=_UnauthorizedSession())
    with pytest.raises(GoogleTtsUnavailable, match="金鑰無效或無權限") as exc_info:
        engine.txt_to_audio(("你好", {"turn_id": "t1"}))
    assert "secret-key-value" not in str(exc_info.value)

    class _TimeoutSession:
        def post(self, *args, **kwargs):
            raise requests.Timeout("timed out")

    engine = GoogleCloudTTS(_config(), _Sink(), session=_TimeoutSession())
    with pytest.raises(GoogleTtsUnavailable, match="連線失敗"):
        engine.txt_to_audio(("你好", {"turn_id": "t1"}))
