# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the Google Cloud Text-to-Speech engine, voice catalog, and adapters."""

from __future__ import annotations

import base64
import io
import threading
import time
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
import requests
import soundfile as sf

from nova_tts import google_auth, google_quota
from nova_tts.engines import google as google_engine
from nova_tts.engines.google import (
    GoogleCloudTTS,
    GoogleTtsUnavailable,
    clamp_speaking_rate,
    clear_google_voices_cache,
    decode_linear16_audio,
    is_usable_google_voice,
    language_code_from_voice,
    list_google_voices,
)
from nova_tts.engines.prefetching import PrefetchingTTS
from nova_tts.factory import create_tts_engine
from nova_tts.google_auth import GoogleAuthError
from nova_tts.google_quota import GoogleTTSQuotaExceededError, GoogleTTSQuotaGuard

pytestmark = pytest.mark.speech


class _Sink:
    def __init__(self) -> None:
        self.frames: list[tuple[np.ndarray, dict]] = []
        self.failed: list[tuple[dict, str]] = []
        self.stages: list[str] = []

    def put_audio_frame(self, samples: np.ndarray, eventpoint: dict) -> bool:
        self.frames.append((np.asarray(samples, dtype=np.float32).copy(), dict(eventpoint)))
        return True

    def accepts_media(self, eventpoint: dict, stage: str) -> bool:
        return True

    def fragment_playback_committed(self, eventpoint: dict) -> bool:
        return True

    def fragment_playback_ended(self, eventpoint: dict) -> bool:
        return True

    def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
        self.failed.append((dict(eventpoint), reason))

    def observe_tts_onset_preroll_ms(self, milliseconds: float) -> None:
        pass

    def observe_tts_retry(self, *, after_commit: bool) -> None:
        pass

    def mark_stage_end(self, stage: str) -> None:
        self.stages.append(stage)


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


def _wav_b64(samples: np.ndarray, rate: int = 16000) -> str:
    buf = io.BytesIO()
    sf.write(buf, samples, rate, format="WAV", subtype="PCM_16")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _sine_wav_b64(duration_s: float = 0.2, sample_rate: int = 16000, freq: float = 440.0) -> str:
    n_samples = int(duration_s * sample_rate)
    t = np.linspace(0.0, duration_s, n_samples, endpoint=False, dtype=np.float32)
    pcm = 0.35 * np.sin(2.0 * np.pi * freq * t)
    return _wav_b64(pcm.astype(np.float32), sample_rate)


def _config(
    voice: str = "cmn-TW-Wavenet-A",
    *,
    speaking_rate: float = 1.0,
    conversation: SimpleNamespace | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        audio=SimpleNamespace(fps=50),
        tts=SimpleNamespace(type="googletts", ref_file=voice, speaking_rate=speaking_rate),
        conversation=conversation,
    )


def test_factory_builds_google_cloud_tts() -> None:
    engine = create_tts_engine("googletts", _config(), _Sink())
    assert isinstance(engine, GoogleCloudTTS)
    assert isinstance(engine, PrefetchingTTS)


def test_synthesize_posts_with_api_key_and_speaking_rate_and_records_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
    monkeypatch.setattr(google_auth, "get_project_root", lambda: tmp_path)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_API_KEY", "test-api-key")

    tone = np.full(640, 0.25, dtype=np.float32)
    captured: dict = {}

    class _Session:
        def post(self, url, *, json, headers, timeout):
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            captured["timeout"] = timeout
            return _FakeResponse(200, {"audioContent": _wav_b64(tone, 16000)})

    sink = _Sink()
    engine = GoogleCloudTTS(_config("cmn-TW-Wavenet-B", speaking_rate=1.35), sink, session=_Session())
    engine.txt_to_audio(("**你好**！", {"turn_id": "t1"}))

    assert captured["url"] == google_engine.ENDPOINT
    assert captured["headers"]["X-Goog-Api-Key"] == "test-api-key"
    assert captured["json"]["input"] == {"text": "你好！"}
    assert captured["json"]["voice"] == {"languageCode": "cmn-TW", "name": "cmn-TW-Wavenet-B"}
    assert captured["json"]["audioConfig"] == {
        "audioEncoding": "LINEAR16",
        "sampleRateHertz": 16000,
        "speakingRate": pytest.approx(1.35),
    }
    assert len(sink.frames) == 2
    assert all(frame.shape == (320,) for frame, _ in sink.frames)
    assert guard.quota_snapshot()["tiers"]["wavenet"]["used"] == len("你好！")


def test_synthesize_uses_bearer_auth_and_conversation_voice_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
    monkeypatch.setattr(
        google_auth,
        "auth_headers",
        lambda **_kw: {"Authorization": "Bearer sa-token-123"},
    )

    conv = SimpleNamespace(
        locale="en-US",
        voice_zh_tw="cmn-TW-Standard-A",
        voice_en_us="en-US-Chirp3-HD-Aoede",
    )
    cfg = _config("zh-TW-HsiaoChenNeural", speaking_rate=9.9, conversation=conv)
    captured: list[dict] = []

    class _Session:
        def post(self, url, *, json, headers, timeout):
            captured.append({"url": url, "json": json, "headers": headers})
            return _FakeResponse(200, {"audioContent": _sine_wav_b64(0.16, 16000)})

    sink = _Sink()
    engine = GoogleCloudTTS(cfg, sink, session=_Session())
    engine.txt_to_audio(("Hello world", {"turn_id": "t-en"}))

    assert len(captured) == 1
    assert captured[0]["headers"]["Authorization"] == "Bearer sa-token-123"
    assert captured[0]["json"]["voice"] == {
        "languageCode": "en-US",
        "name": "en-US-Chirp3-HD-Aoede",
    }
    assert captured[0]["json"]["audioConfig"]["speakingRate"] == pytest.approx(4.0)
    assert guard.quota_snapshot()["tiers"]["chirp3-hd"]["used"] == len("Hello world")


def test_failed_http_does_not_charge_quota_and_prefetch_preserves_quota_failure_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
    monkeypatch.setattr(google_auth, "auth_headers", lambda **_kw: {"X-Goog-Api-Key": "k"})

    class _FailingSession:
        def post(self, *args, **kwargs):
            return _FakeResponse(500, {"error": "server error"})

    sink = _Sink()
    engine = GoogleCloudTTS(_config("cmn-TW-Standard-A"), sink, session=_FailingSession())
    with pytest.raises(GoogleTtsUnavailable, match="HTTP 500"):
        engine.txt_to_audio(("不應扣額度", {"turn_id": "t-500"}))
    assert guard.quota_snapshot()["tiers"]["standard"]["used"] == 0
    assert sink.failed == [({"turn_id": "t-500"}, "tts_exhausted_before_audio")]

    # Hard stop reached -> txt_to_audio and PrefetchingTTS._emission_loop report google_tts_quota_exceeded
    guard.reserve("cmn-TW-Standard-A", 3_800_000)
    sink2 = _Sink()
    engine2 = GoogleCloudTTS(_config("cmn-TW-Standard-A"), sink2, session=_FailingSession())
    with pytest.raises(GoogleTTSQuotaExceededError):
        engine2.txt_to_audio(("超額", {"turn_id": "t-q1"}))
    assert sink2.failed[-1] == ({"turn_id": "t-q1"}, "google_tts_quota_exceeded")

    # Background prefetching thread (_emission_loop) also forwards failure_reason
    sink3 = _Sink()
    engine3 = GoogleCloudTTS(_config("cmn-TW-Standard-A"), sink3, session=_FailingSession())
    quit_event = threading.Event()
    engine3.render(quit_event)
    try:
        engine3.put_msg_txt("背景超額", {"turn_id": "t-q2"})
        deadline = time.monotonic() + 3.0
        while not sink3.failed and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        quit_event.set()
    assert sink3.failed == [({"turn_id": "t-q2"}, "google_tts_quota_exceeded")]


def test_missing_credentials_and_http_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
    monkeypatch.setattr(google_auth, "get_project_root", lambda: tmp_path)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_TTS_API_KEY", raising=False)
    monkeypatch.setattr(google_auth, "_adc_bearer_token", lambda: "")

    sink = _Sink()
    engine = GoogleCloudTTS(_config(), sink)
    with pytest.raises(GoogleAuthError, match="尚未設定 Google Cloud TTS"):
        engine.txt_to_audio(("你好", {"turn_id": "t1"}))
    assert sink.failed == [({"turn_id": "t1"}, "google_credentials_not_ready")]

    monkeypatch.setenv("NOVA_GOOGLE_TTS_API_KEY", "secret-key-value")

    class _UnauthorizedSession:
        def post(self, *args, **kwargs):
            return SimpleNamespace(status_code=403)

    engine = GoogleCloudTTS(_config(), _Sink(), session=_UnauthorizedSession())
    with pytest.raises(GoogleTtsUnavailable, match="無效或無權限") as exc_info:
        engine.txt_to_audio(("你好", {"turn_id": "t1"}))
    assert "secret-key-value" not in str(exc_info.value)

    class _TimeoutSession:
        def post(self, *args, **kwargs):
            raise requests.Timeout("timed out")

    engine = GoogleCloudTTS(_config(), _Sink(), session=_TimeoutSession())
    with pytest.raises(GoogleTtsUnavailable, match="連線失敗"):
        engine.txt_to_audio(("你好", {"turn_id": "t1"}))



def test_401_retry_refreshes_bearer_token_and_respects_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)

    audio_b64 = _sine_wav_b64(0.16, 16000)
    post_calls: list[str] = []
    tokens = ["expired-tok", "fresh-tok"]

    monkeypatch.setattr(
        google_auth,
        "auth_headers",
        lambda *, force_refresh=False, **_kw: {
            "Authorization": f"Bearer {tokens[1] if force_refresh else tokens[0]}"
        },
    )

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        del url, json, timeout
        post_calls.append(headers["Authorization"])
        if len(post_calls) == 1:
            return _FakeResponse(401, {"error": {"code": 401}})
        return _FakeResponse(200, {"audioContent": audio_b64})

    with patch.object(google_auth, "clear_token_cache") as mock_clear, patch(
        "nova_tts.engines.google.requests.post", side_effect=_fake_post
    ):
        sink = _Sink()
        engine = create_tts_engine("googletts", _config("en-US-Neural2-F"), sink)
        engine.txt_to_audio(("Retry test", {"turn_id": "turn-401"}))

    mock_clear.assert_called_once()
    assert post_calls == ["Bearer expired-tok", "Bearer fresh-tok"]
    assert len(sink.failed) == 0
    assert len(sink.frames) > 0
    # Only the successful attempt is billed
    assert guard.quota_snapshot()["tiers"]["neural2"]["used"] == len("Retry test")

    # 401 retry must NOT send second HTTP request if quota was filled before retry
    guard2 = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota2.json")
    guard2.reserve("cmn-TW-Standard-A", 3_799_995)
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard2)
    post_count = [0]

    def _post_401_and_fill(url: str, *, headers=None, json=None, timeout=None):
        del url, headers, json, timeout
        post_count[0] += 1
        guard2.record_usage("cmn-TW-Standard-A", 5)
        return _FakeResponse(401, {"error": {"code": 401}})

    sink2 = _Sink()
    with patch.object(google_auth, "clear_token_cache"), patch(
        "nova_tts.engines.google.requests.post", side_effect=_post_401_and_fill
    ):
        engine2 = create_tts_engine("googletts", _config("cmn-TW-Standard-A"), sink2)
        with pytest.raises(GoogleTTSQuotaExceededError):
            engine2.txt_to_audio(("12345", {"turn_id": "turn-401-q"}))
    assert post_count[0] == 1
    assert sink2.failed == [({"turn_id": "turn-401-q"}, "google_tts_quota_exceeded")]


def test_decode_linear16_supports_raw_pcm_extra_riff_chunks_and_resampling() -> None:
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

    assert clamp_speaking_rate(0.1) == pytest.approx(0.25)
    assert clamp_speaking_rate(10.0) == pytest.approx(4.0)
    assert clamp_speaking_rate("bad") == pytest.approx(1.0)
    assert clamp_speaking_rate(True) == pytest.approx(1.0)
    assert is_usable_google_voice("cmn-TW-Wavenet-A") is True
    assert is_usable_google_voice("zh-TW-HsiaoChenNeural") is False
    assert language_code_from_voice("en-US-Neural2-F") == "en-US"


def test_list_google_voices_static_fallback_and_live_cache_with_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    guard.reserve("en-US-Neural2-F", 950_000)
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)

    # Unconfigured -> static fallback with live quota state
    with patch.object(
        google_auth,
        "credentials_status",
        return_value={"configured": False, "ready": False, "source": "none", "reason": "none"},
    ), patch(
        "nova_tts.engines.google.requests.get",
        side_effect=AssertionError("should not call /v1/voices when credentials are not ready"),
    ):
        fallback = list_google_voices()

    assert fallback["source"] == "fallback"
    assert fallback["cached"] is False
    neural_voice = next(v for v in fallback["en-US"] if v["tier"] == "neural2")
    assert neural_voice["blocked"] is True
    assert neural_voice["hard_stop_active"] is True
    std_voice = next(v for v in fallback["zh-TW"] if v["id"] == "cmn-TW-Standard-A")
    assert std_voice["blocked"] is False

    # Configured -> fetches /v1/voices, caches 300s, refreshes when requested
    clear_google_voices_cache()
    api_calls: list[dict] = []
    api_payload = {
        "voices": [
            {"languageCodes": ["cmn-TW"], "name": "cmn-TW-Standard-A", "ssmlGender": "FEMALE"},
            {"languageCodes": ["en-US"], "name": "en-US-Chirp3-HD-Aoede", "ssmlGender": "FEMALE"},
            {"languageCodes": ["ja-JP"], "name": "ja-JP-Standard-A", "ssmlGender": "FEMALE"},
        ]
    }

    def _fake_get(url: str, *, headers=None, timeout=None):
        del timeout
        api_calls.append({"url": url, "headers": headers})
        return _FakeResponse(200, api_payload)

    clock_value = [1000.0]
    with patch.object(
        google_auth,
        "credentials_status",
        return_value={"configured": True, "ready": True, "source": "env", "reason": "ok"},
    ), patch.object(
        google_auth, "auth_headers", return_value={"Authorization": "Bearer tok-v1"}
    ), patch("nova_tts.engines.google.requests.get", side_effect=_fake_get), patch(
        "nova_tts.engines.google.time.monotonic", side_effect=lambda: clock_value[0]
    ):
        first = list_google_voices()
        assert len(api_calls) == 1
        assert first["source"] == "api"
        assert first["cached"] is False
        assert [v["id"] for v in first["zh-TW"]] == ["cmn-TW-Standard-A"]
        assert [v["id"] for v in first["en-US"]] == ["en-US-Chirp3-HD-Aoede"]
        assert first["en-US"][0]["blocked"] is False

        guard.reserve("en-US-Chirp3-HD-Aoede", 950_000)
        clock_value[0] = 1010.0
        second = list_google_voices(refresh=False)
        assert len(api_calls) == 1
        assert second["cached"] is True
        assert second["en-US"][0]["blocked"] is True

        third = list_google_voices(refresh=True)
        assert len(api_calls) == 2
        assert third["cached"] is False

        clock_value[0] = 1500.0
        fourth = list_google_voices(refresh=False)
        assert len(api_calls) == 3
        assert fourth["cached"] is False

    # 401 on /v1/voices triggers Bearer token refresh once
    clear_google_voices_cache()
    get_auths: list[str] = []

    def _fake_get_401_then_ok(url: str, *, headers=None, timeout=None):
        del url, timeout
        get_auths.append(headers["Authorization"])
        if len(get_auths) == 1:
            return _FakeResponse(401, {"error": {"code": 401}})
        return _FakeResponse(200, api_payload)

    with patch.object(
        google_auth,
        "credentials_status",
        return_value={"configured": True, "ready": True, "source": "env", "reason": "ok"},
    ), patch.object(
        google_auth,
        "auth_headers",
        side_effect=lambda *, force_refresh=False, **_kw: {
            "Authorization": f"Bearer {'fresh-v' if force_refresh else 'stale-v'}"
        },
    ), patch.object(google_auth, "clear_token_cache") as mock_clear, patch(
        "nova_tts.engines.google.requests.get", side_effect=_fake_get_401_then_ok
    ):
        refreshed = list_google_voices(refresh=True)
    mock_clear.assert_called_once()
    assert get_auths == ["Bearer stale-v", "Bearer fresh-v"]
    assert refreshed["source"] == "api"



def test_config_section_exposes_speaking_rate_and_google_helpers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nova_tts import config_section

    cfg = config_section.TTSConfig(type="googletts", ref_file="cmn-TW-Standard-A", speaking_rate=1.4)
    voice_dto = config_section.voice(cfg)
    assert voice_dto.engine == "googletts"
    assert voice_dto.voice == "cmn-TW-Standard-A"
    assert voice_dto.speaking_rate == pytest.approx(1.4)

    assert config_section.clamp_google_speaking_rate(0.1) == pytest.approx(0.25)
    assert config_section.is_usable_google_voice("cmn-TW-Wavenet-A") is True
    assert config_section.is_usable_google_voice("zh-TW-HsiaoChenNeural") is False
    assert config_section.is_google_zh_tw_voice("cmn-TW-Wavenet-A") is True
    assert config_section.is_google_zh_tw_voice("en-US-Neural2-F") is False
    assert config_section.is_google_zh_tw_voice("zh-TW-HsiaoChenNeural") is False
    assert config_section.is_google_en_us_voice("en-US-Neural2-F") is True
    assert config_section.is_google_en_us_voice("en-US-JennyNeural") is False
    assert config_section.is_google_en_us_voice("cmn-TW-Standard-A") is False
    assert config_section.resolve_google_bilingual_voices(
        zh_tw=("zh-TW-HsiaoChenNeural", "cmn-TW-Wavenet-B"),
        en_us=("en-US-JennyNeural", ""),
    ) == ("cmn-TW-Wavenet-B", config_section.DEFAULT_GOOGLE_EN_US_VOICE)

    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
    monkeypatch.setattr(
        google_auth,
        "credentials_status",
        lambda **_kw: {"configured": False, "ready": False, "source": "none", "reason": "not configured"},
    )
    with pytest.raises(config_section.GoogleAuthError):
        config_section.check_google_voice_ready("cmn-TW-Standard-A")

    monkeypatch.setattr(
        google_auth,
        "credentials_status",
        lambda **_kw: {"configured": True, "ready": True, "source": "env", "reason": "ready"},
    )
    assert config_section.check_google_voice_ready("cmn-TW-Standard-A")["tier"] == "standard"

    guard.reserve("cmn-TW-Standard-A", 3_800_000)
    with pytest.raises(config_section.GoogleTTSQuotaExceededError):
        config_section.check_google_voice_ready("cmn-TW-Standard-A")

    snap = config_section.google_quota_snapshot()
    assert snap["tiers"]["standard"]["blocked"] is True
    updated = config_section.update_google_quota_settings(allow_overage=True)
    assert updated["allow_overage"] is True


def test_adapter_passes_speaking_rate_and_maps_google_auth_and_quota_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nova_contracts.tts import (
        FragmentEnvelope,
        PlayableFragment,
        SynthesisRequest,
        TtsEngineSettings,
        TtsError,
        TtsVoice,
        VoicePreparation,
    )
    from nova_tts.adapter import InProcessTtsService

    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
    monkeypatch.setattr(
        google_auth,
        "credentials_status",
        lambda **_kw: {"configured": False, "ready": False, "source": "none", "reason": "missing creds"},
    )

    tts = InProcessTtsService(TtsEngineSettings(frames_per_second=50, matcha_threads=2))
    voice = TtsVoice(engine="googletts", voice="cmn-TW-Standard-A", speaking_rate=1.6)

    with pytest.raises(TtsError) as cred_err:
        tts.prepare_voice(VoicePreparation(voice=voice))
    assert cred_err.value.status == 400
    assert cred_err.value.extra["reason"] == "google_credentials_not_ready"

    monkeypatch.setattr(
        google_auth,
        "credentials_status",
        lambda **_kw: {"configured": True, "ready": True, "source": "env", "reason": "ready"},
    )
    assert tts.prepare_voice(VoicePreparation(voice=voice)) == voice

    guard.reserve("cmn-TW-Standard-A", 3_800_000)
    with pytest.raises(TtsError) as quota_prep_err:
        tts.prepare_voice(VoicePreparation(voice=voice))
    assert quota_prep_err.value.status == 429
    assert quota_prep_err.value.extra["reason"] == "google_tts_quota_exceeded"

    frag = PlayableFragment(
        envelope=FragmentEnvelope(turn_id="t-ad", generation=0, sequence=0),
        text="測試語速與額度",
        estimated_seconds=1.0,
    )
    with pytest.raises(TtsError) as quota_synth_err:
        b"".join(tts.synthesize(SynthesisRequest(fragment=frag, voice=voice)))
    assert quota_synth_err.value.status == 429
    assert quota_synth_err.value.extra["reason"] == "google_tts_quota_exceeded"

    # Unlock overage and verify speaking_rate reaches GoogleCloudTTS HTTP payload
    guard.set_allow_overage(True)
    captured_rate: list[float] = []
    monkeypatch.setattr(google_auth, "auth_headers", lambda **_kw: {"Authorization": "Bearer tok"})

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        del url, headers, timeout
        captured_rate.append(json["audioConfig"]["speakingRate"])
        return _FakeResponse(200, {"audioContent": _sine_wav_b64(0.1, 16000)})

    with patch("nova_tts.engines.google.requests.post", side_effect=_fake_post):
        pcm = b"".join(tts.synthesize(SynthesisRequest(fragment=frag, voice=voice)))
    assert len(pcm) > 0
    assert captured_rate == [pytest.approx(1.6)]
