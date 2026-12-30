# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Choosing another set of MuseTalk UNet weights from the console."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from nova_core.config import overrides
from nova_core.config.loader import dict_to_config
from nova_core.config.schema import Config
from nova_core.server import deferred_settings
from nova_core.server.routes import settings
from nova_core.server.runtime_settings import SettingsError, apply_musetalk_weights
from nova_core.server.state import state
from nova_render import weights

pytestmark = pytest.mark.runtime


@pytest.fixture
def anime(tmp_path, monkeypatch):
    monkeypatch.setattr(weights, "get_models_dir", lambda: tmp_path)
    folder = tmp_path / "musetalk/weights/anime"
    folder.mkdir(parents=True)
    (folder / "unet.pth").write_bytes(b"x")
    (folder / "musetalk.json").write_text(json.dumps(weights.INTERFACE))
    (folder / "info.json").write_text(json.dumps({"label": "動漫", "description": "測試"}))
    return folder


@pytest.fixture
def running(anime, tmp_path, monkeypatch):
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime.yaml")
    config = Config()
    config.model.type = "musetalk"
    for name, value in {"config": config, "model": "old", "avatar": "frames", "model_ready": True, "switching": False}.items():
        monkeypatch.setattr(state, name, value)
    avatars = Mock()
    avatars.list_musetalk_weights.side_effect = weights.list_weights
    avatars.list_archived_musetalk_weights.side_effect = weights.list_archived_weights
    avatars.musetalk_uploads_allowed.return_value = True
    avatars.prepare_model.return_value = ("new", "frames")
    return config, avatars


def test_catalog_lists_the_original_first_and_hides_unusable_folders(anime):
    broken = anime.parent / "broken"
    broken.mkdir()
    other = anime.parent / "other"
    other.mkdir()
    (other / "unet.pth").write_bytes(b"x")
    (other / "musetalk.json").write_text(json.dumps({**weights.INTERFACE, "in_channels": 4}))
    assert [(item["id"], item["label"]) for item in weights.list_weights()] == [
        ("", "MuseTalk 1.5（原始）"), ("anime", "動漫")]


def test_config_may_shrink_the_original_architecture_but_never_grow_it(anime):
    def check(**changes):
        (anime / "musetalk.json").write_text(json.dumps({**weights.INTERFACE, **changes}))
        weights.weights_files("anime")

    check(layers_per_block=[1, 1, 1, 1], block_out_channels=[320, 640, 1280, 1280], _name_or_path="x")
    for changes in (
        {"block_out_channels": [320, 640, 1280, 128000]}, {"block_out_channels": [320] * 5},
        {"layers_per_block": 1000}, {"layers_per_block": [3, 3, 3, 3]}, {"layers_per_block": -1},
        {"transformer_layers_per_block": 100}, {"num_class_embeds": 10**9}, {"unknown": 1},
    ):
        with pytest.raises(ValueError):
            check(**changes)


@pytest.mark.parametrize("weights_id", ["", "..", "../anime", "/etc", "missing"])
def test_files_are_only_resolved_inside_the_managed_folder(anime, weights_id):
    with pytest.raises(ValueError):
        weights.weights_files(weights_id)


def test_switch_loads_the_new_model_and_survives_a_restart(running):
    config, avatars = running
    result = apply_musetalk_weights(config, "anime", session_count=0, avatars=avatars)
    assert result["selected"] == "anime"
    assert avatars.prepare_model.call_args.args[0].model.musetalk.weights == "anime"
    assert state.model == "new"
    assert dict_to_config(overrides.load_runtime_overrides()).model.musetalk.weights == "anime"
    apply_musetalk_weights(config, "", session_count=0, avatars=avatars)
    assert config.model.musetalk.weights == ""


def test_failed_load_keeps_the_running_model_and_setting(running):
    config, avatars = running
    avatars.prepare_model.side_effect = RuntimeError("bad weights")
    with pytest.raises(SettingsError):
        apply_musetalk_weights(config, "anime", session_count=0, avatars=avatars)
    assert (state.model, state.model_ready, config.model.musetalk.weights) == ("old", True, "")


@pytest.mark.parametrize("weights_id", ["missing", "../anime", None, 3])
def test_unknown_weights_are_refused(running, weights_id):
    config, avatars = running
    with pytest.raises(SettingsError):
        apply_musetalk_weights(config, weights_id, session_count=0, avatars=avatars)
    avatars.prepare_model.assert_not_called()


def test_connected_peers_and_other_engines_do_not_reload(running):
    config, avatars = running
    with pytest.raises(SettingsError) as refused:
        apply_musetalk_weights(config, "anime", session_count=1, avatars=avatars)
    assert refused.value.status == 409
    config.model.type = "fake"
    apply_musetalk_weights(config, "anime", session_count=0, avatars=avatars)
    assert config.model.musetalk.weights == "anime"
    avatars.prepare_model.assert_not_called()


def test_choice_made_during_a_conversation_waits_for_disconnection(running, tmp_path, monkeypatch):
    config, avatars = running
    monkeypatch.setattr(state, "avatar_service", avatars, raising=False)
    monkeypatch.setattr(state, "config_path", str(tmp_path / "config.yaml"))
    monkeypatch.setattr(state, "avatar_streams", {1: object()})
    monkeypatch.setattr(state, "settings_applying", False)
    monkeypatch.setattr(deferred_settings, "_stores", {})

    async def run():
        request = SimpleNamespace(json=AsyncMock(return_value={"weights": "anime"}))
        assert (await settings.set_musetalk_weights(request)).status == 202
        avatars.prepare_model.assert_not_called()
        state.avatar_streams.clear()
        await deferred_settings.apply_pending()

    asyncio.run(run())
    assert config.model.musetalk.weights == "anime"


def test_custom_weights_never_use_the_engine_built_from_the_original(anime, monkeypatch):
    import nova_render.musetalk.avatar as module
    from nova_render.factory import prepare_avatar_model

    config = Config()
    config.model.type = "musetalk"
    config.model.musetalk.weights = "anime"
    config.model.musetalk.unet_engine_path = "unet.engine"
    config.model.musetalk.vae_engine_path = "vae.engine"
    loader = Mock()
    monkeypatch.setattr(module, "load_model", loader)
    monkeypatch.setattr(module, "load_avatar", lambda _: "avatar")
    monkeypatch.setattr(module, "warm_up", Mock())
    prepare_avatar_model(config)
    loader.assert_called_once_with(
        vae_engine_path="vae.engine", unet_files=(anime / "unet.pth", anime / "musetalk.json"))


def _upload(parts):
    class Part:
        def __init__(self, name, data):
            self.name, self.data = name, data

        async def read_chunk(self, size):
            chunk, self.data = self.data[:size], self.data[size:]
            return chunk

    queue = [Part(*item) for item in parts]
    reader = SimpleNamespace(next=AsyncMock(side_effect=[*queue, None]))
    return SimpleNamespace(multipart=AsyncMock(return_value=reader))


def test_upload_adds_a_set_without_replacing_or_leaving_partial_files(running, monkeypatch):
    from nova_render.adapter import InProcessAvatarService

    monkeypatch.setattr(state, "avatar_service", InProcessAvatarService(), raising=False)
    monkeypatch.setattr(weights, "version", lambda _name: "2.10.0+cu126")
    good = json.dumps(weights.INTERFACE).encode()

    def send(name, config=good):
        parts = [("name", name.encode()), ("config", config), ("unet", b"weights")]
        return asyncio.run(settings.upload_musetalk_weights(_upload(parts))).status

    assert send("real") == 200
    assert [item["id"] for item in weights.list_weights()] == ["", "anime", "real"]
    assert [send("anime"), send("../x"), send("bad", b"{}")] == [400, 400, 400]
    assert sorted(path.name for path in weights.weights_root().iterdir()) == ["anime", "real"]


@pytest.mark.parametrize("torch_version, allowed", [
    ("2.5.0+cu124", False), ("2.9.1", False), ("2.10.0", True), ("3.0.0", True)])
def test_upload_needs_a_pytorch_that_loads_untrusted_weights_safely(running, monkeypatch, torch_version, allowed):
    from nova_render.adapter import InProcessAvatarService

    monkeypatch.setattr(state, "avatar_service", InProcessAvatarService(), raising=False)
    monkeypatch.setattr(weights, "version", lambda _name: torch_version)
    parts = [("name", b"real"), ("config", json.dumps(weights.INTERFACE).encode()), ("unet", b"weights")]
    assert asyncio.run(settings.upload_musetalk_weights(_upload(parts))).status == (200 if allowed else 400)
    assert sorted(path.name for path in weights.weights_root().iterdir()) == ["anime", "real"][:1 + allowed]
    data = json.loads(asyncio.run(settings.get_musetalk_weights(None)).body)["data"]
    assert data["can_upload"] is allowed


def test_delete_moves_only_an_unused_set_to_the_recycle_bin(running, anime):
    from nova_core.server.runtime_settings import delete_musetalk_weights

    config, avatars = running
    avatars.delete_musetalk_weights.side_effect = weights.delete_weights

    def delete(weights_id, pending_id=""):
        return delete_musetalk_weights(config, weights_id, pending_id=pending_id, avatars=avatars)

    config.model.musetalk.weights = "anime"
    for arguments in (("anime",), ("",), ("..",), (".deleted",)):
        with pytest.raises(SettingsError):
            delete(*arguments)
    config.model.musetalk.weights = ""
    with pytest.raises(SettingsError):
        delete("anime", pending_id="anime")
    assert anime.is_dir()
    assert [item["id"] for item in delete("anime")["items"]] == [""]
    assert len(list((weights.weights_root() / ".deleted").glob("anime-*/unet.pth"))) == 1


def test_recycle_bin_restores_or_permanently_erases_only_listed_entries(anime):
    weights.delete_weights("anime")
    [entry] = weights.list_archived_weights()
    assert entry["id"] == "anime"
    for name in ("anime", "..", "../anime", ""):
        with pytest.raises(ValueError):
            weights.purge_weights(name)
    anime.mkdir()
    with pytest.raises(ValueError):
        weights.restore_weights(entry["archive_name"])
    anime.rmdir()
    weights.restore_weights(entry["archive_name"])
    assert (anime / "unet.pth").is_file() and not weights.list_archived_weights()
    weights.delete_weights("anime")
    weights.purge_weights(weights.list_archived_weights()[0]["archive_name"])
    assert not weights.list_archived_weights() and not anime.exists()
