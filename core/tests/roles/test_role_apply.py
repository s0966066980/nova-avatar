# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from copy import deepcopy

import pytest

from nova_core.profiles.store import ProfileError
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
async def test_reply_failure_after_handoff_keeps_the_destination_and_flushes_unplayed_audio(field):
    from threading import Event

    from llm_fakes import started
    from nova_contracts.llm import ModelChunk, SpeechEnd, SpokenDelta
    from nova_llm.adapter import CloudModelError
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
