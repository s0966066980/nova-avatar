# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for Google Cloud TTS server settings, voice refresh, and bilingual sessions."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import wave
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.config import overrides
from src.config.loader import dict_to_config
from src.config.schema import Config
from src.server import conversations
from src.server.runtime_settings import SettingsError, apply_tts_settings, speech_snapshot
from src.server.server import create_app
from src.server.state import state
from src.server.voice_session import VoiceTurnSession
from src.tts import google_auth
from src.tts.engines.google import clear_google_voices_cache

pytestmark = pytest.mark.runtime


def _sine_wav_b64(duration_s: float = 0.2, sample_rate: int = 16000) -> str:
    n_samples = int(duration_s * sample_rate)
    t = np.linspace(0.0, duration_s, n_samples, endpoint=False, dtype=np.float32)
    pcm_i16 = np.clip(0.3 * np.sin(2.0 * np.pi * 440.0 * t) * 32767.0, -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_i16.tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


_READY_CREDS = {
    "configured": True,
    "ready": True,
    "source": "config/google_tts.env",
    "error": None,
    "message": "Google Cloud TTS server credentials are ready.",
}


def test_speech_snapshot_includes_googletts_metadata_and_voices() -> None:
    clear_google_voices_cache()
    cfg = Config()
    cfg.tts.speaking_rate = 1.2

    with patch.object(
        google_auth,
        "credentials_status",
        return_value={
            "configured": False,
            "ready": False,
            "source": None,
            "error": None,
            "message": "Google Cloud TTS server credentials are not configured.",
        },
    ):
        snap = speech_snapshot(cfg)["tts"]

    engines = {item["id"]: item for item in snap["engines"]}
    assert set(engines) == {"edgetts", "googletts", "melotts", "magpietts"}
    assert engines["googletts"]["available"] is False
    assert engines["googletts"]["credentials_ready"] is False

    assert snap["google_credentials_ready"] is False
    assert "config/google_tts.env" in snap["google_credentials_hint"]
    assert snap["speaking_rate"] == pytest.approx(1.2)
    assert any(v["id"] == "cmn-TW-Standard-A" for v in snap["google_voices_zh_tw"])
    assert any(v["id"] == "en-US-Standard-C" for v in snap["google_voices_en_us"])
    assert "google_quota" not in snap


def test_apply_googletts_rejects_missing_credentials() -> None:
    clear_google_voices_cache()
    cfg = Config()

    with patch.object(
        google_auth,
        "credentials_status",
        return_value={
            "configured": False,
            "ready": False,
            "source": None,
            "error": None,
            "message": "Google Cloud TTS server credentials are not configured.",
        },
    ):
        with pytest.raises(SettingsError) as exc_info:
            apply_tts_settings(
                cfg,
                {"type": "googletts", "voice_zh_tw": "cmn-TW-Standard-A"},
                session_count=0,
            )

    assert exc_info.value.status == 400
    assert cfg.tts.type == "edgetts"


@pytest.mark.parametrize("bad_rate", [0.1, 4.5, "fast"])
def test_apply_googletts_rejects_invalid_speaking_rate(bad_rate) -> None:
    clear_google_voices_cache()
    cfg = Config()

    with patch.object(google_auth, "credentials_status", return_value=_READY_CREDS):
        with pytest.raises(SettingsError) as exc_info:
            apply_tts_settings(
                cfg,
                {"type": "googletts", "speaking_rate": bad_rate},
                session_count=0,
            )

    assert exc_info.value.status == 400


def test_apply_googletts_rejects_invalid_voice() -> None:
    clear_google_voices_cache()
    cfg = Config()

    with patch.object(google_auth, "credentials_status", return_value=_READY_CREDS), patch(
        "src.tts.engines.google.requests.get",
        side_effect=RuntimeError("offline"),
    ):
        with pytest.raises(SettingsError) as invalid_exc:
            apply_tts_settings(
                cfg,
                {"type": "googletts", "voice_zh_tw": "zh-TW-HsiaoChenNeural"},
                session_count=0,
            )
        assert invalid_exc.value.status == 400


def test_apply_googletts_previews_and_persists_bilingual_settings(tmp_path: Path) -> None:
    clear_google_voices_cache()
    override_path = tmp_path / "runtime_overrides.yaml"
    cfg = Config()
    cfg.conversation.locale = "en-US"
    audio_b64 = _sine_wav_b64()
    synthesized_requests: list[dict] = []

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        synthesized_requests.append(json)
        return _FakeResponse(200, {"audioContent": audio_b64})

    with patch.object(google_auth, "credentials_status", return_value=_READY_CREDS), patch.object(
        google_auth, "get_access_token", return_value="tok-preview"
    ), patch(
        "src.tts.engines.google.requests.get",
        side_effect=RuntimeError("offline"),
    ), patch(
        "src.tts.engines.google.requests.Session.post",
        side_effect=_fake_post,
    ), patch.object(overrides, "RUNTIME_OVERRIDES_FILE", override_path):
        result = apply_tts_settings(
            cfg,
            {
                "type": "googletts",
                "voice_zh_tw": "cmn-TW-Wavenet-B",
                "voice_en_us": "en-US-Neural2-C",
                "speaking_rate": 1.25,
                "preview_text": "should be ignored arbitrary preview text",
            },
            session_count=0,
        )
        restored = dict_to_config(overrides.load_runtime_overrides())

    assert len(synthesized_requests) == 1
    preview_voice = synthesized_requests[0]["voice"]["name"]
    preview_text = synthesized_requests[0]["input"]["text"]
    assert preview_voice in {"cmn-TW-Wavenet-B", "en-US-Neural2-C"}
    assert preview_text == (
        "Voice configuration complete" if preview_voice.startswith("en-US-") else "語音設定完成"
    )
    assert synthesized_requests[0]["audioConfig"]["speakingRate"] == pytest.approx(1.25)

    assert result["preview_audio"].startswith("data:audio/wav;base64,")
    assert cfg.tts.type == "googletts"
    assert cfg.tts.ref_file == "en-US-Neural2-C"
    assert cfg.tts.speaking_rate == pytest.approx(1.25)
    assert cfg.conversation.voice_zh_tw == "cmn-TW-Wavenet-B"
    assert cfg.conversation.voice_en_us == "en-US-Neural2-C"

    assert restored.tts.type == "googletts"
    assert restored.tts.ref_file == "en-US-Neural2-C"
    assert restored.tts.speaking_rate == pytest.approx(1.25)
    assert restored.conversation.voice_zh_tw == "cmn-TW-Wavenet-B"
    assert restored.conversation.voice_en_us == "en-US-Neural2-C"


def test_google_voices_refresh_endpoint_and_quota_route_removed(monkeypatch) -> None:
    clear_google_voices_cache()

    cfg = Config()
    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "voice_sessions", {}, raising=False)
    monkeypatch.setattr(state, "session_roles", {}, raising=False)
    monkeypatch.setattr(state, "session_clients", {}, raising=False)
    monkeypatch.setattr(google_auth, "credentials_status", lambda: _READY_CREDS)
    monkeypatch.setattr(google_auth, "get_access_token", lambda **_kw: "tok-voices")

    api_payload = {
        "voices": [
            {
                "languageCodes": ["cmn-TW"],
                "name": "cmn-TW-Wavenet-A",
                "ssmlGender": "FEMALE",
            },
            {
                "languageCodes": ["en-US"],
                "name": "en-US-Chirp3-HD-Aoede",
                "ssmlGender": "FEMALE",
            },
            {
                "languageCodes": ["ja-JP"],
                "name": "ja-JP-Standard-A",
                "ssmlGender": "FEMALE",
            },
            {
                "languageCodes": ["ko-KR"],
                "name": "ko-KR-Standard-A",
                "ssmlGender": "FEMALE",
            },
        ]
    }
    monkeypatch.setattr(
        "src.tts.engines.google.requests.get",
        lambda *_a, **_k: _FakeResponse(200, api_payload),
    )

    async def run() -> None:
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            assert (await client.get("/api/tts/google/quota")).status == 404

            refresh_resp = await client.post("/api/tts/google/voices/refresh")
            assert refresh_resp.status == 200
            refresh_data = (await refresh_resp.json())["data"]
            assert refresh_data["source"] == "api"
            assert refresh_data["cached"] is False
            assert "quota" not in refresh_data
            assert [v["id"] for v in refresh_data["zh_tw"]] == ["cmn-TW-Wavenet-A"]
            assert [v["id"] for v in refresh_data["en_us"]] == ["en-US-Chirp3-HD-Aoede"]
            assert [v["id"] for v in refresh_data["ja_jp"]] == ["ja-JP-Standard-A"]
            assert [v["id"] for v in refresh_data["ko_kr"]] == ["ko-KR-Standard-A"]
            assert [v["id"] for v in refresh_data["voices"]["ja-JP"]] == ["ja-JP-Standard-A"]
            assert [v["id"] for v in refresh_data["voices"]["ko-KR"]] == ["ko-KR-Standard-A"]

    asyncio.run(run())


def test_googletts_list_conversations_and_session_switch_enforces_credentials(monkeypatch) -> None:
    clear_google_voices_cache()

    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_zh_tw = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_en_us = "en-US-Neural2-C"

    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "voice_sessions", {})
    monkeypatch.setattr(
        "src.tts.engines.google.requests.get",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("offline")),
    )

    cred_state = {"value": _READY_CREDS}
    monkeypatch.setattr(google_auth, "credentials_status", lambda: cred_state["value"])

    async def run() -> None:
        app = web.Application()
        app.router.add_get("/api/conversations", conversations.list_conversations)
        async with TestClient(TestServer(app)) as client:
            resp = await client.get("/api/conversations")
            assert resp.status == 200
            data = (await resp.json())["data"]
            assert data["defaults"]["voice_zh_tw"] == "cmn-TW-Wavenet-A"
            assert data["defaults"]["voice_en_us"] == "en-US-Neural2-C"
            assert any(v["id"] == "cmn-TW-Wavenet-A" for v in data["voices"]["zh-TW"])
            assert any(v["id"] == "en-US-Neural2-C" for v in data["voices"]["en-US"])

        avatar = SimpleNamespace(config=deepcopy(cfg), flush_talk=Mock())
        session = VoiceTurnSession(11, cfg, avatar, presenter="stage")
        events: list[dict] = []
        session.attach_event_sink(lambda raw: events.append(json.loads(raw)))

        cred_state["value"] = {
            "configured": False,
            "ready": False,
            "source": None,
            "error": None,
            "message": "missing",
        }
        with pytest.raises(RuntimeError, match="google_credentials_not_ready"):
            await session.apply_conversation({"locale": "en-US"})
        assert session._conversation["locale"] == "zh-TW"
        assert any(
            ev.get("type") == "conversation_settings_error"
            and ev.get("error") == "google_credentials_not_ready"
            for ev in events
        )

        cred_state["value"] = _READY_CREDS
        await session.apply_conversation({"locale": "en-US", "voice_en_us": "en-US-Neural2-D"})
        assert session._conversation["locale"] == "en-US"
        assert session.avatar.config.tts.ref_file == "en-US-Neural2-D"
        assert session.avatar.config.llm.assistant_profile.output_locale == "en-US"
        await session.close()

    asyncio.run(run())


def test_apply_tts_settings_googletts_with_magpietts_override_and_rollback(monkeypatch) -> None:
    from src.server.settings import speech as speech_settings

    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Wavenet-A"
    cfg.conversation.locale = "zh-TW"
    cfg.conversation.voice_zh_tw = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_en_us = "Aria"

    monkeypatch.setattr(speech_settings, "_engine_available", lambda _m: True)
    monkeypatch.setattr(google_auth, "credentials_status", lambda: _READY_CREDS)
    monkeypatch.setattr(
        "src.tts.engines.google.list_google_voices",
        lambda refresh=False: {
            "zh-TW": [{"id": "cmn-TW-Wavenet-A", "label": "TW"}],
            "en-US": [{"id": "en-US-Neural2-C", "label": "US"}],
            "ja-JP": [{"id": "ja-JP-Neural2-B", "label": "JP"}],
            "ko-KR": [{"id": "ko-KR-Neural2-A", "label": "KR"}],
            "source": "api",
            "cached": True,
        },
    )
    monkeypatch.setattr(speech_settings, "_preview_tts", lambda *a, **k: "data:audio/wav;base64,AA==")
    monkeypatch.setattr(speech_settings, "persist_overrides", lambda _c: None)

    result = speech_settings.apply_tts_settings(
        cfg,
        {
            "type": "googletts",
            "locale_overrides": {"en-US": {"type": "magpietts", "ref_file": "Aria"}},
            "voice_zh_tw": "cmn-TW-Wavenet-A",
            "voice_en_us": "Aria",
        },
        session_count=0,
    )
    assert result["type"] == "googletts"
    assert result["locale_overrides"] == {"en-US": {"type": "magpietts", "ref_file": "Aria"}}
    assert result["voice_en_us"] == "Aria"

    prev_type = cfg.tts.type
    prev_voice = cfg.conversation.voice_zh_tw
    monkeypatch.setattr(
        speech_settings,
        "persist_overrides",
        lambda _c: (_ for _ in ()).throw(OSError("disk full")),
    )
    with pytest.raises(OSError, match="disk full"):
        speech_settings.apply_tts_settings(
            cfg,
            {
                "type": "edgetts",
                "locale_overrides": {},
                "voice_zh_tw": "zh-TW-HsiaoChenNeural",
            },
            session_count=0,
        )
    assert cfg.tts.type == prev_type
    assert cfg.conversation.voice_zh_tw == prev_voice


def test_apply_tts_settings_googletts_preview_magpietts_override_voice_change(monkeypatch) -> None:
    from src.server.settings import speech as speech_settings

    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Wavenet-A"
    cfg.tts.locale_overrides = {"en-US": {"type": "magpietts", "ref_file": "Aria"}}
    cfg.conversation.locale = "zh-TW"
    cfg.conversation.voice_zh_tw = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_en_us = "Aria"

    monkeypatch.setattr(speech_settings, "_engine_available", lambda _m: True)
    monkeypatch.setattr(google_auth, "credentials_status", lambda: _READY_CREDS)
    monkeypatch.setattr(
        "src.server.settings.tts_preview.list_google_voices",
        lambda refresh=False: {
            "zh-TW": [{"id": "cmn-TW-Wavenet-A", "label": "TW"}],
            "en-US": [{"id": "en-US-Neural2-C", "label": "US"}],
            "ja-JP": [{"id": "ja-JP-Neural2-B", "label": "JP"}],
            "ko-KR": [{"id": "ko-KR-Neural2-A", "label": "KR"}],
            "source": "api",
            "cached": True,
        },
    )
    seen_preview = {}

    def fake_preview(*_a, **kwargs):
        seen_preview.update(kwargs)
        return "data:audio/wav;base64,AA=="

    monkeypatch.setattr(speech_settings, "_preview_tts", fake_preview)
    monkeypatch.setattr(speech_settings, "persist_overrides", lambda _c: None)

    result = speech_settings.apply_tts_settings(
        cfg,
        {
            "type": "googletts",
            "locale_overrides": {"en-US": {"type": "magpietts", "ref_file": "Sofia"}},
            "voice_zh_tw": "cmn-TW-Wavenet-A",
            "voice_en_us": "Sofia",
            "preview_only": True,
        },
        session_count=0,
    )
    assert result["preview_audio"] == "data:audio/wav;base64,AA=="
    assert seen_preview["ref_file"] == "Sofia"
    assert seen_preview["preview_locale"] == "en-US"


def test_list_conversations_offloads_voices_for_tts(monkeypatch) -> None:
    import threading
    from src.server.state import state

    cfg = Config()
    monkeypatch.setattr(state, "config", cfg, raising=False)
    monkeypatch.setattr(state, "voice_sessions", {}, raising=False)
    main_thread = threading.get_ident()
    seen_threads = []

    def fake_voices(*_a, **_k):
        seen_threads.append(threading.get_ident())
        return {loc: [] for loc in ("zh-TW", "en-US", "ja-JP", "ko-KR")}

    monkeypatch.setattr(conversations, "voices_for_tts", fake_voices)
    resp = asyncio.run(conversations.list_conversations(SimpleNamespace()))
    assert resp.status == 200
    assert seen_threads and seen_threads[0] != main_thread
