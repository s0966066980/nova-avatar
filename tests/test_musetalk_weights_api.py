# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for MuseTalk weights management API routes and runtime settings."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer

from src.avatars import weights as weights_mod
from src.config.schema import Config
from src.server import deferred_settings
from src.server.server import create_app
from src.server.state import state

VALID_CONFIG = json.dumps(
    {"in_channels": 8, "out_channels": 4, "cross_attention_dim": 384}
).encode("utf-8")


def _seed_weight(models_dir: Path, weights_id: str, *, description: str = "", config_bytes: bytes = VALID_CONFIG) -> Path:
    folder = models_dir / "musetalk" / "weights" / weights_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "unet.pth").write_bytes(b"fake-unet-data")
    (folder / "musetalk.json").write_bytes(config_bytes)
    if description:
        (folder / "info.json").write_text(json.dumps({"description": description}), encoding="utf-8")
    return folder


def _upload_form(
    *,
    name: str = "anime_v1",
    description: str = "Custom anime weights",
    config_bytes: bytes = VALID_CONFIG,
    unet_bytes: bytes = b"weights-payload",
    include_config: bool = True,
    include_unet: bool = True,
) -> FormData:
    form = FormData()
    form.add_field("name", name)
    form.add_field("description", description)
    if include_config:
        form.add_field("config", config_bytes, filename="musetalk.json", content_type="application/json")
    if include_unet:
        form.add_field("unet", unet_bytes, filename="unet.pth", content_type="application/octet-stream")
    return form


@pytest.fixture
def weights_env(tmp_path, monkeypatch):
    models_dir = tmp_path / "models"
    cache_dir = tmp_path / "cache"
    data_dir = tmp_path / "data"
    state_dir = tmp_path / "state"
    monkeypatch.setattr("src.avatars.weights.get_models_dir", lambda: models_dir)
    monkeypatch.setattr("src.avatars.face_detectors.get_models_dir", lambda: models_dir)
    monkeypatch.setattr("src.avatars.catalog.get_data_dir", lambda: data_dir)
    monkeypatch.setenv("NOVA_AVATAR_CACHE_DIR", str(cache_dir))
    monkeypatch.setenv("NOVA_AVATAR_STATE_DIR", str(state_dir))

    config_path = tmp_path / "config.yaml"
    config_path.write_text("", encoding="utf-8")
    cfg = Config()
    cfg.model.type = "musetalk"
    cfg.model.avatar_id = "avatar_a"
    cfg.model.musetalk.weights = ""

    monkeypatch.setattr(state, "config", cfg, raising=False)
    monkeypatch.setattr(state, "config_path", str(config_path), raising=False)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "switching", False, raising=False)
    monkeypatch.setattr(state, "settings_applying", False, raising=False)
    monkeypatch.setattr(state, "server_ready", True, raising=False)
    monkeypatch.setattr(state, "model_ready", True, raising=False)
    monkeypatch.setattr(state, "model", object(), raising=False)
    monkeypatch.setattr(state, "avatar", object(), raising=False)

    deferred_settings._stores.clear()
    with patch("src.vision.proximity.proximity_service.apply_config"):
        yield SimpleNamespace(
            config=cfg,
            models_dir=models_dir,
            cache_dir=cache_dir,
            weights_root=models_dir / "musetalk" / "weights",
            tmp_path=tmp_path,
        )
    deferred_settings._stores.clear()


def test_settings_exports_musetalk_weights_helpers():
    from src.server import runtime_settings
    from src.server.settings import (
        apply_musetalk_weights,
        delete_musetalk_weights,
        musetalk_weights_snapshot,
    )

    assert runtime_settings.apply_musetalk_weights is apply_musetalk_weights
    assert runtime_settings.delete_musetalk_weights is delete_musetalk_weights
    assert runtime_settings.musetalk_weights_snapshot is musetalk_weights_snapshot


def test_get_settings_and_get_weights_return_contract_shape(weights_env):
    _seed_weight(weights_env.models_dir, "anime_v1", description="Anime UNet")
    trt_engine = weights_env.cache_dir / "weights" / "anime_v1" / "musetalk-unet-fp16.engine"
    trt_engine.parent.mkdir(parents=True, exist_ok=True)
    trt_engine.write_bytes(b"engine")

    async def run():
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            r_settings = await client.get("/api/settings")
            r_weights = await client.get("/api/avatar/musetalk/weights")
            b_settings = await r_settings.json()
            b_weights = await r_weights.json()

        assert r_settings.status == 200
        assert r_weights.status == 200
        snap = b_weights["data"]
        assert b_settings["data"]["avatar"]["musetalk_weights"] == snap
        assert snap["active"] == ""
        assert snap["archived"] == []
        by_id = {item["id"]: item for item in snap["items"]}
        assert set(by_id.keys()) == {"", "anime_v1"}
        assert by_id[""]["trt_engine_ready"] is False
        assert by_id["anime_v1"]["trt_engine_ready"] is True
        assert by_id["anime_v1"]["description"] == "Anime UNet"

    asyncio.run(run())


def test_switch_weights_reloads_model_and_persists(weights_env):
    _seed_weight(weights_env.models_dir, "anime_v1")
    new_model, new_avatar = object(), object()
    old_model = state.model

    def fake_prepare(pending_cfg):
        assert pending_cfg.model.musetalk.weights == "anime_v1"
        return new_model, new_avatar

    async def run():
        app = create_app()
        with patch("src.avatars.factory.prepare_avatar_model", side_effect=fake_prepare) as prep, patch(
            "src.server.runtime_settings.persist_runtime_overrides"
        ) as persist, patch("src.scene.service.scene_service.select"):
            async with TestClient(TestServer(app)) as client:
                resp = await client.post("/api/avatar/musetalk/weights", json={"weights": "anime_v1"})
                body = await resp.json()
        assert resp.status == 200
        assert body["code"] == 0
        assert body["msg"] == "ok"
        assert body["data"]["active"] == "anime_v1"
        assert weights_env.config.model.musetalk.weights == "anime_v1"
        assert state.model is new_model
        assert state.model is not old_model
        prep.assert_called_once()
        persist.assert_called_once_with(weights_env.config)

    asyncio.run(run())


def test_switch_weights_rolls_back_on_reload_failure(weights_env):
    _seed_weight(weights_env.models_dir, "anime_v1")
    old_model = state.model

    async def run():
        app = create_app()
        with patch(
            "src.avatars.factory.prepare_avatar_model", side_effect=RuntimeError("OOM")
        ), patch("src.server.runtime_settings.persist_runtime_overrides") as persist:
            async with TestClient(TestServer(app)) as client:
                resp = await client.post("/api/avatar/musetalk/weights", json={"weights": "anime_v1"})
                body = await resp.json()
        assert resp.status == 500
        assert body["code"] == -1
        assert weights_env.config.model.musetalk.weights == ""
        assert state.model is old_model
        persist.assert_not_called()

    asyncio.run(run())


def test_switch_weights_rejects_missing_or_invalid_id(weights_env):
    async def run():
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            r1 = await client.post("/api/avatar/musetalk/weights", json={"weights": "missing_set"})
            r2 = await client.post("/api/avatar/musetalk/weights", json={"weights": 123})
        assert r1.status == 400
        assert r2.status == 400

    asyncio.run(run())


def test_switch_weights_deferred_when_connected_and_applies_on_apply_pending(weights_env):
    _seed_weight(weights_env.models_dir, "anime_v1")
    state.avatar_streams[1] = object()

    async def run():
        app = create_app()
        with patch("src.avatars.factory.prepare_avatar_model", return_value=(object(), object())) as prep, patch(
            "src.server.runtime_settings.persist_runtime_overrides"
        ), patch("src.scene.service.scene_service.select"):
            async with TestClient(TestServer(app)) as client:
                r_pending = await client.post("/api/avatar/musetalk/weights", json={"weights": "anime_v1"})
                b_pending = await r_pending.json()

                assert r_pending.status == 202
                assert b_pending["code"] == 0
                assert b_pending["pending"] is True
                assert b_pending["pending_settings"]["items"] == ["MuseTalk 權重"]
                assert b_pending["data"]["active"] == ""
                assert b_pending["data"]["pending"] == "anime_v1"
                assert weights_env.config.model.musetalk.weights == ""
                prep.assert_not_called()

                # Reloading settings and weights endpoints exposes the queued weight id.
                b_settings_reloaded = await (await client.get("/api/settings")).json()
                b_weights_reloaded = await (await client.get("/api/avatar/musetalk/weights")).json()
                assert b_settings_reloaded["data"]["avatar"]["musetalk_weights"]["pending"] == "anime_v1"
                assert b_weights_reloaded["data"]["pending"] == "anime_v1"

                # Deleting the pending weight must be blocked with 409.
                r_del = await client.delete("/api/avatar/musetalk/weights/anime_v1")
                assert r_del.status == 409

                # Once disconnected, apply_pending switches to the queued weights.
                state.avatar_streams.clear()
                await deferred_settings.apply_pending()

        assert weights_env.config.model.musetalk.weights == "anime_v1"
        assert deferred_settings.snapshot() == {"items": [], "error": ""}
        prep.assert_called_once()

    asyncio.run(run())


def test_upload_weights_streams_installs_and_returns_snapshot(weights_env):
    async def run():
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            resp = await client.post(
                "/api/avatar/musetalk/weights/upload",
                data=_upload_form(name="anime_v2", description="Fine-tuned"),
            )
            body = await resp.json()

        assert resp.status == 200
        assert body["code"] == 0
        assert body["msg"] == "ok"
        ids = {item["id"] for item in body["data"]["items"]}
        assert "anime_v2" in ids
        assert (weights_env.weights_root / "anime_v2" / "unet.pth").read_bytes() == b"weights-payload"
        # No leftover .upload-* staging folders.
        leftovers = [p for p in weights_env.weights_root.iterdir() if p.name.startswith(".upload-")]
        assert leftovers == []

    asyncio.run(run())


def test_upload_weights_cleans_staging_on_validation_and_size_errors(weights_env, monkeypatch):
    from src.server.routes import settings as settings_routes

    async def run():
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            # Invalid config JSON schema
            r_bad_cfg = await client.post(
                "/api/avatar/musetalk/weights/upload",
                data=_upload_form(name="bad_cfg", config_bytes=b'{"in_channels": 1}'),
            )
            assert r_bad_cfg.status == 400

            # Oversized config (> 1 MiB)
            r_big_cfg = await client.post(
                "/api/avatar/musetalk/weights/upload",
                data=_upload_form(name="big_cfg", config_bytes=b"x" * (1024**2 + 1)),
            )
            assert r_big_cfg.status == 413

            # Oversized name (> 4096 bytes)
            r_big_name = await client.post(
                "/api/avatar/musetalk/weights/upload",
                data=_upload_form(name="a" * 5000),
            )
            assert r_big_name.status == 413

            # Oversized unet (simulate via small MAX_UNET_BYTES)
            monkeypatch.setattr(settings_routes, "MAX_UNET_BYTES", 10)
            r_big_unet = await client.post(
                "/api/avatar/musetalk/weights/upload",
                data=_upload_form(name="big_unet", unet_bytes=b"x" * 20),
            )
            assert r_big_unet.status == 413

        leftovers = (
            [p for p in weights_env.weights_root.iterdir() if p.name.startswith(".upload-")]
            if weights_env.weights_root.is_dir()
            else []
        )
        assert leftovers == []

    asyncio.run(run())


def test_upload_weights_cleans_staging_on_unexpected_exception(weights_env):
    async def run():
        app = create_app()
        with patch("src.server.routes.settings.install_weights", side_effect=RuntimeError("boom")):
            async with TestClient(TestServer(app)) as client:
                resp = await client.post(
                    "/api/avatar/musetalk/weights/upload",
                    data=_upload_form(name="boom_w"),
                )
                assert resp.status == 500

        leftovers = (
            [p for p in weights_env.weights_root.iterdir() if p.name.startswith(".upload-")]
            if weights_env.weights_root.is_dir()
            else []
        )
        assert leftovers == []

    asyncio.run(run())


def test_switch_weights_non_musetalk_engine_persists_without_reload(weights_env):
    _seed_weight(weights_env.models_dir, "anime_v1")
    weights_env.config.model.type = "other_engine"

    async def run():
        app = create_app()
        with patch("src.avatars.factory.prepare_avatar_model") as prep, patch(
            "src.server.runtime_settings.persist_runtime_overrides"
        ) as persist:
            async with TestClient(TestServer(app)) as client:
                resp = await client.post("/api/avatar/musetalk/weights", json={"weights": "anime_v1"})
                body = await resp.json()
        assert resp.status == 200
        assert body["data"]["active"] == "anime_v1"
        assert weights_env.config.model.musetalk.weights == "anime_v1"
        prep.assert_not_called()
        persist.assert_called_once_with(weights_env.config)

    asyncio.run(run())


def test_switch_weights_same_active_and_ready_is_noop(weights_env):
    _seed_weight(weights_env.models_dir, "anime_v1")
    weights_env.config.model.musetalk.weights = "anime_v1"

    async def run():
        app = create_app()
        with patch("src.avatars.factory.prepare_avatar_model") as prep, patch(
            "src.server.runtime_settings.persist_runtime_overrides"
        ) as persist:
            async with TestClient(TestServer(app)) as client:
                resp = await client.post("/api/avatar/musetalk/weights", json={"weights": "anime_v1"})
                body = await resp.json()
        assert resp.status == 200
        assert body["data"]["active"] == "anime_v1"
        prep.assert_not_called()
        persist.assert_not_called()

    asyncio.run(run())


def test_delete_blocks_original_active_and_pending_weights(weights_env):
    from src.server.settings.avatar import delete_musetalk_weights
    from src.server.settings.common import SettingsError

    _seed_weight(weights_env.models_dir, "active_w")
    _seed_weight(weights_env.models_dir, "pending_w")
    weights_env.config.model.musetalk.weights = "active_w"

    with pytest.raises(SettingsError) as exc_orig:
        delete_musetalk_weights(weights_env.config, "", pending_id="")
    assert exc_orig.value.status == 409

    with pytest.raises(SettingsError) as exc_active:
        delete_musetalk_weights(weights_env.config, "active_w", pending_id="")
    assert exc_active.value.status == 409

    with pytest.raises(SettingsError) as exc_pending:
        delete_musetalk_weights(weights_env.config, "pending_w", pending_id="pending_w")
    assert exc_pending.value.status == 409


def test_delete_list_restore_and_purge_archived_weights(weights_env):
    _seed_weight(weights_env.models_dir, "removable")
    trt_dir = weights_env.cache_dir / "weights" / "removable"
    trt_dir.mkdir(parents=True, exist_ok=True)
    (trt_dir / "musetalk-unet-fp16.engine").write_bytes(b"trt-cache")

    async def run():
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            # GET /deleted before deleting returns empty items (not matched by /{weights_id}).
            r_empty = await client.get("/api/avatar/musetalk/weights/deleted")
            assert r_empty.status == 200
            assert await r_empty.json() == {"code": 0, "data": {"items": []}}

            # Delete moves to recycle bin.
            r_del = await client.delete("/api/avatar/musetalk/weights/removable")
            b_del = await r_del.json()
            assert r_del.status == 200
            assert b_del["code"] == 0
            assert len(b_del["data"]["archived"]) == 1
            archive_name = b_del["data"]["archived"][0]["archive_name"]
            assert not (weights_env.weights_root / "removable").exists()

            # GET /deleted lists archived entry.
            r_deleted = await client.get("/api/avatar/musetalk/weights/deleted")
            assert r_deleted.status == 200
            assert await r_deleted.json() == {
                "code": 0,
                "data": {"items": [{"archive_name": archive_name, "id": "removable"}]},
            }

            # Restore puts it back.
            r_restore = await client.post(
                f"/api/avatar/musetalk/weights/deleted/{archive_name}/restore"
            )
            b_restore = await r_restore.json()
            assert r_restore.status == 200
            assert b_restore["data"]["archived"] == []
            assert (weights_env.weights_root / "removable").is_dir()

            # Delete again, then purge permanently removes archive AND TRT cache dir.
            r_del2 = await client.delete("/api/avatar/musetalk/weights/removable")
            archive_name2 = (await r_del2.json())["data"]["archived"][0]["archive_name"]
            r_purge = await client.delete(
                f"/api/avatar/musetalk/weights/deleted/{archive_name2}"
            )
            b_purge = await r_purge.json()
            assert r_purge.status == 200
            assert b_purge["data"]["archived"] == []
            assert not trt_dir.exists()

            # Unknown delete returns 404; unknown purge returns 409.
            assert (await client.delete("/api/avatar/musetalk/weights/nope")).status == 404
            assert (await client.delete("/api/avatar/musetalk/weights/deleted/nope-000000000000")).status == 409

    asyncio.run(run())
