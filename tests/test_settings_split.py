# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for the split src.server.settings domain modules and runtime_settings facade."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch


def test_settings_package_exports_domain_apis() -> None:
    from src.server import runtime_settings
    from src.server.settings import (
        SettingsError,
        apply_avatar,
        apply_llm_behavior,
        apply_llm_model,
        apply_mouth_quality,
        apply_reply_rules,
        apply_stage_background,
        apply_stage_settings,
        apply_stt_settings,
        apply_tts_settings,
        apply_vad_settings,
        apply_video_settings,
        current_snapshot,
        fetch_llm_catalog,
        reply_rules_snapshot,
        speech_snapshot,
        stage_snapshot,
        vad_snapshot,
        video_output_snapshot,
        weather_snapshot,
        weather_summary,
    )

    assert runtime_settings.SettingsError is SettingsError
    assert runtime_settings.apply_avatar is apply_avatar
    assert runtime_settings.apply_llm_behavior is apply_llm_behavior
    assert runtime_settings.apply_llm_model is apply_llm_model
    assert runtime_settings.apply_mouth_quality is apply_mouth_quality
    assert runtime_settings.apply_reply_rules is apply_reply_rules
    assert runtime_settings.apply_stage_background is apply_stage_background
    assert runtime_settings.apply_stage_settings is apply_stage_settings
    assert runtime_settings.apply_stt_settings is apply_stt_settings
    assert runtime_settings.apply_tts_settings is apply_tts_settings
    assert runtime_settings.apply_vad_settings is apply_vad_settings
    assert runtime_settings.apply_video_settings is apply_video_settings
    assert runtime_settings.current_snapshot is current_snapshot
    assert runtime_settings.fetch_llm_catalog is fetch_llm_catalog
    assert runtime_settings.reply_rules_snapshot is reply_rules_snapshot
    assert runtime_settings.speech_snapshot is speech_snapshot
    assert runtime_settings.stage_snapshot is stage_snapshot
    assert runtime_settings.vad_snapshot is vad_snapshot
    assert runtime_settings.video_output_snapshot is video_output_snapshot
    assert callable(weather_snapshot)
    assert callable(weather_summary)


def test_weather_settings_summary_and_validation() -> None:
    from src.config.schema import WeatherConfig
    from src.server.settings.weather import validate_weather_settings, weather_summary

    cfg = SimpleNamespace(weather=WeatherConfig(enabled=True, county="台北市", town="信義區"))
    assert weather_summary(cfg) == {"enabled": True, "county": "台北市", "town": "信義區"}

    updated = validate_weather_settings(
        {"enabled": False, "county": "台中市", "town": "西屯區"},
        cfg.weather,
    )
    assert updated == WeatherConfig(enabled=False, county="臺中市", town="西屯區")


def test_facade_patch_propagates_to_stage_persist() -> None:
    from src.config.schema import StageConfig
    from src.server import runtime_settings

    cfg = SimpleNamespace(stage=StageConfig())
    with patch("src.server.runtime_settings.persist_runtime_overrides") as persist_mock:
        runtime_settings.apply_stage_settings(cfg, {"welcome_text": "歡迎使用 Nova Avatar"})
    persist_mock.assert_called_once_with(cfg)


def test_stage_settings_atomic_on_validation_and_persist_failure(monkeypatch) -> None:
    import pytest
    from src.config.schema import Config
    from src.server.runtime_settings import SettingsError
    from src.server.settings import stage as stage_settings

    cfg = Config()
    cfg.stage.caption_max_chars = 120
    cfg.stage.board_style = "glass"

    with pytest.raises(SettingsError):
        stage_settings.apply_stage_settings(
            cfg,
            {"caption_max_chars": 200, "board_style": "invalid-style"},
        )
    assert cfg.stage.caption_max_chars == 120

    monkeypatch.setattr(
        stage_settings,
        "persist_overrides",
        lambda _c: (_ for _ in ()).throw(OSError("disk full")),
    )
    with pytest.raises(OSError, match="disk full"):
        stage_settings.apply_stage_settings(cfg, {"caption_max_chars": 200})
    assert cfg.stage.caption_max_chars == 120


def test_active_session_count_and_import_avatar_cleanup(tmp_path, monkeypatch) -> None:
    import asyncio
    from io import BytesIO
    from aiohttp import FormData, web
    from aiohttp.test_utils import TestClient, TestServer
    from src.config.schema import Config
    from src.server import import_jobs
    from src.server.routes import settings as settings_routes
    from src.server.runtime_settings import SettingsError
    from src.server.state import state

    monkeypatch.setattr(state, "avatar_streams", {1: None, 2: object()}, raising=False)
    assert settings_routes._active_session_count() == 2

    assert not hasattr(import_jobs, "_LOCK")
    video = tmp_path / "source.mp4"
    video.write_bytes(b"data")
    assert import_jobs._WORKER_LOCK.acquire(blocking=False)
    try:
        try:
            import_jobs.start_import_job(
                engine="musetalk",
                video_path=video,
                original_name="source.mp4",
                avatar_id="test_avatar",
            )
            raise AssertionError("expected SettingsError")
        except SettingsError as exc:
            assert exc.status == 409
    finally:
        import_jobs._WORKER_LOCK.release()

    cfg = Config()
    monkeypatch.setattr(state, "config", cfg, raising=False)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(settings_routes, "uploads_dir", lambda: tmp_path / "uploads")
    monkeypatch.setattr(settings_routes, "MAX_IMPORT_VIDEO_BYTES", 10)

    async def run():
        app = web.Application()
        app.router.add_post("/api/avatars/import", settings_routes.import_avatar)
        async with TestClient(TestServer(app)) as client:
            form = FormData()
            form.add_field("type", "musetalk")
            form.add_field("video", BytesIO(b"x" * 20), filename="big.mp4", content_type="video/mp4")
            resp = await client.post("/api/avatars/import", data=form)
            assert resp.status == 413

        leftovers = list((tmp_path / "uploads").rglob("*")) if (tmp_path / "uploads").exists() else []
        assert leftovers == []

        monkeypatch.setattr(settings_routes, "MAX_IMPORT_VIDEO_BYTES", 1024)
        monkeypatch.setattr(
            settings_routes,
            "start_import_job",
            lambda **_k: (_ for _ in ()).throw(SettingsError("busy", status=409)),
        )
        async with TestClient(TestServer(app)) as client:
            form = FormData()
            form.add_field("type", "musetalk")
            form.add_field("video", BytesIO(b"okdata"), filename="ok.mp4", content_type="video/mp4")
            resp = await client.post("/api/avatars/import", data=form)
            assert resp.status == 409

        leftovers = list((tmp_path / "uploads").rglob("*")) if (tmp_path / "uploads").exists() else []
        assert leftovers == []

    asyncio.run(run())


def test_import_avatar_cleans_up_duplicate_video_part_and_reuses_cleanup_helper(tmp_path, monkeypatch) -> None:
    import asyncio
    from io import BytesIO
    from aiohttp import FormData, web
    from aiohttp.test_utils import TestClient, TestServer
    from src.config.schema import Config
    from src.server.routes import settings as settings_routes
    from src.server.state import state

    assert not hasattr(settings_routes, "_cleanup_upload")

    cfg = Config()
    monkeypatch.setattr(state, "config", cfg, raising=False)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    uploads = tmp_path / "uploads"
    monkeypatch.setattr(settings_routes, "uploads_dir", lambda: uploads)
    seen_video_paths = []

    def fake_start_import_job(**kwargs):
        seen_video_paths.append(kwargs["video_path"])
        return type("Job", (), {"to_dict": lambda self: {"id": "j1"}})()

    monkeypatch.setattr(settings_routes, "start_import_job", fake_start_import_job)

    async def run():
        app = web.Application()
        app.router.add_post("/api/avatars/import", settings_routes.import_avatar)
        async with TestClient(TestServer(app)) as client:
            form = FormData()
            form.add_field("type", "musetalk")
            form.add_field("video", BytesIO(b"first"), filename="first.mp4", content_type="video/mp4")
            form.add_field("video", BytesIO(b"second"), filename="second.mp4", content_type="video/mp4")
            resp = await client.post("/api/avatars/import", data=form)
            assert resp.status == 200

    asyncio.run(run())
    assert len(seen_video_paths) == 1
    remaining_files = [p for p in uploads.rglob("*") if p.is_file()]
    assert remaining_files == [seen_video_paths[0]]
    assert seen_video_paths[0].read_bytes() == b"second"

