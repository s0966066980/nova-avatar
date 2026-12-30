# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the Google Cloud TTS engine, voice catalog, and speaking_rate config."""

from __future__ import annotations

import base64
import io
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from src.config import overrides
from src.config.loader import dict_to_config
from src.config.schema import Config
from src.server.reply_streaming.channel import PlayableFragment
from src.server.reply_streaming.turn import TurnEnvelope
from src.tts import google_auth
from src.tts.factory import create_tts_engine

pytestmark = pytest.mark.speech


class _DummyParent:
    def __init__(self) -> None:
        self.frames: list[tuple[np.ndarray, dict]] = []
        self.stages: list[str] = []
        self.failures: list[tuple[dict, str]] = []

    def put_audio_frame(self, samples: np.ndarray, eventpoint: dict) -> None:
        self.frames.append((np.asarray(samples, dtype=np.float32).copy(), dict(eventpoint)))

    def mark_stage_end(self, name: str) -> None:
        self.stages.append(name)

    def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
        self.failures.append((dict(eventpoint), reason))


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


def _sine_wav_b64(duration_s: float = 0.2, sample_rate: int = 16000, freq: float = 440.0) -> str:
    n_samples = int(duration_s * sample_rate)
    t = np.linspace(0.0, duration_s, n_samples, endpoint=False, dtype=np.float32)
    pcm_float = 0.35 * np.sin(2.0 * np.pi * freq * t)
    pcm_i16 = np.clip(pcm_float * 32767.0, -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_i16.tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_tts_config_speaking_rate_defaults_and_persists_in_overrides() -> None:
    cfg = Config()
    assert cfg.tts.speaking_rate == pytest.approx(1.0)

    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Wavenet-A"
    cfg.tts.speaking_rate = 1.25

    with tempfile.TemporaryDirectory() as tmp:
        override_path = Path(tmp) / "runtime_overrides.yaml"
        with patch.object(overrides, "RUNTIME_OVERRIDES_FILE", override_path):
            overrides.persist_runtime_overrides(cfg)
            loaded = overrides.load_runtime_overrides()

    assert loaded["tts"]["speaking_rate"] == pytest.approx(1.25)
    restored = dict_to_config(loaded)
    assert restored.tts.speaking_rate == pytest.approx(1.25)


def test_factory_and_synthesize_fragment_emit_16khz_pcm_and_plain_text() -> None:
    from src.tts.engines import GoogleCloudTTS

    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "en-US-Chirp3-HD-Aoede"
    cfg.tts.speaking_rate = 1.35
    parent = _DummyParent()

    captured_requests: list[dict] = []
    audio_b64 = _sine_wav_b64(0.2, 16000)

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        captured_requests.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return _FakeResponse(200, {"audioContent": audio_b64})

    with patch.object(google_auth, "get_access_token", return_value="tok-123"), patch(
        "src.tts.engines.google.requests.Session.post", side_effect=_fake_post
    ):
        engine = create_tts_engine("googletts", cfg, parent)
        assert isinstance(engine, GoogleCloudTTS)

        fragment = PlayableFragment(
            envelope=TurnEnvelope(turn_id="turn-g1", generation=1, stage="tts", sequence=0),
            text="Hello from Google TTS!",
            estimated_seconds=1.0,
        )
        engine.synthesize_fragment(fragment, chunk_guard=lambda _seq: True)

    assert len(parent.failures) == 0
    assert len(captured_requests) == 1
    req = captured_requests[0]
    assert req["url"] == "https://texttospeech.googleapis.com/v1/text:synthesize"
    assert req["headers"]["Authorization"] == "Bearer tok-123"
    assert req["json"]["input"] == {"text": "Hello from Google TTS!"}
    assert "ssml" not in req["json"]["input"]
    assert req["json"]["voice"] == {
        "languageCode": "en-US",
        "name": "en-US-Chirp3-HD-Aoede",
    }
    assert req["json"]["audioConfig"] == {
        "audioEncoding": "LINEAR16",
        "sampleRateHertz": 16000,
        "speakingRate": pytest.approx(1.35),
    }

    assert len(parent.frames) > 0
    assert parent.stages[:2] == ["tts_pcm_available", "tts_first_pcm"]
    first_chunk, first_ep = parent.frames[0]
    last_chunk, last_ep = parent.frames[-1]
    assert first_chunk.shape == (320,)
    assert first_chunk.dtype == np.float32
    assert float(np.max(np.abs(first_chunk))) <= 1.0
    assert last_chunk.shape == (320,)
    assert first_ep["status"] == "start"
    assert first_ep["fragment_start"] is True
    assert first_ep["fragment_end"] is False
    assert last_ep["status"] == "end"
    assert last_ep["fragment_end"] is True


def test_txt_to_audio_uses_conversation_voice_fallback_when_ref_file_is_edge_default() -> None:
    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "zh-TW-HsiaoChenNeural"
    cfg.conversation.locale = "zh-TW"
    cfg.conversation.voice_zh_tw = "cmn-TW-Wavenet-B"
    parent = _DummyParent()

    captured_requests: list[dict] = []
    audio_b64 = _sine_wav_b64(0.16, 16000)

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        captured_requests.append(json)
        return _FakeResponse(200, {"audioContent": audio_b64})

    with patch.object(google_auth, "get_access_token", return_value="tok-tw"), patch(
        "src.tts.engines.google.requests.Session.post", side_effect=_fake_post
    ):
        engine = create_tts_engine("googletts", cfg, parent)
        engine.txt_to_audio(("你好，歡迎光臨！", {"welcome": True}))

    assert len(parent.failures) == 0
    assert len(captured_requests) == 1
    assert captured_requests[0]["voice"] == {
        "languageCode": "cmn-TW",
        "name": "cmn-TW-Wavenet-B",
    }
    assert len(parent.frames) > 0
    assert parent.frames[0][1]["status"] == "start"
    assert parent.frames[0][1]["text"] == "你好，歡迎光臨！"
    assert parent.frames[-1][1]["status"] == "end"


def test_401_retry_clears_token_cache_and_retries_once() -> None:
    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "en-US-Neural2-F"
    parent = _DummyParent()

    audio_b64 = _sine_wav_b64(0.16, 16000)
    post_calls: list[str] = []
    tokens_issued = ["expired-tok", "fresh-tok"]

    def _fake_get_token(*, force_refresh: bool = False, **_kwargs):
        return tokens_issued[1] if force_refresh else tokens_issued[0]

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        post_calls.append(headers["Authorization"])
        if len(post_calls) == 1:
            return _FakeResponse(401, {"error": {"code": 401, "message": "expired"}})
        return _FakeResponse(200, {"audioContent": audio_b64})

    with patch.object(google_auth, "get_access_token", side_effect=_fake_get_token), patch.object(
        google_auth, "clear_token_cache"
    ) as mock_clear, patch("src.tts.engines.google.requests.Session.post", side_effect=_fake_post):
        engine = create_tts_engine("googletts", cfg, parent)
        engine.txt_to_audio(
            ("Retry test", {"turn_id": "turn-401", "generation": 1, "fragment_sequence": 0})
        )

    mock_clear.assert_called_once()
    assert post_calls == ["Bearer expired-tok", "Bearer fresh-tok"]
    assert len(parent.failures) == 0
    assert len(parent.frames) > 0


def test_chunk_guard_and_discard_uncommitted_and_empty_audio_handling() -> None:
    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Standard-A"
    parent = _DummyParent()
    audio_b64 = _sine_wav_b64(0.24, 16000)

    with patch.object(google_auth, "get_access_token", return_value="tok"), patch(
        "src.tts.engines.google.requests.Session.post",
        return_value=_FakeResponse(200, {"audioContent": audio_b64}),
    ):
        engine = create_tts_engine("googletts", cfg, parent)

        frag1 = PlayableFragment(
            envelope=TurnEnvelope(turn_id="turn-c1", generation=1, stage="tts", sequence=0),
            text="測試中斷",
            estimated_seconds=0.5,
        )
        engine.synthesize_fragment(frag1, chunk_guard=lambda seq: seq < 2)
        assert len(parent.frames) == 2

        parent.frames.clear()
        frag2 = PlayableFragment(
            envelope=TurnEnvelope(turn_id="turn-c2", generation=1, stage="tts", sequence=0),
            text="測試捨棄",
            estimated_seconds=0.5,
        )
        engine.synthesize_fragment(
            frag2,
            chunk_guard=lambda _seq: True,
            discard_uncommitted=lambda: True,
        )
        assert len(parent.frames) == 0

    with patch.object(google_auth, "get_access_token", return_value="tok"), patch(
        "src.tts.engines.google.requests.Session.post",
        return_value=_FakeResponse(200, {"audioContent": ""}),
    ):
        engine = create_tts_engine("googletts", cfg, parent)
        frag3 = PlayableFragment(
            envelope=TurnEnvelope(turn_id="turn-empty", generation=1, stage="tts", sequence=0),
            text="空白音訊",
            estimated_seconds=0.5,
        )
        engine.synthesize_fragment(frag3, chunk_guard=lambda _seq: True)
        assert parent.failures[-1] == (
            {"turn_id": "turn-empty", "generation": 1, "fragment_sequence": 0},
            "tts_empty_audio",
        )


def test_decode_linear16_supports_raw_pcm_and_extra_riff_chunks() -> None:
    from src.tts.engines.google import decode_linear16_audio

    pcm = np.array([-32768, 0, 16384, 32767], dtype="<i2")
    raw_b64 = base64.b64encode(pcm.tobytes()).decode("ascii")
    decoded_raw = decode_linear16_audio(raw_b64, target_sample_rate=16000)
    np.testing.assert_allclose(decoded_raw, [-1.0, 0.0, 16384 / 32768.0, 32767 / 32768.0], atol=1e-6)

    junk_data = b"JUNK" + (4).to_bytes(4, "little") + b"ABCD"
    fmt_chunk = (
        b"fmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + (16000).to_bytes(4, "little")
        + (32000).to_bytes(4, "little")
        + (2).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
    )
    data_bytes = pcm.tobytes()
    data_chunk = b"data" + len(data_bytes).to_bytes(4, "little") + data_bytes
    riff_body = b"WAVE" + fmt_chunk + junk_data + data_chunk
    wav_bytes = b"RIFF" + len(riff_body).to_bytes(4, "little") + riff_body
    decoded_wav = decode_linear16_audio(base64.b64encode(wav_bytes).decode("ascii"), 16000)
    np.testing.assert_allclose(decoded_wav, decoded_raw, atol=1e-6)


def test_list_google_voices_static_fallback_when_unconfigured_or_network_fails() -> None:
    import requests as req_lib

    from src.tts.engines.google import clear_google_voices_cache, list_google_voices

    clear_google_voices_cache()

    with patch.object(
        google_auth,
        "credentials_status",
        return_value={"configured": False, "ready": False, "source": None, "error": None},
    ), patch(
        "src.tts.engines.google.requests.get",
        side_effect=AssertionError("should not call /v1/voices when credentials are not ready"),
    ):
        result = list_google_voices()

    assert result["source"] == "fallback"
    assert result["cached"] is False
    zh_ids = {v["id"] for v in result["zh-TW"]}
    en_ids = {v["id"] for v in result["en-US"]}
    assert {"cmn-TW-Standard-A", "cmn-TW-Standard-B", "cmn-TW-Standard-C"} <= zh_ids
    assert {"cmn-TW-Wavenet-A", "cmn-TW-Wavenet-B", "cmn-TW-Wavenet-C"} <= zh_ids
    assert any(v.startswith("en-US-Standard-") for v in en_ids)
    assert any(v.startswith("en-US-Wavenet-") for v in en_ids)
    assert any(v.startswith("en-US-Neural2-") for v in en_ids)

    clear_google_voices_cache()
    with patch.object(
        google_auth,
        "credentials_status",
        return_value={"configured": True, "ready": True, "source": "env:TEST", "error": None},
    ), patch.object(google_auth, "get_access_token", return_value="tok"), patch(
        "src.tts.engines.google.requests.get",
        side_effect=req_lib.ConnectionError("offline"),
    ):
        net_fail_result = list_google_voices()

    assert net_fail_result["source"] == "fallback"
    assert {v["id"] for v in net_fail_result["zh-TW"]} >= {"cmn-TW-Standard-A", "cmn-TW-Wavenet-A"}


def test_list_google_voices_fetches_caches_and_refreshes() -> None:
    from src.tts.engines.google import clear_google_voices_cache, list_google_voices

    clear_google_voices_cache()
    api_calls: list[dict] = []

    api_payload = {
        "voices": [
            {
                "languageCodes": ["cmn-TW"],
                "name": "cmn-TW-Standard-A",
                "ssmlGender": "FEMALE",
                "naturalSampleRateHertz": 24000,
            },
            {
                "languageCodes": ["en-US"],
                "name": "en-US-Chirp3-HD-Aoede",
                "ssmlGender": "FEMALE",
                "naturalSampleRateHertz": 24000,
            },
            {
                "languageCodes": ["ja-JP"],
                "name": "ja-JP-Standard-A",
                "ssmlGender": "FEMALE",
                "naturalSampleRateHertz": 24000,
            },
        ]
    }

    def _fake_get(url: str, *, headers=None, timeout=None):
        api_calls.append({"url": url, "headers": headers})
        return _FakeResponse(200, api_payload)

    clock_value = [1000.0]

    with patch.object(
        google_auth,
        "credentials_status",
        return_value={"configured": True, "ready": True, "source": "env:TEST", "error": None},
    ), patch.object(google_auth, "get_access_token", return_value="tok-v1"), patch(
        "src.tts.engines.google.requests.get", side_effect=_fake_get
    ), patch("src.tts.engines.google.time.monotonic", side_effect=lambda: clock_value[0]):
        first = list_google_voices()
        assert len(api_calls) == 1
        assert api_calls[0]["url"] == "https://texttospeech.googleapis.com/v1/voices"
        assert first["source"] == "api"
        assert first["cached"] is False
        assert [v["id"] for v in first["zh-TW"]] == ["cmn-TW-Standard-A"]
        assert [v["id"] for v in first["en-US"]] == ["en-US-Chirp3-HD-Aoede"]
        assert first["en-US"][0]["tier"] == "chirp3-hd"

        clock_value[0] = 1010.0
        second = list_google_voices(refresh=False)
        assert len(api_calls) == 1
        assert second["cached"] is True

        third = list_google_voices(refresh=True)
        assert len(api_calls) == 2
        assert third["cached"] is False

        clock_value[0] = 1500.0
        fourth = list_google_voices(refresh=False)
        assert len(api_calls) == 3
        assert fourth["cached"] is False


def test_flush_talk_cancels_in_flight_synthesis() -> None:
    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Standard-A"
    cfg.tts.speaking_rate = 9.9
    parent = _DummyParent()
    audio_b64 = _sine_wav_b64(0.2, 16000)

    captured_rates: list[float] = []
    engine_holder: list = []

    def _post_and_flush(url: str, *, headers=None, json=None, timeout=None):
        captured_rates.append(json["audioConfig"]["speakingRate"])
        engine_holder[0].flush_talk()
        return _FakeResponse(200, {"audioContent": audio_b64})

    with patch.object(google_auth, "get_access_token", return_value="tok"), patch(
        "src.tts.engines.google.requests.Session.post", side_effect=_post_and_flush
    ):
        engine = create_tts_engine("googletts", cfg, parent)
        engine_holder.append(engine)
        frag = PlayableFragment(
            envelope=TurnEnvelope(turn_id="turn-flush", generation=1, stage="tts", sequence=0),
            text="中斷測試",
            estimated_seconds=0.5,
        )
        engine.synthesize_fragment(frag, chunk_guard=lambda _seq: True)

    assert captured_rates == [pytest.approx(4.0)]
    assert len(parent.frames) == 0
    assert len(parent.failures) == 0


def test_parse_remote_voices_excludes_unprefixed_model_required_and_neural_voices() -> None:
    from src.tts.engines.google import _parse_remote_voices

    payload = {
        "voices": [
            {"languageCodes": ["cmn-TW"], "name": "cmn-TW-Standard-A", "ssmlGender": "FEMALE"},
            {"languageCodes": ["en-US"], "name": "Achernar", "ssmlGender": "FEMALE"},
            {"languageCodes": ["en-US"], "name": "Puck", "ssmlGender": "MALE"},
            {"languageCodes": ["en-US"], "name": "en-US-JennyNeural", "ssmlGender": "FEMALE"},
            {"languageCodes": ["en-US"], "name": "en-US-Chirp3-HD-Aoede", "ssmlGender": "FEMALE"},
            {"languageCodes": ["en-US"], "name": "en-US-Standard-C", "ssmlGender": "FEMALE"},
        ]
    }
    parsed = _parse_remote_voices(payload)
    assert [v["name"] for v in parsed["zh-TW"]] == ["cmn-TW-Standard-A"]
    assert [v["name"] for v in parsed["en-US"]] == ["en-US-Chirp3-HD-Aoede", "en-US-Standard-C"]


def test_clamp_speaking_rate_handles_non_finite_values():
    from src.tts.engines.google import clamp_speaking_rate

    assert clamp_speaking_rate(float("nan")) == 1.0
    assert clamp_speaking_rate(float("inf")) == 1.0
    assert clamp_speaking_rate(float("-inf")) == 1.0


def test_google_tts_close_closes_http_session():
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from src.tts.engines.google import GoogleCloudTTS

    engine = GoogleCloudTTS(
        SimpleNamespace(audio=SimpleNamespace(fps=50, sample_rate=16000)),
        SimpleNamespace(),
    )
    session = MagicMock()
    engine._http_session = session
    engine.close()
    session.close.assert_called_once()
    assert engine._http_session is None
