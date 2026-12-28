# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for face_detector selection in GET /api/settings and POST /api/avatars/import."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer

from src.config.schema import Config
from src.server.server import create_app
from src.server.state import state


@pytest.fixture
def api_env(tmp_path, monkeypatch):
    monkeypatch.setattr("src.avatars.face_detectors.get_models_dir", lambda: tmp_path / "models")
    monkeypatch.setattr("src.avatars.catalog.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setenv("NOVA_AVATAR_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("NOVA_AVATAR_STATE_DIR", str(tmp_path / "state"))

    config_path = tmp_path / "config.yaml"
    config_path.write_text("", encoding="utf-8")
    cfg = Config()
    cfg.model.type = "musetalk"
    cfg.model.avatar_id = "avatar_a"

    monkeypatch.setattr(state, "config", cfg, raising=False)
    monkeypatch.setattr(state, "config_path", str(config_path), raising=False)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "switching", False, raising=False)
    monkeypatch.setattr(state, "settings_applying", False, raising=False)
    monkeypatch.setattr(state, "server_ready", True, raising=False)
    monkeypatch.setattr(state, "model_ready", True, raising=False)

    from src.server import deferred_settings

    deferred_settings._stores.clear()
    yield SimpleNamespace(config=cfg, tmp_path=tmp_path)
    deferred_settings._stores.clear()


def _make_import_form(*, face_detector: str | None = None, avatar_id: str = "demo_avatar") -> FormData:
    form = FormData()
    form.add_field("type", "musetalk")
    form.add_field("avatar_id", avatar_id)
    if face_detector is not None:
        form.add_field("face_detector", face_detector)
    form.add_field("video", b"\x00\x00\x00\x18ftypmp42", filename="sample.mp4", content_type="video/mp4")
    return form


def test_get_settings_exposes_face_detectors(api_env):
    async def run():
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            with patch("src.vision.proximity.proximity_service.apply_config"):
                resp = await client.get("/api/settings")
                body = await resp.json()
        assert resp.status == 200
        detectors = body["data"]["avatar"]["face_detectors"]
        assert isinstance(detectors, list)
        ids = [item["id"] for item in detectors]
        assert ids == ["s3fd", "anime"]
        assert detectors[0]["available"] is True
        assert detectors[1]["available"] is False
        assert isinstance(detectors[1]["reason"], str) and detectors[1]["reason"]

    asyncio.run(run())


def test_import_avatar_defaults_face_detector_to_s3fd(api_env):
    fake_job = SimpleNamespace(to_dict=lambda: {"id": "job1", "status": "queued", "avatar_id": "demo_avatar"})

    async def run():
        app = create_app()
        with patch("src.server.routes.settings.start_import_job", return_value=fake_job) as start_mock, patch(
            "src.vision.proximity.proximity_service.apply_config"
        ):
            async with TestClient(TestServer(app)) as client:
                resp = await client.post("/api/avatars/import", data=_make_import_form())
                body = await resp.json()
        assert resp.status == 200
        assert body["code"] == 0
        start_mock.assert_called_once()
        assert start_mock.call_args.kwargs["face_detector"] == "s3fd"

    asyncio.run(run())


def test_import_avatar_forwards_anime_face_detector_when_available(api_env):
    anime_model = (
        api_env.tmp_path / "models" / "musetalk" / "anime-face" / "face_detect_v1.4_s" / "model.onnx"
    )
    anime_model.parent.mkdir(parents=True, exist_ok=True)
    anime_model.write_bytes(b"fake-onnx")
    fake_job = SimpleNamespace(to_dict=lambda: {"id": "job2", "status": "queued", "avatar_id": "anime_avatar"})

    async def run():
        app = create_app()
        with patch("src.server.routes.settings.start_import_job", return_value=fake_job) as start_mock, patch(
            "src.vision.proximity.proximity_service.apply_config"
        ):
            async with TestClient(TestServer(app)) as client:
                r_settings = await client.get("/api/settings")
                b_settings = await r_settings.json()
                detectors = {d["id"]: d for d in b_settings["data"]["avatar"]["face_detectors"]}
                assert detectors["anime"]["available"] is True
                resp = await client.post(
                    "/api/avatars/import",
                    data=_make_import_form(face_detector="anime", avatar_id="anime_avatar"),
                )
                body = await resp.json()
        assert resp.status == 200
        assert body["code"] == 0
        assert start_mock.call_args.kwargs["face_detector"] == "anime"

    asyncio.run(run())


def test_import_avatar_rejects_unavailable_anime_detector(api_env):
    async def run():
        app = create_app()
        with patch("src.vision.proximity.proximity_service.apply_config"):
            async with TestClient(TestServer(app)) as client:
                resp = await client.post(
                    "/api/avatars/import",
                    data=_make_import_form(face_detector="anime"),
                )
                body = await resp.json()
        assert resp.status == 400
        assert body["code"] == -1
        assert "download_musetalk_weights.sh --anime-face" in body["msg"]

    asyncio.run(run())
