# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from src.avatars import builder, catalog, factory, mouth_quality
from src.config.loader import dict_to_config
from src.config.schema import Config
from src.server.import_jobs import start_import_job
from src.server.runtime_settings import SettingsError

REMOVED_AVATAR_ENGINES = ("wav2lip", "ernerf", "talkinggaussian", "ultralight")


def test_config_ignores_removed_avatar_engine_sections():
    cfg = dict_to_config(
        {
            "ernerf": {"O": True, "fp16": True},
            "talkinggaussian": {"sh_degree": 2},
            "model": {
                "type": "musetalk",
                "avatar_id": "musetalk_avatar",
                "ernerf": {"pose": "old.json"},
                "talkinggaussian": {"source_path": "old"},
                "wav2lip": {"pad_bottom": 14},
            },
        }
    )

    assert cfg.model.type == "musetalk"
    assert not hasattr(cfg.model, "ernerf")
    assert not hasattr(cfg.model, "talkinggaussian")
    assert not hasattr(cfg.model, "wav2lip")
    assert not hasattr(cfg, "ernerf")
    assert not hasattr(cfg, "talkinggaussian")


def test_catalog_only_exposes_musetalk_engine():
    assert catalog.ENGINE_ORDER == ["musetalk"]
    assert catalog.IMPORTABLE_ENGINES == ("musetalk",)
    assert not hasattr(catalog, "resolve_wav2lip_weights")


@pytest.mark.parametrize("engine", REMOVED_AVATAR_ENGINES)
def test_removed_avatar_engines_are_not_bootable_or_importable(tmp_path, engine):
    ok, _reason = catalog.avatar_bootable(engine, f"{engine}_avatar")
    assert ok is False

    video = tmp_path / "sample.mp4"
    video.write_bytes(b"video")
    with pytest.raises(builder.BuildError):
        builder.build_character(engine, video, f"{engine}_imported")

    with pytest.raises(SettingsError):
        start_import_job(
            engine=engine,
            video_path=video,
            original_name="sample.mp4",
        )


def test_detect_avatar_type_ignores_removed_engine_layouts(tmp_path):
    wav2lip_dir = tmp_path / "wav2lip_demo"
    (wav2lip_dir / "face_imgs").mkdir(parents=True)
    (wav2lip_dir / "coords.json").write_text("[]", encoding="utf-8")

    ernerf_dir = tmp_path / "ernerf_obama"
    ernerf_dir.mkdir()
    (ernerf_dir / "ngp_kf.pth").write_bytes(b"x")

    ultralight_dir = tmp_path / "ultralight_demo"
    ultralight_dir.mkdir()
    (ultralight_dir / "ultralight.pth").write_bytes(b"x")

    tg_dir = tmp_path / "talkinggaussian_obama"
    (tg_dir / "point_cloud").mkdir(parents=True)

    for folder in (wav2lip_dir, ernerf_dir, ultralight_dir, tg_dir):
        assert catalog.detect_avatar_type(folder) is None


@pytest.mark.parametrize("engine", REMOVED_AVATAR_ENGINES)
def test_avatar_factory_rejects_removed_engines(engine):
    cfg = Config()
    cfg.model.type = engine

    with pytest.raises(ValueError, match="Unknown model type"):
        factory.create_avatar(cfg, None, None, sessionid=1)
    with pytest.raises(ValueError, match="Unknown model type"):
        factory.prepare_avatar_model(cfg)
    with pytest.raises(ValueError, match="Unknown model type"):
        factory.load_avatar_data(cfg)


def test_mouth_quality_omits_wav2lip_and_ignores_stale_pad_keys():
    defaults = mouth_quality.default_quality()
    assert "wav2lip" not in defaults

    normalized = mouth_quality.normalize_quality(
        {
            "mouth_sharpen": 0.7,
            "wav2lip": {"pad_bottom": 18},
            "pad_top": 999,
            "pad_bottom": 999,
        }
    )
    assert "wav2lip" not in normalized
    assert normalized["mouth_sharpen"] == 0.7


def test_config_migrates_removed_funasr_and_drops_output_script():
    cfg = dict_to_config(
        {
            "asr": {
                "type": "funasr",
                "model_size": "paraformer-zh",
                "output_script": "simplified",
                "language": "zh",
            }
        }
    )

    assert cfg.asr.type == "whisper"
    assert cfg.asr.model_size == "small"
    assert not hasattr(cfg.asr, "output_script")


def test_asr_factory_rejects_removed_funasr():
    from src.asr.factory import create_asr_engine

    with pytest.raises(ValueError, match="funasr"):
        create_asr_engine("funasr")


def test_speech_settings_only_expose_whisper_without_funasr_fields():
    from src.server.runtime_settings import apply_stt_settings, speech_snapshot

    cfg = Config()
    stt = speech_snapshot(cfg)["stt"]
    assert [item["id"] for item in stt["engines"]] == ["whisper"]
    assert list(stt["models_by_engine"].keys()) == ["whisper"]
    assert "output_script" not in stt
    assert "local_model_ready" not in stt

    with pytest.raises(SettingsError, match="funasr"):
        apply_stt_settings(cfg, {"type": "funasr"}, session_count=0)

