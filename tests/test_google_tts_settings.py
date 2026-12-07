# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for Google Cloud TTS server settings, quota endpoints, and bilingual sessions."""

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
from src.tts import google_auth, google_billing, google_quota
from src.tts.engines.google import clear_google_voices_cache
from src.tts.google_billing import BillingExportConfig
from src.tts.google_quota import GoogleTTSQuotaGuard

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


def test_speech_snapshot_includes_googletts_metadata_voices_and_quota(tmp_path: Path) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    cfg = Config()
    cfg.tts.speaking_rate = 1.2

    with patch.object(google_quota, "get_default_quota_guard", return_value=guard), patch.object(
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
    assert set(engines) == {"edgetts", "googletts"}
    assert engines["googletts"]["available"] is False
    assert engines["googletts"]["credentials_ready"] is False

    assert snap["google_credentials_ready"] is False
    assert "config/google_tts.env" in snap["google_credentials_hint"]
    assert snap["speaking_rate"] == pytest.approx(1.2)
    assert any(v["id"] == "cmn-TW-Standard-A" for v in snap["google_voices_zh_tw"])
    assert any(v["id"] == "en-US-Standard-C" for v in snap["google_voices_en_us"])
    assert snap["google_quota"]["allow_overage"] is False
    assert snap["google_quota"]["tiers"]["standard"]["free_limit"] == 4_000_000


def test_apply_googletts_rejects_missing_credentials(tmp_path: Path) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    cfg = Config()

    with patch.object(google_quota, "get_default_quota_guard", return_value=guard), patch.object(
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
def test_apply_googletts_rejects_invalid_speaking_rate(tmp_path: Path, bad_rate) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    cfg = Config()

    with patch.object(google_quota, "get_default_quota_guard", return_value=guard), patch.object(
        google_auth, "credentials_status", return_value=_READY_CREDS
    ):
        with pytest.raises(SettingsError) as exc_info:
            apply_tts_settings(
                cfg,
                {"type": "googletts", "speaking_rate": bad_rate},
                session_count=0,
            )

    assert exc_info.value.status == 400


def test_apply_googletts_rejects_invalid_or_quota_locked_voice(tmp_path: Path) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    guard.set_tier_locked("wavenet", True)
    cfg = Config()

    with patch.object(google_quota, "get_default_quota_guard", return_value=guard), patch.object(
        google_auth, "credentials_status", return_value=_READY_CREDS
    ), patch.object(
        google_billing, "resolve_billing_config", return_value=BillingExportConfig(configured=False)
    ), patch(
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

        with pytest.raises(SettingsError) as locked_exc:
            apply_tts_settings(
                cfg,
                {
                    "type": "googletts",
                    "voice_zh_tw": "cmn-TW-Wavenet-A",
                    "voice_en_us": "en-US-Standard-C",
                },
                session_count=0,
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
        synthesized_requests.append(json)
        return _FakeResponse(200, {"audioContent": audio_b64})

    with patch.object(google_quota, "get_default_quota_guard", return_value=guard), patch.object(
        google_auth, "credentials_status", return_value=_READY_CREDS
    ), patch.object(
        google_billing, "resolve_billing_config", return_value=BillingExportConfig(configured=False)
    ), patch.object(google_auth, "get_access_token", return_value="tok-preview"), patch(
        "src.tts.engines.google.requests.get",
        side_effect=RuntimeError("offline"),
    ), patch(
        "src.tts.engines.google.requests.post",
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
    # en-US changed from default while zh-TW also changed -> preview uses zh-TW or en-US
    # Because locale is en-US and voice_en_us changed, check preview text & quota deduction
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
    assert cfg.tts.speaking_rate == pytest.approx(1.25)
    assert cfg.conversation.voice_zh_tw == "cmn-TW-Wavenet-B"
    assert cfg.conversation.voice_en_us == "en-US-Neural2-C"

    assert restored.tts.type == "googletts"
    assert restored.tts.ref_file == "en-US-Neural2-C"
    assert restored.tts.speaking_rate == pytest.approx(1.25)
    assert restored.conversation.voice_zh_tw == "cmn-TW-Wavenet-B"
    assert restored.conversation.voice_en_us == "en-US-Neural2-C"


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
    monkeypatch.setenv("NOVA_ADMIN_PASSWORD", "admin-secret")
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
    monkeypatch.setattr(google_auth, "credentials_status", lambda: _READY_CREDS)
    monkeypatch.setattr(
        google_billing,
        "resolve_billing_config",
        lambda **_kw: BillingExportConfig(configured=False),
    )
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
        ]
    }
    monkeypatch.setattr(
        "src.tts.engines.google.requests.get",
        lambda *_a, **_k: _FakeResponse(200, api_payload),
    )

    async def run() -> None:
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            # Unauthenticated callers must get 401
            assert (await client.get("/api/tts/google/quota")).status == 401
            assert (
                await client.post("/api/tts/google/quota", json={"allow_overage": True})
            ).status == 401
            assert (await client.post("/api/tts/google/voices/refresh")).status == 401

            login_resp = await client.post("/api/admin/login", json={"password": "admin-secret"})
            assert login_resp.status == 200

            # GET quota
            resp = await client.get("/api/tts/google/quota")
            assert resp.status == 200
            body = (await resp.json())["data"]
            assert body["credentials"]["ready"] is True
            assert body["quota"]["tiers"]["standard"]["used"] == 1000
            assert body["quota"]["allow_overage"] is False

            # POST allow_overage and tier lock
            resp = await client.post(
                "/api/tts/google/quota",
                json={
                    "allow_overage": True,
                    "tier": "standard",
                    "locked": True,
                },
            )
            assert resp.status == 200
            updated = (await resp.json())["data"]["quota"]
            assert updated["allow_overage"] is True
            assert updated["tiers"]["standard"]["used"] == 1000
            assert updated["tiers"]["standard"]["manually_locked"] is True

            # Reject deprecated used_offset and nonexistent tier with HTTP 400
            bad_offset_resp = await client.post(
                "/api/tts/google/quota",
                json={
                    "allow_overage": False,
                    "tier": "standard",
                    "used_offset": 5000,
                    "locked": False,
                },
            )
            assert bad_offset_resp.status == 400
            still_snap = guard.quota_snapshot()
            assert still_snap["allow_overage"] is True
            assert still_snap["tiers"]["standard"]["used"] == 1000
            assert still_snap["tiers"]["standard"]["manually_locked"] is True
            bad_tier = await client.post(
                "/api/tts/google/quota",
                json={"tier": "nonexistent", "locked": True},
            )
            assert bad_tier.status == 400

            # Force refresh voices
            refresh_resp = await client.post("/api/tts/google/voices/refresh")
            assert refresh_resp.status == 200
            refresh_data = (await refresh_resp.json())["data"]
            assert refresh_data["source"] == "api"
            assert refresh_data["cached"] is False
            assert [v["id"] for v in refresh_data["zh_tw"]] == ["cmn-TW-Wavenet-A"]
            assert [v["id"] for v in refresh_data["en_us"]] == ["en-US-Chirp3-HD-Aoede"]

    asyncio.run(run())


def test_googletts_list_conversations_and_session_switch_enforces_credentials_and_quota(
    tmp_path: Path, monkeypatch
) -> None:
    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    # Lock standard tier; leave wavenet & neural2 available
    guard.set_tier_locked("standard", True)

    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_zh_tw = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_en_us = "en-US-Neural2-C"

    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "voice_sessions", {})
    monkeypatch.setattr(google_quota, "get_default_quota_guard", lambda: guard)
    monkeypatch.setattr(
        google_billing,
        "resolve_billing_config",
        lambda **_kw: BillingExportConfig(configured=False),
    )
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

        # Blocked standard voice must fail and keep original settings
        with pytest.raises(RuntimeError, match="google_tts_quota_exceeded"):
            await session.apply_conversation({"voice_zh_tw": "cmn-TW-Standard-A"})
        assert session._conversation["voice_zh_tw"] == "cmn-TW-Wavenet-A"
        assert session.avatar.config.tts.ref_file == "cmn-TW-Wavenet-A"
        assert any(
            ev.get("type") == "conversation_settings_error"
            and ev.get("error") == "google_tts_quota_exceeded"
            for ev in events
        )

        # Missing credentials must fail clearly
        events.clear()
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

        # Valid switch when credentials ready & target tier unblocked
        cred_state["value"] = _READY_CREDS
        await session.apply_conversation({"locale": "en-US", "voice_en_us": "en-US-Neural2-D"})
        assert session._conversation["locale"] == "en-US"
        assert session.avatar.config.tts.ref_file == "en-US-Neural2-D"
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

    cfg = Config()
    cfg.tts.type = "googletts"
    avatar = _FakeAvatar(cfg)
    session = VoiceTurnSession(12, cfg, avatar, presenter="stage")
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

    with patch("src.server.voice_session.commit_session_history", return_value=True) as commit:
        avatar.on_fragment_failed(failed_meta, "google_tts_quota_exceeded")

    commit.assert_called_once_with(
        12,
        "turn-gq",
        assistant_text=expected_played,
        terminal_reason=expected_commit_reason,
    )
    assert avatar.flush_count == 1
    assert session._turn_id is None

    committed = next(ev for ev in events if ev.get("type") == "turn_committed")
    assert committed["played_text"] == expected_played
    assert committed["reason"] == expected_commit_reason

    error_event = next(ev for ev in events if ev.get("state") == "error")
    assert error_event["error"] == "google_tts_quota_exceeded"
    assert "error_message" not in error_event
    serialized_events = json.dumps(events, ensure_ascii=False)
    for forbidden in ("額度", "計費", "GCP", "Google"):
        assert forbidden not in serialized_events
    asyncio.run(session.close())
