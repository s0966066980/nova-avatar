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
from nova_contracts.llm import TurnCommit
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
from nova_tts import google_auth, google_quota
from nova_tts.engines.google import clear_google_voices_cache
from nova_tts.google_quota import GoogleTTSQuotaGuard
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


def test_speech_snapshot_includes_googletts_metadata_voices_and_quota(tmp_path: Path) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    guard.reserve("cmn-TW-Standard-A", 123)
    cfg = Config()

    with (
        patch.object(google_quota, "get_default_quota_guard", return_value=guard),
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
    assert any(v["id"] == "cmn-TW-Standard-A" and v["used"] == 123 for v in snap["google_voices"])
    assert any(v["id"] == "en-US-Standard-C" for v in snap["google_english_voices"])
    assert snap["google_tts_quota"]["allow_overage"] is False
    assert snap["google_tts_quota"]["tiers"]["standard"]["used"] == 123
    assert snap["google_tts_quota"]["tiers"]["standard"]["free_limit"] == 4_000_000


def test_apply_googletts_rejects_missing_credentials(tmp_path: Path) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    cfg = Config()

    with (
        patch.object(google_quota, "get_default_quota_guard", return_value=guard),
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
def test_apply_googletts_rejects_invalid_speaking_rate(tmp_path: Path, bad_rate) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    cfg = Config()

    with (
        patch.object(google_quota, "get_default_quota_guard", return_value=guard),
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


def test_apply_googletts_rejects_invalid_or_quota_locked_voice(tmp_path: Path) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    guard.set_tier_locked("wavenet", True)
    cfg = Config()

    with (
        patch.object(google_quota, "get_default_quota_guard", return_value=guard),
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

        with pytest.raises(SettingsError) as locked_exc:
            apply_tts_settings(
                cfg,
                {
                    "type": "googletts",
                    "voice_zh_tw": "cmn-TW-Wavenet-A",
                    "voice_en_us": "en-US-Standard-C",
                },
                session_count=0,
                tts=in_process_tts(),
            )
        assert locked_exc.value.status == 429
        assert locked_exc.value.extra.get("reason") == "google_tts_quota_exceeded"
        assert locked_exc.value.extra.get("tier") == "wavenet"


def test_apply_googletts_previews_deducts_quota_and_persists_bilingual_settings(
    tmp_path: Path,
) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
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
        patch.object(google_quota, "get_default_quota_guard", return_value=guard),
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
        assert guard.quota_snapshot()["tiers"]["neural2"]["used"] == len(preview_text)
    else:
        assert preview_text == "語音設定完成"
        assert guard.quota_snapshot()["tiers"]["wavenet"]["used"] == len(preview_text)
    assert synthesized_requests[0]["audioConfig"]["speakingRate"] == pytest.approx(1.25)

    assert result["preview_audio"].startswith("data:audio/wav;base64,")
    assert cfg.tts.type == "googletts"
    assert cfg.tts.ref_file == "en-US-Neural2-C"
    assert cfg.tts.voice_en_us == "en-US-Neural2-C"
    assert cfg.tts.speaking_rate == pytest.approx(1.25)
    assert cfg.conversation.voice_zh_tw == "cmn-TW-Wavenet-B"
    assert cfg.conversation.voice_en_us == "en-US-Neural2-C"


def test_preview_profile_voice_googletts_enforces_credentials_rate_and_quota(
    tmp_path: Path,
) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    guard.set_tier_locked("standard", True)
    cfg = Config()
    audio_b64 = _sine_wav_b64()
    synthesized_requests: list[dict] = []

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        del url, headers, timeout
        synthesized_requests.append(json)
        return _FakeResponse(200, {"audioContent": audio_b64})

    with (
        patch.object(google_quota, "get_default_quota_guard", return_value=guard),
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
        patch.object(google_quota, "get_default_quota_guard", return_value=guard),
        patch.object(google_auth, "credentials_status", return_value=_READY_CREDS),
        patch.object(google_auth, "auth_headers", return_value={"Authorization": "Bearer tok-preview"}),
        patch("nova_tts.engines.google.requests.get", side_effect=RuntimeError("offline")),
        patch("nova_tts.engines.google.requests.post", side_effect=_fake_post),
    ):
        with pytest.raises(SettingsError) as quota_exc:
            preview_profile_voice(
                cfg,
                {"type": "googletts", "ref_file": "cmn-TW-Standard-A"},
                tts=in_process_tts(),
            )
        assert quota_exc.value.status == 429
        assert quota_exc.value.extra.get("reason") == "google_tts_quota_exceeded"
        assert quota_exc.value.extra.get("tier") == "standard"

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


def test_google_quota_and_voices_endpoints_and_admin_auth(tmp_path: Path, monkeypatch) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    guard.reserve("cmn-TW-Standard-A", 1000)

    cfg = Config()
    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "voice_sessions", {}, raising=False)
    monkeypatch.setattr(state, "session_roles", {}, raising=False)
    monkeypatch.setattr(state, "session_clients", {}, raising=False)
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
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
        async with access_client(admin=False) as anon:
            assert (await anon.get("/api/settings/google_tts_quota")).status == 401
            assert (
                await anon.post(
                    "/api/settings/google_tts_quota",
                    headers=same_origin(anon),
                    json={"allow_overage": True},
                )
            ).status == 401
            assert (
                await anon.post(
                    "/api/settings/google_tts_voices/refresh",
                    headers=same_origin(anon),
                )
            ).status == 401

        async with access_client() as client:
            headers = same_origin(client)

            resp = await client.get("/api/settings/google_tts_quota")
            assert resp.status == 200
            body = (await resp.json())["data"]
            assert body["credentials"]["ready"] is True
            assert body["quota"]["tiers"]["standard"]["used"] == 1000
            assert body["quota"]["allow_overage"] is False

            resp = await client.post(
                "/api/settings/google_tts_quota",
                headers=headers,
                json={
                    "allow_overage": True,
                    "tier": "standard",
                    "used_offset": 5000,
                    "locked": True,
                },
            )
            assert resp.status == 200
            updated = (await resp.json())["data"]["quota"]
            assert updated["allow_overage"] is True
            assert updated["tiers"]["standard"]["used"] == 5000
            assert updated["tiers"]["standard"]["manually_locked"] is True

            # Reject unknown keys, null values, downward/zero used_offset, and nonexistent tier atomically
            for bad_payload in (
                {"unknown_key": 1},
                {"allow_overage": None},
                {"allow_overage": False, "tier": "standard", "used_offset": 5000, "locked": False},
                {"allow_overage": False, "tier": "standard", "used_offset": 4000, "locked": False},
                {"allow_overage": False, "tier": "standard", "used_offset": 0, "locked": False},
                {"allow_overage": False, "tier": "standard", "used_offset": -10, "locked": False},
                {"tier": "nonexistent", "locked": True},
            ):
                bad_resp = await client.post(
                    "/api/settings/google_tts_quota",
                    headers=headers,
                    json=bad_payload,
                )
                assert bad_resp.status == 400

            still_snap = guard.quota_snapshot()
            assert still_snap["allow_overage"] is True
            assert still_snap["tiers"]["standard"]["used"] == 5000
            assert still_snap["tiers"]["standard"]["manually_locked"] is True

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
            assert refresh_data["quota"]["tiers"]["standard"]["used"] == 5000

    asyncio.run(run())


def test_googletts_list_conversations_and_session_switch_enforces_credentials_and_quota(
    tmp_path: Path, monkeypatch
) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    guard.set_tier_locked("standard", True)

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
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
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

        with pytest.raises(RuntimeError, match="google_tts_quota_exceeded"):
            await session.apply_conversation({"voice_zh_tw": "cmn-TW-Standard-A"})
        assert session._conversation["voice_zh_tw"] == "cmn-TW-Wavenet-A"
        assert session.avatar.config.tts.ref_file == "cmn-TW-Wavenet-A"
        assert any(
            ev.get("type") == "conversation_settings_error"
            and ev.get("error") == "google_tts_quota_exceeded"
            for ev in events
        )

        events.clear()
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


@pytest.mark.parametrize("after_commit", [False, True])
def test_google_tts_quota_exceeded_terminates_turn_preserving_played_commit_and_notifying(
    after_commit: bool,
) -> None:
    class _FakeAvatar:
        def __init__(self, cfg: Config) -> None:
            self.config = deepcopy(cfg)
            self.on_fragment_queued = None
            self.on_fragment_failed = None
            self.flush_count = 0

        def configure_media_fence(
            self,
            *,
            on_fragment_queued=None,
            on_fragment_failed=None,
            **_unused,
        ) -> None:
            self.on_fragment_queued = on_fragment_queued
            self.on_fragment_failed = on_fragment_failed

        def flush_talk(self) -> None:
            self.flush_count += 1

        def is_speaking(self) -> bool:
            return False

    async def run() -> None:
        cfg = Config()
        cfg.tts.type = "googletts"
        cfg.stage.idle_reset_seconds = 0
        avatar = _FakeAvatar(cfg)
        llm = FakeLlm()
        session = VoiceTurnSession(12, cfg, avatar, presenter="stage", llm=llm)
        session._event_loop = asyncio.get_running_loop()
        events: list[dict] = []
        session.attach_event_sink(lambda raw: events.append(json.loads(raw)))
        session._turn_id = "turn-gq"
        session._start_turn_context("turn-gq")

        first = {"turn_id": "turn-gq", "generation": 0, "fragment_sequence": 0}
        second = {"turn_id": "turn-gq", "generation": 0, "fragment_sequence": 1}
        avatar.on_fragment_queued("已播放片段。", first)
        if after_commit:
            session.on_output_audio_frame(first, True)
            avatar.on_fragment_queued("超額片段。", second)
            failed_meta = second
            expected_played = "已播放片段。"
            expected_commit_reason = "tts_error_after_commit"
        else:
            failed_meta = first
            expected_played = ""
            expected_commit_reason = "tts_error_before_commit"

        with patch.object(llm, "commit_turn", return_value=SimpleNamespace(done=True)) as commit:
            avatar.on_fragment_failed(failed_meta, "google_tts_quota_exceeded")
            await asyncio.sleep(0)

        commit.assert_called_once_with(
            TurnCommit(
                session_id=12,
                turn_id="turn-gq",
                assistant_text=expected_played,
                terminal_reason=expected_commit_reason,
            )
        )
        assert avatar.flush_count == 1
        assert session._turn_id is None

        committed = next(ev for ev in events if ev.get("type") == "turn_committed")
        assert committed["played_text"] == expected_played
        assert committed["reason"] == expected_commit_reason

        cancelled = next(ev for ev in events if ev.get("type") == "turn_cancelled")
        assert cancelled["error_code"] == "google_tts_quota_exceeded"

        error_event = next(ev for ev in events if ev.get("state") == "error")
        assert error_event["error"] == "google_tts_quota_exceeded"
        assert "error_message" not in error_event
        serialized_events = json.dumps(events, ensure_ascii=False)
        for forbidden in ("額度", "計費", "GCP", "Google"):
            assert forbidden not in serialized_events
        await session.close()

    asyncio.run(run())


def test_http_preview_voice_googletts_returns_400_and_429_with_reason(
    tmp_path: Path, monkeypatch
) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    guard.set_tier_locked("standard", True)
    cfg = Config()
    audio_b64 = _sine_wav_b64()

    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "tts", in_process_tts())
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "voice_sessions", {}, raising=False)
    monkeypatch.setattr(state, "session_roles", {}, raising=False)
    monkeypatch.setattr(state, "session_clients", {}, raising=False)
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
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
            locked_resp = await client.post(
                "/api/speech/preview",
                headers=headers,
                json={"tts": {"type": "googletts", "ref_file": "cmn-TW-Standard-A"}},
            )
            assert locked_resp.status == 429
            locked_body = await locked_resp.json()
            assert locked_body["reason"] == "google_tts_quota_exceeded"
            assert locked_body["tier"] == "standard"

            ok_resp = await client.post(
                "/api/speech/preview",
                headers=headers,
                json={"tts": {"type": "googletts", "ref_file": "cmn-TW-Wavenet-A", "speaking_rate": 1.2}},
            )
            assert ok_resp.status == 200
            assert (await ok_resp.json())["data"]["audio"].startswith("data:audio/wav;base64,")

    asyncio.run(run())


def test_apply_conversation_runs_validate_off_event_loop(
    tmp_path: Path, monkeypatch
) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Wavenet-A"
    cfg.tts.voice_en_us = "en-US-Neural2-C"
    cfg.conversation.voice_zh_tw = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_en_us = "en-US-Neural2-C"
    cfg.stage.idle_reset_seconds = 0

    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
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
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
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

        # Locked quota tier must be rejected without mutating state.config
        guard.set_tier_locked("wavenet", True)
        locked_target = deepcopy(coordinator.library)
        locked_target["profiles"][0]["tts"]["ref_file"] = "cmn-TW-Wavenet-A"
        locked_target["revision"] += 1
        with pytest.raises(ProfileError) as quota_exc:
            await coordinator.apply(locked_target)
        assert quota_exc.value.status == 429
        assert quota_exc.value.extra.get("reason") == "google_tts_quota_exceeded"
        assert fake_state.config.tts.ref_file == "cmn-TW-Wavenet-B"

        # Missing credentials must also be rejected when re-applying googletts
        guard.set_tier_locked("wavenet", False)
        cred_state["value"] = _MISSING_CREDS
        with pytest.raises(ProfileError) as cred_exc:
            await coordinator.apply(locked_target)
        assert cred_exc.value.status == 400
        assert cred_exc.value.extra.get("reason") == "google_credentials_not_ready"
        assert fake_state.config.tts.ref_file == "cmn-TW-Wavenet-B"

    asyncio.run(run())
