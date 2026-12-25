# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for Google Cloud TTS core settings, routes, profile validation, and bilingual sessions."""

from __future__ import annotations

import asyncio
import base64
from copy import deepcopy
import io
import json
from pathlib import Path
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch
import wave

import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from access_helpers import access_client, same_origin
from llm_fakes import FakeLlm
from nova_core.config import overrides
from nova_core.config.schema import Config
from nova_core.profiles.store import ProfileError, ProfileStore, profile_config
from nova_core.server import conversations
from nova_core.server.runtime_settings import (
    SettingsError,
    apply_tts_settings,
    preview_profile_voice,
    speech_snapshot,
)
from nova_core.server.state import state
from nova_core.server.voice_session import VoiceTurnSession
from nova_tts import google_auth
from nova_tts.engines.google import clear_google_voices_cache
from tts_fakes import in_process_tts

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
    "source": "file",
    "reason": "Google Cloud TTS server credentials are ready.",
    "error": None,
    "message": "Google Cloud TTS server credentials are ready.",
}

_MISSING_CREDS = {
    "configured": False,
    "ready": False,
    "source": "none",
    "reason": "Google Cloud TTS server credentials are not configured.",
    "error": None,
    "message": "Google Cloud TTS server credentials are not configured.",
}


def _init_profile_store(tmp_path: Path, monkeypatch) -> tuple[ProfileStore, Config, dict]:
    monkeypatch.setattr(
        "nova_core.profiles.store.avatar_settings",
        lambda _: {"enabled": False, "dataset_ids": []},
    )
    cfg = Config()
    cfg.model.avatar_id = "musetalk_angela"
    store = ProfileStore(tmp_path / "profiles.yaml")
    library = store.initialize(cfg)
    return store, cfg, library


def test_profile_store_accepts_googletts_bilingual_voices_and_speaking_rate(
    tmp_path: Path, monkeypatch
) -> None:
    store, cfg, library = _init_profile_store(tmp_path, monkeypatch)
    updated = deepcopy(library)
    updated["profiles"][0]["tts"].update(
        {
            "type": "googletts",
            "ref_file": "cmn-TW-Wavenet-B",
            "voice_en_us": "en-US-Neural2-C",
            "speaking_rate": 1.35,
        }
    )
    saved = store.save_profiles(
        updated["profiles"], expected_revision=updated["profiles_revision"]
    )
    main_tts = saved["profiles"][0]["tts"]
    assert main_tts["type"] == "googletts"
    assert main_tts["ref_file"] == "cmn-TW-Wavenet-B"
    assert main_tts["voice_en_us"] == "en-US-Neural2-C"
    assert main_tts["speaking_rate"] == pytest.approx(1.35)

    resolved = profile_config(cfg, saved["profiles"][0])
    assert resolved.tts.speaking_rate == pytest.approx(1.35)
    assert resolved.tts.voice_en_us == "en-US-Neural2-C"


@pytest.mark.parametrize("bad_rate", [True, False, "fast", 0.1, 4.5, float("nan"), float("inf")])
def test_profile_store_rejects_invalid_speaking_rate(
    tmp_path: Path, monkeypatch, bad_rate
) -> None:
    store, _, library = _init_profile_store(tmp_path, monkeypatch)
    before = store.path.read_bytes()
    updated = deepcopy(library)
    updated["profiles"][0]["tts"]["speaking_rate"] = bad_rate
    with pytest.raises(ProfileError):
        store.save_profiles(
            updated["profiles"], expected_revision=updated["profiles_revision"]
        )
    assert store.path.read_bytes() == before


@pytest.mark.parametrize(
    "bad_tts",
    [
        {"type": "googletts", "ref_file": "zh-TW-HsiaoChenNeural", "voice_en_us": "en-US-Standard-C"},
        {"type": "googletts", "ref_file": "en-US-Standard-C", "voice_en_us": "en-US-Standard-C"},
        {"type": "googletts", "ref_file": "", "voice_en_us": "en-US-Standard-C"},
        {"type": "googletts", "ref_file": "cmn-TW-Wavenet-A", "voice_en_us": "en-US-JennyNeural"},
        {"type": "googletts", "ref_file": "cmn-TW-Wavenet-A", "voice_en_us": "cmn-TW-Standard-A"},
        {"type": "googletts", "ref_file": "cmn-TW-Wavenet-A", "voice_en_us": "../escape"},
    ],
)
def test_profile_store_rejects_invalid_googletts_voices(
    tmp_path: Path, monkeypatch, bad_tts: dict
) -> None:
    store, _, library = _init_profile_store(tmp_path, monkeypatch)
    before = store.path.read_bytes()
    updated = deepcopy(library)
    updated["profiles"][0]["tts"].update(bad_tts)
    with pytest.raises(ProfileError):
        store.save_profiles(
            updated["profiles"], expected_revision=updated["profiles_revision"]
        )
    assert store.path.read_bytes() == before


def test_speech_snapshot_includes_googletts_metadata_and_voices() -> None:
    clear_google_voices_cache()
    cfg = Config()

    with (
        patch.object(google_auth, "credentials_status", return_value=_MISSING_CREDS),
    ):
        snap = speech_snapshot(cfg, tts=in_process_tts())["tts"]

    engines = {item["id"]: item for item in snap["engines"]}
    assert set(engines) == {"edgetts", "googletts"}
    assert engines["googletts"]["available"] is False
    assert engines["googletts"]["credentials_ready"] is False

    assert snap["google_tts_credentials"] == _MISSING_CREDS
    assert snap["google_credentials_ready"] is False
    assert "config/google_tts.env" in snap["google_credentials_hint"]
    assert any(v["id"] == "cmn-TW-Standard-A" and v["tier"] == "standard" for v in snap["google_voices"])
    assert any(v["id"] == "en-US-Standard-C" for v in snap["google_english_voices"])


def test_apply_googletts_rejects_missing_credentials() -> None:
    clear_google_voices_cache()
    cfg = Config()

    with (
        patch.object(google_auth, "credentials_status", return_value=_MISSING_CREDS),
    ):
        with pytest.raises(SettingsError) as exc_info:
            apply_tts_settings(
                cfg,
                {"type": "googletts", "voice_zh_tw": "cmn-TW-Standard-A"},
                session_count=0,
                tts=in_process_tts(),
            )

    assert exc_info.value.status == 400
    assert exc_info.value.extra.get("reason") == "google_credentials_not_ready"
    assert cfg.tts.type == "edgetts"


@pytest.mark.parametrize("bad_rate", [0.1, 4.5, "fast", True])
def test_apply_googletts_rejects_invalid_speaking_rate(bad_rate) -> None:
    clear_google_voices_cache()
    cfg = Config()

    with (
        patch.object(google_auth, "credentials_status", return_value=_READY_CREDS),
    ):
        with pytest.raises(SettingsError) as exc_info:
            apply_tts_settings(
                cfg,
                {"type": "googletts", "speaking_rate": bad_rate},
                session_count=0,
                tts=in_process_tts(),
            )

    assert exc_info.value.status == 400


def test_apply_googletts_rejects_invalid_or_unrecognized_voice() -> None:
    clear_google_voices_cache()
    cfg = Config()

    with (
        patch.object(google_auth, "credentials_status", return_value=_READY_CREDS),
        patch("nova_tts.engines.google.requests.get", side_effect=RuntimeError("offline")),
    ):
        with pytest.raises(SettingsError) as invalid_exc:
            apply_tts_settings(
                cfg,
                {"type": "googletts", "voice_zh_tw": "zh-TW-HsiaoChenNeural"},
                session_count=0,
                tts=in_process_tts(),
            )
        assert invalid_exc.value.status == 400

        with pytest.raises(SettingsError) as unknown_exc:
            apply_tts_settings(
                cfg,
                {
                    "type": "googletts",
                    "voice_zh_tw": "cmn-TW-Experimental-1",
                    "voice_en_us": "en-US-Standard-C",
                },
                session_count=0,
                tts=in_process_tts(),
            )
        assert unknown_exc.value.status == 400
        assert "無法辨識" in unknown_exc.value.message


def test_apply_googletts_previews_and_persists_bilingual_settings(
    tmp_path: Path,
) -> None:
    clear_google_voices_cache()
    override_path = tmp_path / "runtime_overrides.yaml"
    cfg = Config()
    cfg.conversation.locale = "en-US"
    audio_b64 = _sine_wav_b64()
    synthesized_requests: list[dict] = []

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        del url, headers, timeout
        synthesized_requests.append(json)
        return _FakeResponse(200, {"audioContent": audio_b64})

    with (
        patch.object(google_auth, "credentials_status", return_value=_READY_CREDS),
        patch.object(google_auth, "auth_headers", return_value={"Authorization": "Bearer tok-preview"}),
        patch("nova_tts.engines.google.requests.get", side_effect=RuntimeError("offline")),
        patch("nova_tts.engines.google.requests.post", side_effect=_fake_post),
        patch.object(overrides, "RUNTIME_OVERRIDES_FILE", override_path),
    ):
        result = apply_tts_settings(
            cfg,
            {
                "type": "googletts",
                "voice_zh_tw": "cmn-TW-Wavenet-B",
                "voice_en_us": "en-US-Neural2-C",
                "speaking_rate": 1.25,
            },
            session_count=0,
            tts=in_process_tts(),
        )

    assert len(synthesized_requests) == 1
    preview_voice = synthesized_requests[0]["voice"]["name"]
    preview_text = synthesized_requests[0]["input"]["text"]
    assert preview_voice in {"cmn-TW-Wavenet-B", "en-US-Neural2-C"}
    if preview_voice.startswith("en-US-"):
        assert preview_text == "Voice configuration complete"
    else:
        assert preview_text == "語音設定完成"
    assert synthesized_requests[0]["audioConfig"]["speakingRate"] == pytest.approx(1.25)

    assert result["preview_audio"].startswith("data:audio/wav;base64,")
    assert cfg.tts.type == "googletts"
    assert cfg.tts.ref_file == "en-US-Neural2-C"
    assert cfg.tts.voice_en_us == "en-US-Neural2-C"
    assert cfg.tts.speaking_rate == pytest.approx(1.25)
    assert cfg.conversation.voice_zh_tw == "cmn-TW-Wavenet-B"
    assert cfg.conversation.voice_en_us == "en-US-Neural2-C"


def test_preview_profile_voice_googletts_enforces_credentials_and_rate() -> None:
    clear_google_voices_cache()
    cfg = Config()
    audio_b64 = _sine_wav_b64()
    synthesized_requests: list[dict] = []

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        del url, headers, timeout
        synthesized_requests.append(json)
        return _FakeResponse(200, {"audioContent": audio_b64})

    with (
        patch.object(google_auth, "credentials_status", return_value=_MISSING_CREDS),
    ):
        with pytest.raises(SettingsError) as cred_exc:
            preview_profile_voice(
                cfg,
                {"type": "googletts", "ref_file": "cmn-TW-Wavenet-A"},
                tts=in_process_tts(),
            )
        assert cred_exc.value.status == 400
        assert cred_exc.value.extra.get("reason") == "google_credentials_not_ready"

    with (
        patch.object(google_auth, "credentials_status", return_value=_READY_CREDS),
        patch.object(google_auth, "auth_headers", return_value={"Authorization": "Bearer tok-preview"}),
        patch("nova_tts.engines.google.requests.get", side_effect=RuntimeError("offline")),
        patch("nova_tts.engines.google.requests.post", side_effect=_fake_post),
    ):
        with pytest.raises(SettingsError) as rate_exc:
            preview_profile_voice(
                cfg,
                {"type": "googletts", "ref_file": "cmn-TW-Wavenet-A", "speaking_rate": "bad"},
                tts=in_process_tts(),
            )
        assert rate_exc.value.status == 400

        audio = preview_profile_voice(
            cfg,
            {"type": "googletts", "ref_file": "cmn-TW-Wavenet-A", "speaking_rate": 1.4},
            tts=in_process_tts(),
        )
        assert audio.startswith("data:audio/wav;base64,")
        assert len(synthesized_requests) == 1
        assert synthesized_requests[0]["audioConfig"]["speakingRate"] == pytest.approx(1.4)


def test_google_voices_refresh_endpoint(monkeypatch) -> None:
    clear_google_voices_cache()
    cfg = Config()
    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "voice_sessions", {}, raising=False)
    monkeypatch.setattr(state, "session_roles", {}, raising=False)
    monkeypatch.setattr(state, "session_clients", {}, raising=False)
    monkeypatch.setattr(google_auth, "credentials_status", lambda **_kw: _READY_CREDS)
    monkeypatch.setattr(google_auth, "auth_headers", lambda **_kw: {"Authorization": "Bearer tok-voices"})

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
        ]
    }
    monkeypatch.setattr(
        "nova_tts.engines.google.requests.get",
        lambda *_a, **_k: _FakeResponse(200, api_payload),
    )

    async def run() -> None:
        async with access_client() as client:
            headers = same_origin(client)

            refresh_resp = await client.post(
                "/api/settings/google_tts_voices/refresh",
                headers=headers,
            )
            assert refresh_resp.status == 200
            refresh_data = (await refresh_resp.json())["data"]
            assert refresh_data["voices"]["source"] == "api"
            assert refresh_data["voices"]["cached"] is False
            assert [v["id"] for v in refresh_data["voices"]["zh-TW"]] == ["cmn-TW-Wavenet-A"]
            assert [v["id"] for v in refresh_data["voices"]["en-US"]] == ["en-US-Chirp3-HD-Aoede"]
            assert refresh_data["credentials"]["ready"] is True

    asyncio.run(run())


def test_googletts_list_conversations_and_session_switch_enforces_credentials(
    monkeypatch
) -> None:
    clear_google_voices_cache()
    cfg = Config()
    cfg.llm.provider = "ollama"
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Wavenet-A"
    cfg.tts.voice_en_us = "en-US-Neural2-C"
    cfg.conversation.voice_zh_tw = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_en_us = "en-US-Neural2-C"
    cfg.stage.idle_reset_seconds = 0

    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "voice_sessions", {})
    monkeypatch.setattr(
        "nova_tts.engines.google.requests.get",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("offline")),
    )

    cred_state = {"value": _READY_CREDS}
    monkeypatch.setattr(google_auth, "credentials_status", lambda **_kw: cred_state["value"])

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
        session = VoiceTurnSession(
            11, cfg, avatar, presenter="stage", llm=FakeLlm(), tts=in_process_tts()
        )
        events: list[dict] = []
        session.attach_event_sink(lambda raw: events.append(json.loads(raw)))

        cred_state["value"] = _MISSING_CREDS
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
        assert session.avatar.config.tts.voice_en_us == "en-US-Neural2-D"
        assert session.avatar.config.llm.assistant_profile.output_locale == "en-US"
        await session.close()

    asyncio.run(run())


def test_http_preview_voice_googletts_returns_400_with_reason(
    monkeypatch
) -> None:
    clear_google_voices_cache()
    cfg = Config()
    audio_b64 = _sine_wav_b64()

    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "tts", in_process_tts())
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "voice_sessions", {}, raising=False)
    monkeypatch.setattr(state, "session_roles", {}, raising=False)
    monkeypatch.setattr(state, "session_clients", {}, raising=False)
    monkeypatch.setattr("nova_tts.engines.google.requests.get", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(
        "nova_tts.engines.google.requests.post",
        lambda *_a, **_k: _FakeResponse(200, {"audioContent": audio_b64}),
    )
    monkeypatch.setattr(google_auth, "auth_headers", lambda **_kw: {"Authorization": "Bearer tok-preview"})
    cred_state = {"value": _MISSING_CREDS}
    monkeypatch.setattr(google_auth, "credentials_status", lambda **_kw: cred_state["value"])

    async def run() -> None:
        async with access_client() as client:
            headers = same_origin(client)

            missing_resp = await client.post(
                "/api/speech/preview",
                headers=headers,
                json={"tts": {"type": "googletts", "ref_file": "cmn-TW-Wavenet-A"}},
            )
            assert missing_resp.status == 400
            assert (await missing_resp.json())["reason"] == "google_credentials_not_ready"

            cred_state["value"] = _READY_CREDS
            ok_resp = await client.post(
                "/api/speech/preview",
                headers=headers,
                json={"tts": {"type": "googletts", "ref_file": "cmn-TW-Wavenet-A", "speaking_rate": 1.2}},
            )
            assert ok_resp.status == 200
            assert (await ok_resp.json())["data"]["audio"].startswith("data:audio/wav;base64,")

    asyncio.run(run())


def test_apply_conversation_runs_validate_off_event_loop(
    monkeypatch
) -> None:
    clear_google_voices_cache()
    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Wavenet-A"
    cfg.tts.voice_en_us = "en-US-Neural2-C"
    cfg.conversation.voice_zh_tw = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_en_us = "en-US-Neural2-C"
    cfg.stage.idle_reset_seconds = 0

    monkeypatch.setattr(google_auth, "credentials_status", lambda **_kw: _READY_CREDS)
    monkeypatch.setattr(google_auth, "auth_headers", lambda **_kw: {"Authorization": "Bearer tok"})

    loop_thread_id: int | None = None
    observed_threads: list[int] = []

    def _blocking_get(*_args, **_kwargs):
        observed_threads.append(threading.get_ident())
        return _FakeResponse(
            200,
            {
                "voices": [
                    {"languageCodes": ["cmn-TW"], "name": "cmn-TW-Wavenet-A", "ssmlGender": "FEMALE"},
                    {"languageCodes": ["en-US"], "name": "en-US-Neural2-C", "ssmlGender": "FEMALE"},
                    {"languageCodes": ["en-US"], "name": "en-US-Neural2-D", "ssmlGender": "MALE"},
                ]
            },
        )

    monkeypatch.setattr("nova_tts.engines.google.requests.get", _blocking_get)

    async def run() -> None:
        nonlocal loop_thread_id
        loop_thread_id = threading.get_ident()
        avatar = SimpleNamespace(config=deepcopy(cfg), flush_talk=Mock())
        session = VoiceTurnSession(
            13, cfg, avatar, presenter="stage", llm=FakeLlm(), tts=in_process_tts()
        )
        await session.apply_conversation({"locale": "en-US", "voice_en_us": "en-US-Neural2-D"})
        assert observed_threads
        assert all(tid != loop_thread_id for tid in observed_threads)
        await session.close()

    asyncio.run(run())


def test_role_coordinator_reapply_googletts_validates_and_syncs_without_preview(
    tmp_path: Path, monkeypatch
) -> None:
    from nova_core.profiles.coordinator import RoleCoordinator

    clear_google_voices_cache()
    cred_state = {"value": _READY_CREDS}
    monkeypatch.setattr(google_auth, "credentials_status", lambda **_kw: cred_state["value"])
    monkeypatch.setattr(
        "nova_tts.engines.google.requests.get",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    monkeypatch.setattr(
        "nova_tts.engines.google.requests.post",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("re-apply must not run network preview")),
    )
    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)

    store, cfg, library = _init_profile_store(tmp_path, monkeypatch)
    cfg.llm.llamacpp_dir = str(tmp_path)
    (tmp_path / f"{library['profiles'][0]['llm']['model']}.gguf").touch()
    library["profiles"][0]["tts"].update(
        {
            "type": "googletts",
            "ref_file": "cmn-TW-Standard-A",
            "voice_en_us": "en-US-Standard-C",
            "speaking_rate": 1.0,
        }
    )
    saved = store.save_profiles(
        library["profiles"], expected_revision=library["profiles_revision"]
    )
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Standard-A"
    cfg.tts.voice_en_us = "en-US-Standard-C"
    cfg.conversation.voice_zh_tw = "cmn-TW-Standard-A"
    cfg.conversation.voice_en_us = "en-US-Standard-C"

    fake_state = SimpleNamespace(
        config=cfg,
        avatar_streams={},
        voice_sessions={},
        model=object(),
        avatar=SimpleNamespace(config=deepcopy(cfg)),
        avatar_service=SimpleNamespace(
            bootable=lambda *_a, **_k: SimpleNamespace(bootable=True, reason=""),
            uses_green_screen=lambda *_a, **_k: True,
        ),
        tts=in_process_tts(),
        llm=FakeLlm(),
        switching=False,
        settings_applying=False,
    )
    coordinator = RoleCoordinator(
        fake_state,
        store,
        saved,
        loader=lambda _cfg: object(),
    )

    async def run() -> None:
        updated = deepcopy(saved)
        updated["profiles"][0]["tts"].update(
            {
                "type": "googletts",
                "ref_file": "cmn-TW-Wavenet-B",
                "voice_en_us": "en-US-Neural2-C",
                "speaking_rate": 1.4,
            }
        )
        updated["revision"] += 1
        await coordinator.apply(updated)

        assert fake_state.config.tts.type == "googletts"
        assert fake_state.config.tts.ref_file == "cmn-TW-Wavenet-B"
        assert fake_state.config.tts.voice_en_us == "en-US-Neural2-C"
        assert fake_state.config.tts.speaking_rate == pytest.approx(1.4)
        assert fake_state.config.conversation.voice_zh_tw == "cmn-TW-Wavenet-B"
        assert fake_state.config.conversation.voice_en_us == "en-US-Neural2-C"
        conv_defaults = conversations.defaults(fake_state.config)
        assert conv_defaults["voice_zh_tw"] == "cmn-TW-Wavenet-B"
        assert conv_defaults["voice_en_us"] == "en-US-Neural2-C"

        missing_target = deepcopy(coordinator.library)
        missing_target["profiles"][0]["tts"]["ref_file"] = "cmn-TW-Wavenet-A"
        missing_target["revision"] += 1
        # Missing credentials must also be rejected when re-applying googletts
        cred_state["value"] = _MISSING_CREDS
        with pytest.raises(ProfileError) as cred_exc:
            await coordinator.apply(missing_target)
        assert cred_exc.value.status == 400
        assert cred_exc.value.extra.get("reason") == "google_credentials_not_ready"
        assert fake_state.config.tts.ref_file == "cmn-TW-Wavenet-B"

    asyncio.run(run())
