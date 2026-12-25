# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import asyncio
from copy import deepcopy
from threading import Event

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from nova_core.profiles.store import ProfileError
from nova_llm.adapter import CloudModelError
from role_fakes import async_test, field  # noqa: F401

pytestmark = pytest.mark.conversation


@async_test
async def test_missing_specialist_key_rejects_all_changes_to_the_active_composition(field, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("nova_llm.cloud_settings.cloud_settings.path",
                        field.store.path.with_name("empty-cloud.env"))
    monkeypatch.setattr("nova_llm.cloud_settings.cloud_settings.records", None)
    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    before = deepcopy(field.library)
    field.store.publish(before)
    target = deepcopy(before)
    target["revision"] += 1
    next(p for p in target["profiles"] if p["id"] == "weather")["llm"].update(
        endpoint="anthropic-claude", model="fixture-claude")

    with pytest.raises(ProfileError, match="天氣助手.*API Key"):
        await field.apply(target)

    assert field.store.load_active() == before
    assert field.config_for_session().role_library_snapshot == before


@pytest.mark.parametrize("native_tags", [True, False])
@async_test
async def test_missing_ollama_model_keeps_the_active_composition(field, monkeypatch, native_tags):
    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    before = deepcopy(field.library)
    await field.apply(before)
    target = deepcopy(before)
    target["revision"] += 1
    specialist = next(p for p in target["profiles"] if p["id"] == "weather")
    specialist["llm"].update(endpoint="venue-ollama", model="not-installed")

    async def tags(request):
        if request.headers.get("Authorization") != "Bearer fixture-private-key" or not native_tags:
            return web.Response(status=401)
        return web.json_response({"models": [{"name": "available:latest"}]})

    async def models(request):
        if request.headers.get("Authorization") != "Bearer fixture-private-key":
            return web.Response(status=401)
        return web.json_response({"data": [{"id": "available:latest"}]})

    app = web.Application()
    app.router.add_get("/api/tags", tags)
    app.router.add_get("/v1/models", models)
    async with TestServer(app) as provider:
        field.state.config.llm.endpoints = {
            "llamacpp": {"provider": "llamacpp", "base_url": field.state.config.llm.base_url},
            "venue-ollama": {"provider": "ollama", "base_url": str(provider.make_url("/v1")),
                             "api_key": "fixture-private-key"},
        }
        with pytest.raises(ProfileError, match="天氣助手.*not-installed"):
            await field.apply(target)
        assert field.store.load_active() == before
        assert field.config_for_session().role_library_snapshot == before

        specialist["llm"]["model"] = "available"
        await field.apply(target)
        assert field.store.load_active() == target


@pytest.mark.parametrize(("field_name", "voice", "locale"), [
    ("ref_file", "zh-TW-BogusNeural", "台灣華語"),
    ("voice_en_us", "en-US-BogusNeural", "美式英語"),
])
@async_test
async def test_invalid_edge_voice_keeps_the_active_composition(field, monkeypatch, field_name, voice, locale):
    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    before = deepcopy(field.library)
    await field.apply(before)
    target = deepcopy(before)
    target["revision"] += 1
    next(p for p in target["profiles"] if p["id"] == "weather")["tts"][field_name] = voice

    with pytest.raises(ProfileError, match=f"天氣助手.*{locale}"):
        await field.apply(target)

    assert field.store.load_active() == before
    assert field.config_for_session().role_library_snapshot == before


@async_test
async def test_startup_and_subsequent_apply_keep_an_existing_unlisted_edge_voice(field, monkeypatch):
    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    previous = deepcopy(field.library)
    specialist = next(p for p in previous["profiles"] if p["id"] == "weather")
    specialist["tts"]["voice_en_us"] = "en-US-AnaNeural"
    field.store.publish(previous)
    await field.apply(field.store.load_active(), startup=True)
    assert field.snapshot()["member_ids"] == ["weather"]

    target = deepcopy(previous)
    target["revision"] += 1
    await field.apply(target)
    assert field.store.load_active() == target


@async_test
async def test_repeated_request_cancellation_waits_for_greeting_publication(field, monkeypatch):
    from role_fakes import wait_until

    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    before = deepcopy(field.library)
    await field.apply(before)
    saved = field.store.load()
    next(p for p in saved["profiles"] if p["id"] == "main")["greeting"]["scripts"] = ["您好。"]
    saved = field.store.save_profiles(saved["profiles"], expected_revision=saved["profiles_revision"])
    started, finish = Event(), Event()
    publish = field.store.publish

    def delayed_publication(library):
        started.set()
        assert finish.wait(3)
        publish(library)

    monkeypatch.setattr(field.store, "publish", delayed_publication)
    applying = asyncio.create_task(field.apply_greeting("main", expected_revision=saved["revision"]))
    try:
        await wait_until(started.is_set)
        for _ in range(2):
            applying.cancel()
            await asyncio.sleep(0)
        assert field.snapshot()["applying"]
        assert not applying.done()
    finally:
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await applying

    assert field.store.load_active() == field.config_for_session().role_library_snapshot
    assert field.config_for_session().greeting.scripts == ["您好。"]


@async_test
async def test_failed_publish_restores_the_previous_managed_model(field, monkeypatch):
    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    before = deepcopy(field.library)
    await field.apply(before)
    original = field.store.active_path.with_name("retained-active.yaml")
    field.store.active_path.rename(original)
    field.store.active_path.symlink_to(original)
    target = deepcopy(before)
    target["revision"] += 1
    for p in target["profiles"]:
        p["llm"]["model"] = "alternate-local-model"

    with pytest.raises(ProfileError, match="符號連結"):
        await field.apply(target)

    assert [server.model for server in field.state.llm.local_servers] == [
        before["profiles"][0]["llm"]["model"], "alternate-local-model", before["profiles"][0]["llm"]["model"]]
    assert field.config_for_session().role_library_snapshot == before


@async_test
async def test_repeated_request_cancellation_waits_for_role_publication(field, monkeypatch):
    from role_fakes import wait_until

    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    before = deepcopy(field.library)
    await field.apply(before)
    target = deepcopy(before)
    target["revision"] += 1
    started = Event()
    finish = Event()
    publish = field.store.publish

    def delayed_publication(library):
        started.set()
        assert finish.wait(3)
        publish(library)

    monkeypatch.setattr(field.store, "publish", delayed_publication)
    applying = asyncio.create_task(field.apply(target))
    try:
        await wait_until(started.is_set)
        for _ in range(2):
            applying.cancel()
            await asyncio.sleep(0)
        assert field.snapshot()["applying"]
        assert not applying.done()
    finally:
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await applying

    assert field.store.load_active() == target
    assert field.config_for_session().role_library_snapshot == target


@async_test
async def test_disconnect_during_failed_validation_still_applies_the_queued_composition(field, monkeypatch):
    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-key")
    before = deepcopy(field.library)
    await field.apply(before)
    field.state.avatar_streams[7] = None
    queued = deepcopy(before)
    queued["revision"] += 1
    assert (await field.apply(queued))["pending"]
    failing = deepcopy(queued)
    failing["revision"] += 1
    next(p for p in failing["profiles"] if p["id"] == "weather")["llm"].update(
        endpoint="anthropic-claude", model="invalid-model")
    started = asyncio.Event()
    finish = asyncio.Event()

    async def failed_probe(*args, **kwargs):
        started.set()
        await finish.wait()
        raise CloudModelError("fixture failure")

    monkeypatch.setattr("nova_core.profiles.coordinator.test_cloud_model", failed_probe)
    applying = asyncio.create_task(field.apply(failing))
    await asyncio.wait_for(started.wait(), timeout=3)
    field.state.avatar_streams.clear()
    pending = asyncio.create_task(field.apply_pending())
    await asyncio.sleep(0)
    finish.set()
    with pytest.raises(ProfileError, match="天氣助手.*invalid-model"):
        await applying
    await pending

    assert field.store.load_active() == queued
    assert field.config_for_session().role_library_snapshot == queued


@async_test
async def test_apply_requires_cloud_confirmation_for_the_exact_saved_revision(field, monkeypatch):
    from access_helpers import access_client, same_origin
    from nova_core.server.state import state

    monkeypatch.setattr(state, "roles", field)
    monkeypatch.setattr(state, "config", field.state.config)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-key")
    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    probed = []

    async def probe(endpoint, model, *, api_key):
        probed.append((endpoint.name, model))

    monkeypatch.setattr("nova_core.profiles.coordinator.test_cloud_model", probe)
    saved = field.store.load()
    for profile in saved["profiles"]:
        if profile["id"] == "weather":
            profile["llm"].update(endpoint="anthropic-claude", model="fixture-claude")
    saved = field.store.save_profiles(saved["profiles"], expected_revision=saved["profiles_revision"])
    saved, _ = field.store.update_composition(
        enabled=True, expected_revision=saved["composition"]["revision"])

    async with access_client() as client:
        information = await (await client.get("/api/profiles")).json()
        assert information["cloud_roles"] == [{"name": "天氣助手", "endpoint": "anthropic-claude"}]
        for payload in ({}, {"expected_revision": saved["revision"] - 1, "confirm_cloud": True}):
            response = await client.post("/api/profiles/apply", json=payload, headers=same_origin(client))
            assert response.status == 409
        assert not probed
        response = await client.post(
            "/api/profiles/apply", json={"expected_revision": saved["revision"], "confirm_cloud": True},
            headers=same_origin(client))
        assert response.status == 200
    assert probed == [("anthropic-claude", "fixture-claude")]
    assert field.store.load_active()["revision"] == saved["revision"]


@async_test
async def test_routing_provider_failure_ends_the_turn_without_a_clarification(field):
    from role_fakes import answers, connect

    def provider_failure(*args):
        raise CloudModelError("fixture routing unavailable")

    field.router = provider_failure
    answers(field, "尚未核准的回答")
    voice, events = connect(field, presenter="stage")
    try:
        accepted = await voice.start_text_turn("請幫我找合適的角色")
        await voice._turn_task
        assert not voice.avatar.messages
        assert any(event["type"] == "state" and event.get("error") == "pipeline_error"
                   and event.get("turn_id") == accepted["turn_id"] for event in events)
        assert voice.role_coordinator.current_id == "main"
        assert voice.role_coordinator.input_allowed(voice)
    finally:
        await voice.close()


@async_test
async def test_reply_failure_after_handoff_keeps_the_destination_and_flushes_unplayed_audio(field):
    from llm_fakes import started
    from nova_contracts.llm import ModelChunk, SpeechEnd, SpokenDelta
    from role_fakes import answers, connect, route_to, wait_until

    release_error = Event()
    pending_text = "這段回答尚未播放。"

    def failed_reply(request):
        yield started(request)
        yield ModelChunk(llm_sequence=0)
        yield SpokenDelta(text=pending_text, llm_sequence=0)
        yield SpeechEnd()
        release_error.wait(4)
        raise CloudModelError("fixture provider unavailable")

    field.library["composition"]["members"][0]["tools"]["weather"]["enabled"] = False
    field.router = lambda *_: route_to("weather")
    answers(field, lambda request: failed_reply(request) if request.session.profile_id == "weather" else "來源角色")
    voice, events = connect(field, presenter="stage")
    voice._media_player = None
    roles = voice._role_coordinator
    roles.edge = lambda *_: {"kind": "effect", "effect": "fade", "duration": 0.001}
    try:
        await voice.start_text_turn("請問天氣")
        await voice._turn_task
        _, announcement = voice.avatar.messages[-1]
        voice.on_output_audio_frame({**announcement, "fragment_end": True}, True)
        voice.on_output_audio(True)
        for _ in range(3):
            voice.on_output_audio(False)
        await wait_until(lambda: any(pending_text in text for text, _ in voice.avatar.messages))
        release_error.set()
        await wait_until(lambda: any(e["type"] == "state" and e.get("error") == "pipeline_error" for e in events))
        assert roles.current_id == "weather"
        assert voice.avatar.messages == []
        assert roles.input_allowed(voice)
    finally:
        release_error.set()
        await voice.close()


class _Engine:
    """A weak-referenceable stand-in for a loaded model or its assets."""


def _switch_setup(field, monkeypatch, prepare):
    from types import SimpleNamespace

    monkeypatch.setattr("nova_render.catalog.avatar_bootable", lambda *_: (True, ""))
    monkeypatch.setattr("nova_render.catalog.avatar_uses_green_screen", lambda *_: True)
    field.state.model, field.state.avatar = _Engine(), _Engine()
    field.state.model_ready = True
    field.state.avatar_service = SimpleNamespace(
        bootable=lambda *_: SimpleNamespace(bootable=True, reason=""),
        uses_green_screen=lambda *_: True, prepare_model=prepare)
    target = deepcopy(field.library)
    target["composition"]["enabled"] = False
    next(p for p in target["profiles"] if p["id"] == target["composition"]["main"]["profile_id"])["engine"] = "fake"
    return target


@async_test
async def test_engine_switch_releases_the_old_engine(field, monkeypatch):
    import gc
    import weakref

    new_model, new_assets = _Engine(), _Engine()
    target = _switch_setup(field, monkeypatch, lambda config: (new_model, new_assets))
    old_model, old_avatar = weakref.ref(field.state.model), weakref.ref(field.state.avatar)
    collected = []
    real_collect = gc.collect
    monkeypatch.setattr("nova_core.profiles.coordinator.gc.collect", lambda: collected.append(1) or real_collect())

    await field.apply(target)

    assert field.state.model is new_model and field.state.avatar is new_assets
    assert collected
    assert old_model() is None and old_avatar() is None


@async_test
async def test_engine_switch_release_tolerates_missing_torch(field, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "torch", None)
    target = _switch_setup(field, monkeypatch, lambda config: (_Engine(), _Engine()))
    await field.apply(target)
    assert field.phase == "disabled" and field.state.model_ready


@async_test
async def test_apply_loads_the_model_when_startup_left_none(field, monkeypatch):
    """The startup avatar may have been deleted; the same engine still needs its model."""
    new_model, new_assets = _Engine(), _Engine()
    target = _switch_setup(field, monkeypatch, lambda config: (new_model, new_assets))
    main_id = target["composition"]["main"]["profile_id"]
    next(p for p in target["profiles"] if p["id"] == main_id)["engine"] = "musetalk"
    field.state.model = field.state.avatar = None
    field.state.model_ready = False

    await field.apply(target)

    assert field.state.model is new_model and field.state.avatar is new_assets
    assert field.state.model_ready


@async_test
async def test_failed_engine_switch_keeps_the_old_engine_usable(field, monkeypatch):
    def fail(config):
        raise RuntimeError("out of memory")

    target = _switch_setup(field, monkeypatch, fail)
    old_model, old_avatar, before = field.state.model, field.state.avatar, deepcopy(field.library)

    with pytest.raises(ProfileError) as error:
        await field.apply(target)

    assert error.value.status == 503
    assert field.state.model is old_model and field.state.avatar is old_avatar
    assert field.state.config.model.type == "musetalk" and field.state.model_ready
    assert field.library == before


@async_test
async def test_transition_green_screen_message_is_not_musetalk_specific(field, monkeypatch):
    target = _switch_setup(field, monkeypatch, lambda config: (_Engine(), _Engine()))
    target["composition"]["enabled"] = True
    for profile in target["profiles"]:
        profile["engine"] = "fake"
    field.state.avatar_service.uses_green_screen = lambda *_: False
    with pytest.raises(ProfileError) as error:
        await field.apply(target)
    assert "綠幕" in str(error.value) and "MuseTalk" not in str(error.value)
