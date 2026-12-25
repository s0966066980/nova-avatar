# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Cloud endpoint protocols and the credential and disclosure boundaries."""

import asyncio
import json
import os
import stat
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from access_helpers import access_client, same_origin
from nova_contracts.llm import Question, ReplyRequest, RetrievedChunk, TurnCommit
from nova_core.config.schema import Config
from nova_core.profiles.coordinator import initialize_roles
from nova_core.profiles.store import ProfileStore
from nova_core.server.runtime_settings import fetch_llm_catalog
from nova_core.server.state import state
from nova_llm import cloud
from nova_llm.adapter import InProcessLlmService, managed_endpoint, update_cloud_endpoint
from nova_llm.cloud_settings import CloudSettingsError, cloud_settings
from nova_llm.config_section import apply_endpoint, llm_session, reply_rules
from nova_llm.endpoints import LLMEndpoint

pytestmark = pytest.mark.llm


@pytest.fixture
def credential_file(monkeypatch, tmp_path):
    path = tmp_path / "llm_cloud.env"
    monkeypatch.setattr(cloud_settings, "path", path)
    monkeypatch.setattr(cloud_settings, "records", None)
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "NVIDIA_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    return path


def test_credentials_replace_a_file_only_as_owner_only(credential_file, monkeypatch):
    real_replace, modes = os.replace, []

    def replace(source, target):
        modes.append(stat.S_IMODE(os.stat(source).st_mode))
        real_replace(source, target)

    endpoint = managed_endpoint(Config().llm, "anthropic-claude")
    monkeypatch.setattr(os, "replace", replace)
    umask = os.umask(0)
    try:
        cloud_settings.update(endpoint, api_key="金鑰")
    finally:
        os.umask(umask)
    assert modes == [0o600]
    assert "金鑰" in credential_file.read_text(encoding="utf-8")
    assert stat.S_IMODE(credential_file.stat().st_mode) == 0o600


def test_credentials_are_not_written_through_a_symlink(credential_file, tmp_path):
    endpoint = managed_endpoint(Config().llm, "anthropic-claude")
    cloud_settings.update(endpoint, api_key="old-fixture-key")
    elsewhere = tmp_path / "elsewhere.env"
    credential_file.rename(elsewhere)
    credential_file.symlink_to(elsewhere)
    before = elsewhere.read_bytes()
    with pytest.raises(CloudSettingsError, match="符號連結"):
        cloud_settings.update(endpoint, api_key="new-fixture-key")
    assert credential_file.is_symlink() and elsewhere.read_bytes() == before
    assert cloud_settings.get(endpoint)["api_key"] == "old-fixture-key"


def test_a_failed_credential_write_keeps_the_old_file(credential_file, monkeypatch, tmp_path):
    endpoint = managed_endpoint(Config().llm, "anthropic-claude")
    cloud_settings.update(endpoint, api_key="old-fixture-key")
    before = credential_file.read_bytes()

    def boom(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(CloudSettingsError, match="無法儲存回答模型金鑰設定"):
        cloud_settings.update(endpoint, api_key="new-fixture-key")
    assert credential_file.read_bytes() == before
    assert [item.name for item in tmp_path.iterdir()] == [credential_file.name]
    assert cloud_settings.get(endpoint)["api_key"] == "old-fixture-key"


def test_a_slow_provider_is_reported_as_a_cloud_error(monkeypatch):
    async def run():
        async def hang(_request):
            await asyncio.sleep(5)

        app = web.Application()
        app.router.add_route("*", "/v1/{path:.*}", hang)
        async with TestServer(app) as server:
            endpoint = SimpleNamespace(provider="openai", base_url=str(server.make_url("/v1")),
                                       model="fixture-model", api_key="fixture-key")
            with pytest.raises(cloud.CloudModelError):
                await cloud.complete(endpoint, [{"role": "user", "content": "Hi"}], 8, timeout=0.05)
            real = cloud.aiohttp.ClientTimeout
            monkeypatch.setattr(cloud.aiohttp, "ClientTimeout", lambda **_kwargs: real(total=0.05))
            with pytest.raises(cloud.CloudModelError):
                await cloud.models(endpoint, api_key="fixture-key")
    asyncio.run(run())


@pytest.mark.parametrize("provider", ["claude", "openai-gpt", "gemini", "nim", "openai"])
def test_local_fixture_exercises_provider_headers_and_both_stream_consumers(provider):
    async def run():
        seen = []

        async def reply(request):
            body = await request.json()
            seen.append((request.path, dict(request.headers), body))
            if provider == "claude":
                events = [{"type": "content_block_delta", "delta": {"text": "OK"}},
                          {"type": "message_stop"}]
            else:
                events = [{"choices": [{"delta": {"content": "OK"}, "finish_reason": None}]},
                          {"choices": [{"delta": {}, "finish_reason": "stop"}]}]
            return web.Response(body="".join("data: " + json.dumps(e) + "\n\n" for e in events),
                                content_type="text/event-stream")

        app = web.Application()
        app.router.add_post("/v1/messages", reply)
        app.router.add_post("/v1/chat/completions", reply)
        async with TestServer(app) as server:
            llm = SimpleNamespace(provider=provider, base_url=str(server.make_url("/v1")),
                                  model="fixture-model", api_key="fixture-key")
            messages = [{"role": "system", "content": "規則"}, {"role": "user", "content": "Hello"}]
            assert await cloud.complete(llm, messages, 32) == "OK"
            assert await asyncio.to_thread(lambda: "".join(cloud.stream(llm, messages, 32))) == "OK"
        for path, headers, body in seen:
            assert body["stream"] is True and body["model"] == "fixture-model"
            if provider == "claude":
                assert path == "/v1/messages"
                assert headers["x-api-key"] == "fixture-key"
                assert headers["anthropic-version"] == "2023-06-01"
                assert body["system"] == "規則" and body["messages"] == messages[1:]
            else:
                assert path == "/v1/chat/completions"
                assert headers["Authorization"] == "Bearer fixture-key"
                assert body["messages"] == messages
                if provider == "openai-gpt":
                    assert body["store"] is False and body["max_completion_tokens"] == 32

    asyncio.run(run())


def test_key_rotation_is_validated_and_the_old_key_survives_failure(credential_file, monkeypatch):
    config = Config()
    monkeypatch.setattr(state, "config", config)
    monkeypatch.setattr(state, "roles", None)
    monkeypatch.setattr(state, "voice_sessions", {})
    endpoint = managed_endpoint(config.llm, "anthropic-claude")
    update_cloud_endpoint(endpoint, api_key="old-fixture-key")
    seen = []

    async def test_model(endpoint, model, *, api_key=None):
        seen.append((endpoint.name, model, api_key))
        if api_key == "invalid-fixture-key":
            raise cloud.CloudModelError("金鑰無效")

    monkeypatch.setattr("nova_core.server.routes.settings.llm_cloud.test_cloud_model", test_model)

    async def run():
        async with access_client() as client:
            path = "/api/llm/endpoints/anthropic-claude/credentials"
            for candidate, status in (("invalid-fixture-key", 400), ("new-fixture-key", 200)):
                response = await client.put(path, json={"model": "claude-fixture", "api_key": candidate},
                                            headers=same_origin(client))
                assert response.status == status
                assert candidate not in await response.text()
                if status == 400:
                    assert endpoint.effective()[0] == "old-fixture-key"
            apply_endpoint(config.llm, endpoint.name)
            response = await client.delete(path, headers=same_origin(client))
            assert response.status == 409

    asyncio.run(run())
    assert [call[2] for call in seen] == ["invalid-fixture-key", "new-fixture-key"]
    assert stat.S_IMODE(credential_file.stat().st_mode) == 0o600
    assert endpoint.effective()[0] == "new-fixture-key"
    relocated = LLMEndpoint(endpoint.name, endpoint.provider, "http://127.0.0.1:1234/v1")
    assert relocated.effective()[0] == ""


@pytest.mark.parametrize("selection", ("published", "pending", "previous-stage"))
def test_cannot_remove_key_used_by_enabled_specialist(credential_file, monkeypatch, tmp_path, selection):
    monkeypatch.setattr("nova_core.profiles.store.avatar_settings",
                        lambda _: {"enabled": False, "dataset_ids": []})
    config = Config()
    config.model.avatar_id = "musetalk_angela"
    library = ProfileStore(tmp_path / "profiles.yaml").initialize(config)
    library["profiles"][1]["llm"].update(endpoint="anthropic-claude", model="claude-fixture")
    library["composition"]["enabled"] = True
    endpoint = managed_endpoint(config.llm, "anthropic-claude")
    update_cloud_endpoint(endpoint, api_key="fixture-key")
    async def close():
        pass

    roles = SimpleNamespace(enabled=True, profiles_applied=selection == "published",
                            library=library,
                            pending_library=library if selection == "pending" else None,
                            snapshot=lambda: {"applying": False}, close=close)
    voice = SimpleNamespace(config=config, role_coordinator=SimpleNamespace(library=library), close=close)
    monkeypatch.setattr(state, "config", config)
    monkeypatch.setattr(state, "roles", roles)
    monkeypatch.setattr(state, "voice_sessions", {7: voice} if selection == "previous-stage" else {})
    monkeypatch.setattr(state, "session_roles", {7: "stage"} if selection == "previous-stage" else {})

    async def run():
        async with access_client() as client:
            response = await client.delete("/api/llm/endpoints/anthropic-claude/credentials",
                                           headers=same_origin(client))
            assert response.status == 409

    asyncio.run(run())
    assert endpoint.effective()[0] == "fixture-key"


def test_revoking_knowledge_keeps_safe_history_and_omits_attachments(credential_file, monkeypatch):
    config = Config()
    endpoint = apply_endpoint(config.llm, "anthropic-claude")
    update_cloud_endpoint(endpoint, api_key="fixture-key")
    service = InProcessLlmService()
    sent = []

    def stream(llm, messages, *_, **__):
        sent.append(json.dumps(messages, ensure_ascii=False))
        yield "[[MODE:SIMPLE]]\n[[SPEECH]]\n好的。\n[[END]]"

    monkeypatch.setattr(cloud, "stream", stream)

    def turn(name, answer, retrieval=(), parts=()):
        list(service.reply(ReplyRequest(
            session=llm_session(config, 1), rules=reply_rules(config),
            question=Question(text=name, parts=parts), retrieval=retrieval, turn_id=name,
        )))
        assert service.commit_turn(TurnCommit(session_id=1, turn_id=name, assistant_text=answer,
                                              terminal_reason="completed")).done

    turn("普通問題", "普通回答")
    update_cloud_endpoint(endpoint, allow_knowledge=True)
    turn("知識問題", "內部回答", (RetrievedChunk(content="內部摘錄"),),
         ({"type": "text", "text": "附件原文"},))
    assert "內部摘錄" in sent[-1]
    assert "附件原文" not in sent[-1]
    update_cloud_endpoint(endpoint, allow_knowledge=False)
    turn("追問", "請洽服務處", (RetrievedChunk(content="內部摘錄"),))
    assert "普通回答" in sent[-1]
    assert not any(value in sent[-1] for value in ("內部摘錄", "內部回答", "知識問題"))


def test_restart_uses_the_published_local_model_instead_of_a_saved_cloud_draft(tmp_path, monkeypatch):
    import nova_core.profiles.coordinator as roles

    monkeypatch.setattr("nova_core.profiles.store.avatar_settings",
                        lambda _: {"enabled": False, "dataset_ids": []})
    config = Config()
    config.model.avatar_id = "musetalk_angela"
    store = ProfileStore(tmp_path / "avatar_profiles.yaml")
    local = store.initialize(config)
    store.publish(local)
    local["profiles"][0]["llm"].update(endpoint="anthropic-claude", model="claude-fixture")
    store.save_profiles(local["profiles"], expected_revision=local["profiles_revision"])

    async def apply(self, library, *, startup=False):
        assert startup
        self.profiles_applied = True
        self.library = library

    monkeypatch.setattr(roles.RoleCoordinator, "apply", apply)
    server = SimpleNamespace(config=config, config_path=tmp_path / "config.yaml", roles=None)
    result = asyncio.run(initialize_roles(server))
    assert result.config_for_session().llm.endpoint == "llamacpp"
    assert store.load()["profiles"][0]["llm"]["endpoint"] == "anthropic-claude"


def test_model_discovery_finds_a_new_local_gguf_without_listing_its_projector(tmp_path):
    config = Config()
    config.llm.llamacpp_dir = str(tmp_path)
    service = InProcessLlmService()
    (tmp_path / "catalog-fixture.gguf").touch()
    (tmp_path / "catalog-fixture-mmproj.gguf").touch()

    result = asyncio.run(fetch_llm_catalog(config, llm=service, discover="llamacpp"))

    local = next(endpoint for endpoint in result["endpoints"] if endpoint["name"] == "llamacpp")
    assert "catalog-fixture" in {model["name"] for model in local["models"]}
    assert "catalog-fixture-mmproj" not in {model["name"] for model in local["models"]}


def test_model_discovery_can_use_a_candidate_key_without_saving_it(credential_file, monkeypatch):
    config = Config()
    monkeypatch.setattr(state, "config", config)
    seen = []

    async def list_models(endpoint, *, api_key):
        seen.append((endpoint.name, api_key))
        return ["claude-fixture"]

    monkeypatch.setattr("nova_core.server.routes.settings.llm_cloud.cloud_models", list_models)

    async def run():
        async with access_client() as client:
            response = await client.post("/api/llm/endpoints/anthropic-claude/models",
                                         headers=same_origin(client), json={"api_key": "candidate-key"})
            assert response.status == 200
            assert (await response.json())["data"] == {"models": [{"name": "claude-fixture"}]}

    asyncio.run(run())
    assert seen == [("anthropic-claude", "candidate-key")]
    assert not credential_file.exists()


@pytest.mark.parametrize(("provider", "chat", "non_chat"), [
    ("openai-gpt", "ft:gpt-mini:team:model", "text-embedding-3-small"),
    ("gemini", "gemini-flash", "gemini-live"),
    ("nim", "nvidia/nemotron", "nvidia/nv-embedqa-e5-v5"),
])
def test_hosted_model_catalog_excludes_recognized_non_chat_models(provider, chat, non_chat):
    payload = {"data": [{"id": chat}, {"id": non_chat}, {"id": chat}]}
    assert cloud._chat_model_ids(payload, provider) == [chat]


@pytest.mark.parametrize("provider", ["nim", "openai", "openai-gpt", "gemini"])
def test_json_requests_ask_compatible_services_for_json_mode(provider, monkeypatch):
    monkeypatch.setattr(cloud, "_NO_JSON_MODE", set())
    llm = SimpleNamespace(provider=provider, base_url="https://example.invalid/v1",
                          model="fixture-model", api_key="fixture-key")
    _, _, payload = cloud._chat(llm, [{"role": "user", "content": "Hi"}], 32, json_output=True)
    assert payload["response_format"] == {"type": "json_object"}
    _, _, plain = cloud._chat(llm, [{"role": "user", "content": "Hi"}], 32)
    assert "response_format" not in plain


@pytest.mark.parametrize("consumer", ["stream", "complete"])
def test_a_service_rejecting_json_mode_is_retried_without_it_and_remembered(consumer, monkeypatch):
    monkeypatch.setattr(cloud, "_NO_JSON_MODE", set())

    async def run():
        seen = []

        async def reply(request):
            body = await request.json()
            seen.append("response_format" in body)
            if "response_format" in body:
                return web.Response(status=400)
            events = [{"choices": [{"delta": {"content": '{"ok": 1}'}, "finish_reason": "stop"}]}]
            return web.Response(body="".join("data: " + json.dumps(e) + "\n\n" for e in events),
                                content_type="text/event-stream")

        app = web.Application()
        app.router.add_post("/v1/chat/completions", reply)
        async with TestServer(app) as server:
            llm = SimpleNamespace(provider="nim", base_url=str(server.make_url("/v1")),
                                  model="fixture-model", api_key="fixture-key")
            messages = [{"role": "user", "content": "Hi"}]

            async def call():
                if consumer == "complete":
                    return await cloud.complete(llm, messages, 32, json_output=True)
                return await asyncio.to_thread(
                    lambda: "".join(cloud.stream(llm, messages, 32, json_output=True)))

            assert await call() == '{"ok": 1}'
            assert await call() == '{"ok": 1}'
        return seen

    # First call tries JSON mode, then falls back; the second skips it.
    assert asyncio.run(run()) == [True, False, False]
