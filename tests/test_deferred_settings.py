# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for deferred resource settings persistence and auto-apply."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import web

from src.config.schema import Config
from src.server.routes import settings as settings_routes
from src.server.routes import webrtc
from src.server.state import state


class _FakeRequest:
    def __init__(self, body=None, *, raw_error: Exception | None = None):
        self._body = body
        self._raw_error = raw_error

    async def json(self):
        if self._raw_error is not None:
            raise self._raw_error
        return self._body


@pytest.fixture
def deferred_env(tmp_path, monkeypatch):
    from src.server import deferred_settings

    saved_handlers = dict(deferred_settings._handlers)
    deferred_settings._stores.clear()
    config_path = tmp_path / "config.yaml"
    config_path.write_text("", encoding="utf-8")
    cfg = Config()
    monkeypatch.setattr(state, "config", cfg, raising=False)
    monkeypatch.setattr(state, "config_path", str(config_path), raising=False)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "switching", False, raising=False)
    monkeypatch.setattr(state, "settings_applying", False, raising=False)
    yield SimpleNamespace(
        config=cfg,
        config_path=config_path,
        pending_path=tmp_path / "pending_settings.json",
        module=deferred_settings,
    )
    deferred_settings._stores.clear()
    deferred_settings._handlers.clear()
    deferred_settings._handlers.update(saved_handlers)


def test_defer_when_connected_queues_and_returns_202(deferred_env):
    ds = deferred_env.module
    calls = []

    @ds.defer_when_connected("測試資源", lambda cfg: {"ok": True})
    async def handler(request):
        calls.append(await request.json())
        return web.json_response({"code": 0, "msg": "ok"})

    state.avatar_streams[1] = object()
    resp = asyncio.run(handler(_FakeRequest({"value": 42})))
    body = json.loads(resp.text)

    assert resp.status == 202
    assert body["code"] == 0
    assert body["pending"] is True
    assert body["pending_settings"] == {"items": ["測試資源"], "error": ""}
    assert body["data"] == {"ok": True}
    assert calls == []
    assert json.loads(deferred_env.pending_path.read_text(encoding="utf-8")) == {
        "測試資源": {"value": 42}
    }
    assert ds.pending_payload("測試資源") == {"value": 42}


def test_defer_executes_immediately_when_disconnected_and_clears_pending(deferred_env):
    ds = deferred_env.module
    calls = []

    @ds.defer_when_connected("測試資源", lambda cfg: {"ok": True})
    async def handler(request):
        calls.append(await request.json())
        return web.json_response({"code": 0, "msg": "ok", "data": {"applied": True}})

    state.avatar_streams[1] = object()
    assert asyncio.run(handler(_FakeRequest({"value": 1}))).status == 202
    assert ds.snapshot()["items"] == ["測試資源"]

    state.avatar_streams.clear()
    resp = asyncio.run(handler(_FakeRequest({"value": 2})))
    assert resp.status == 200
    assert calls == [{"value": 2}]
    assert ds.snapshot() == {"items": [], "error": ""}
    assert json.loads(deferred_env.pending_path.read_text(encoding="utf-8")) == {}


@pytest.mark.parametrize(
    "request_obj",
    [
        _FakeRequest(raw_error=ValueError("bad json")),
        _FakeRequest(raw_error=TypeError("bad type")),
        _FakeRequest(["not", "a", "dict"]),
        _FakeRequest("string"),
    ],
)
def test_defer_rejects_invalid_json_or_non_dict_with_400(deferred_env, request_obj):
    ds = deferred_env.module

    @ds.defer_when_connected("測試資源", lambda cfg: {})
    async def handler(request):
        return web.json_response({"code": 0})

    resp = asyncio.run(handler(request_obj))
    assert resp.status == 400
    assert json.loads(resp.text)["code"] == -1


@pytest.mark.parametrize("flag", ["switching", "settings_applying"])
def test_defer_returns_409_when_busy(deferred_env, monkeypatch, flag):
    ds = deferred_env.module
    monkeypatch.setattr(state, flag, True, raising=False)

    @ds.defer_when_connected("測試資源", lambda cfg: {})
    async def handler(request):
        return web.json_response({"code": 0})

    resp = asyncio.run(handler(_FakeRequest({"x": 1})))
    assert resp.status == 409
    assert json.loads(resp.text)["code"] == -1


def test_apply_pending_preserves_on_failure_and_succeeds_on_retry(deferred_env):
    ds = deferred_env.module
    attempts = []

    @ds.defer_when_connected("測試資源", lambda cfg: {})
    async def handler(request):
        payload = await request.json()
        attempts.append(payload)
        if len(attempts) == 1:
            return web.json_response({"code": -1, "msg": "boom"}, status=500)
        return web.json_response({"code": 0, "msg": "ok"})

    state.avatar_streams[1] = object()
    assert asyncio.run(handler(_FakeRequest({"v": 7}))).status == 202
    state.avatar_streams.clear()

    asyncio.run(ds.apply_pending())
    assert ds.snapshot()["items"] == ["測試資源"]
    assert "測試資源" in ds.snapshot()["error"]
    assert json.loads(deferred_env.pending_path.read_text(encoding="utf-8")) == {
        "測試資源": {"v": 7}
    }

    asyncio.run(ds.apply_pending())
    assert ds.snapshot() == {"items": [], "error": ""}
    assert attempts == [{"v": 7}, {"v": 7}]


def test_apply_pending_catches_exception_and_preserves_item(deferred_env):
    ds = deferred_env.module
    should_fail = True

    @ds.defer_when_connected("測試資源", lambda cfg: {})
    async def handler(request):
        if should_fail:
            raise RuntimeError("transient failure")
        return web.json_response({"code": 0})

    state.avatar_streams[1] = object()
    assert asyncio.run(handler(_FakeRequest({"v": 9}))).status == 202
    state.avatar_streams.clear()

    asyncio.run(ds.apply_pending())
    assert ds.snapshot()["items"] == ["測試資源"]
    assert "測試資源" in ds.snapshot()["error"]
    assert state.settings_applying is False

    should_fail = False
    asyncio.run(ds.apply_pending())
    assert ds.snapshot() == {"items": [], "error": ""}


def test_corrupt_pending_file_sets_error_and_oserror_returns_503(deferred_env, monkeypatch):
    ds = deferred_env.module
    deferred_env.pending_path.write_text("{corrupt", encoding="utf-8")
    assert ds.snapshot()["items"] == []
    assert ds.snapshot()["error"]

    @ds.defer_when_connected("測試資源", lambda cfg: {})
    async def handler(request):
        return web.json_response({"code": 0})

    def fail_write(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(ds, "atomic_write_text", fail_write)
    state.avatar_streams[1] = object()
    resp = asyncio.run(handler(_FakeRequest({"x": 1})))
    assert resp.status == 503


@pytest.mark.parametrize(
    "endpoint,label,payload,target_fn,snapshot_key",
    [
        (
            settings_routes.set_avatar,
            "數位人引擎",
            {"type": "musetalk", "avatar_id": "a1"},
            "src.server.routes.settings.apply_avatar",
            "avatar",
        ),
        (
            settings_routes.set_llm_model,
            "對話模型",
            {"provider": "ollama", "model": "qwen3:8b"},
            "src.server.routes.settings.apply_llm_model",
            "llm",
        ),
        (
            settings_routes.set_vad_settings,
            "收音設定",
            {"enabled": True},
            "src.server.routes.settings.apply_vad_settings",
            None,
        ),
        (
            settings_routes.set_stt_settings,
            "語音辨識",
            {"type": "whisper"},
            "src.server.routes.settings.apply_stt_settings",
            None,
        ),
    ],
)
def test_resource_endpoints_defer_when_connected_and_apply_when_disconnected(
    deferred_env, endpoint, label, payload, target_fn, snapshot_key
):
    ds = deferred_env.module
    fake_cur = {"avatar": {"type": "musetalk", "avatar_id": "old"}, "llm": {"model": "old"}}
    with patch(target_fn, return_value={"applied": True}) as apply_mock, patch(
        "src.server.routes.settings.current_snapshot", return_value=fake_cur
    ), patch(
        "src.server.routes.settings.vad_snapshot", return_value={"enabled": False}
    ), patch(
        "src.server.routes.settings.speech_snapshot", return_value={"stt": {"type": "funasr"}}
    ):
        state.avatar_streams[1] = object()
        resp = asyncio.run(endpoint(_FakeRequest(payload)))
        body = json.loads(resp.text)
        assert resp.status == 202
        assert body["pending"] is True
        assert label in body["pending_settings"]["items"]
        if snapshot_key is not None:
            assert body["data"] == fake_cur[snapshot_key]
        apply_mock.assert_not_called()

        state.avatar_streams.clear()
        resp_now = asyncio.run(endpoint(_FakeRequest(payload)))
        assert resp_now.status == 200
        apply_mock.assert_called_once()
        assert ds.snapshot() == {"items": [], "error": ""}


def test_get_settings_exposes_pending_settings(deferred_env):
    ds = deferred_env.module
    state.avatar_streams[1] = object()
    with patch(
        "src.server.routes.settings.current_snapshot",
        return_value={"avatar": {"type": "musetalk", "avatar_id": "old"}, "llm": {}},
    ):
        assert (
            asyncio.run(
                settings_routes.set_avatar(_FakeRequest({"type": "musetalk", "avatar_id": "next"}))
            ).status
            == 202
        )
        resp = asyncio.run(settings_routes.get_settings(_FakeRequest()))
    assert resp.status == 200
    body = json.loads(resp.text)
    assert body["data"]["pending_settings"] == {"items": ["數位人引擎"], "error": ""}
    assert ds.pending_payload("數位人引擎") == {"type": "musetalk", "avatar_id": "next"}


def test_last_webrtc_disconnect_schedules_apply_pending(deferred_env, monkeypatch):
    ds = deferred_env.module
    applied = []

    @ds.defer_when_connected("數位人引擎", lambda cfg: {})
    async def fake_set_avatar(request):
        applied.append(await request.json())
        return web.json_response({"code": 0})

    for name, value in dict(
        model_ready=True,
        model=object(),
        avatar=object(),
        reply_prewarm_ready=True,
        voice_sessions={},
        session_roles={},
        pcs=set(),
        session_cleanups={},
        session_clients={},
    ).items():
        monkeypatch.setattr(state, name, value, raising=False)

    class Peer:
        def __init__(self, configuration):
            self.connectionState = "new"

        def on(self, name):
            return lambda fn: fn

        def addTrack(self, track):
            pass

        def getTransceivers(self):
            return []

        async def setRemoteDescription(self, value):
            pass

        async def createAnswer(self):
            return SimpleNamespace(sdp="answer", type="answer")

        async def setLocalDescription(self, value):
            self.localDescription = value

        async def close(self):
            self.connectionState = "closed"

    def voice(*args, **kwargs):
        value = MagicMock()
        value.prepare = AsyncMock()
        value.close = AsyncMock()
        return value

    monkeypatch.setattr(webrtc, "RTCPeerConnection", Peer)
    monkeypatch.setattr(
        webrtc, "HumanPlayer", lambda *a, **k: SimpleNamespace(audio=object(), video=object())
    )
    monkeypatch.setattr(webrtc, "VoiceTurnSession", voice)
    monkeypatch.setattr(webrtc, "create_avatar", lambda *a: object())

    async def run():
        await webrtc.offer(_FakeRequest({"client_role": "console", "sdp": "good", "type": "offer"}))
        assert (
            await fake_set_avatar(_FakeRequest({"type": "musetalk", "avatar_id": "queued"}))
        ).status == 202
        assert applied == []

        await webrtc.close_sessions()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert applied == [{"type": "musetalk", "avatar_id": "queued"}]
        assert ds.snapshot() == {"items": [], "error": ""}

    asyncio.run(run())


def test_app_startup_applies_pending_settings(deferred_env):
    from src.server.server import create_app

    ds = deferred_env.module
    applied = []

    @ds.defer_when_connected("對話模型", lambda cfg: {})
    async def fake_set_llm(request):
        applied.append(await request.json())
        return web.json_response({"code": 0})

    state.avatar_streams[1] = object()
    assert asyncio.run(fake_set_llm(_FakeRequest({"model": "queued-model"}))).status == 202
    state.avatar_streams.clear()

    async def run():
        app = create_app()
        app.freeze()
        with patch("src.vision.proximity.proximity_service.apply_config"):
            await app.startup()

    asyncio.run(run())
    assert applied == [{"model": "queued-model"}]
    assert ds.snapshot() == {"items": [], "error": ""}


def test_offer_rejects_with_409_while_settings_applying(deferred_env, monkeypatch):
    monkeypatch.setattr(state, "settings_applying", True, raising=False)
    monkeypatch.setattr(state, "model_ready", True, raising=False)
    monkeypatch.setattr(state, "model", object(), raising=False)
    monkeypatch.setattr(state, "avatar", object(), raising=False)
    monkeypatch.setattr(state, "reply_prewarm_ready", True, raising=False)

    resp = asyncio.run(
        webrtc.offer(_FakeRequest({"client_role": "console", "sdp": "offer", "type": "offer"}))
    )
    assert resp.status == 409
    assert json.loads(resp.text)["code"] == -1


def test_apply_pending_drops_4xx_entry_and_continues_to_valid_entry(deferred_env):
    ds = deferred_env.module
    applied = []

    @ds.defer_when_connected("無效項目", lambda cfg: {})
    async def bad_handler(request):
        return web.json_response({"code": -1, "msg": "invalid"}, status=400)

    @ds.defer_when_connected("有效項目", lambda cfg: {})
    async def good_handler(request):
        applied.append(await request.json())
        return web.json_response({"code": 0, "msg": "ok"})

    state.avatar_streams[1] = object()
    assert asyncio.run(bad_handler(_FakeRequest({"v": 1}))).status == 202
    assert asyncio.run(good_handler(_FakeRequest({"v": 2}))).status == 202
    state.avatar_streams.clear()

    asyncio.run(ds.apply_pending())

    assert applied == [{"v": 2}]
    assert ds.snapshot()["items"] == []
    assert "無效項目" in ds.snapshot()["error"]
    assert json.loads(deferred_env.pending_path.read_text(encoding="utf-8")) == {}


def test_apply_pending_skips_unknown_legacy_label_and_keeps_valid_item(deferred_env):
    ds = deferred_env.module
    applied = []

    @ds.defer_when_connected("有效項目", lambda cfg: {})
    async def good_handler(request):
        applied.append(await request.json())
        return web.json_response({"code": 0, "msg": "ok"})

    deferred_env.pending_path.write_text(
        json.dumps({"舊欄位": {"v": 0}, "有效項目": {"v": 9}}, ensure_ascii=False),
        encoding="utf-8",
    )
    asyncio.run(ds.apply_pending())

    assert applied == [{"v": 9}]
    assert ds.snapshot()["items"] == []
    assert "舊欄位" in ds.snapshot()["error"]


def test_apply_pending_partial_apply_keeps_only_500_item_for_retry(deferred_env):
    ds = deferred_env.module
    calls = []
    fail_second = True

    @ds.defer_when_connected("第一項", lambda cfg: {})
    async def first_handler(request):
        calls.append(("first", await request.json()))
        return web.json_response({"code": 0, "msg": "ok"})

    @ds.defer_when_connected("第二項", lambda cfg: {})
    async def second_handler(request):
        calls.append(("second", await request.json()))
        if fail_second:
            return web.json_response({"code": -1, "msg": "boom"}, status=500)
        return web.json_response({"code": 0, "msg": "ok"})

    state.avatar_streams[1] = object()
    assert asyncio.run(first_handler(_FakeRequest({"v": 1}))).status == 202
    assert asyncio.run(second_handler(_FakeRequest({"v": 2}))).status == 202
    state.avatar_streams.clear()

    asyncio.run(ds.apply_pending())
    assert calls == [("first", {"v": 1}), ("second", {"v": 2})]
    assert ds.snapshot()["items"] == ["第二項"]
    assert "第二項" in ds.snapshot()["error"]

    fail_second = False
    asyncio.run(ds.apply_pending())
    assert calls == [("first", {"v": 1}), ("second", {"v": 2}), ("second", {"v": 2})]
    assert ds.snapshot()["items"] == []
    assert ds.snapshot()["error"] == ""
