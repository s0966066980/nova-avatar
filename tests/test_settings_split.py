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
