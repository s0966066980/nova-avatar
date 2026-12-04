# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Only Matcha and Edge TTS remain; saved removed engines fall back to Edge TTS."""

from __future__ import annotations

import logging
from dataclasses import fields
from types import SimpleNamespace

import pytest
import yaml

from nova_core.config.schema import Config
from nova_tts.config_section import TTSConfig
from nova_core.server.runtime_settings import (
    SettingsError,
    TTS_ENGINE_META,
    apply_tts_settings,
    speech_snapshot,
)
from nova_tts import voice_catalog
from nova_tts.factory import create_tts_engine
from tts_fakes import in_process_tts

pytestmark = pytest.mark.speech

# Every retired name takes the same "not a current engine" branch; three stand in for all of them.
REMOVED = ("breezyvoice", "cosyvoice", "gpt-sovits")
LEGACY_FIELDS = {"mode": "zero_shot", "language": "zh", "speaker": "Vivian", "instruct": "", "device": "auto"}
# What BreezyVoice settings carried besides the engine name; dropped on load.
BREEZYVOICE_FIELDS = {"ref_text": "逐字稿", "tts_server": "http://127.0.0.1:50000", "model": "BreezyVoice"}


@pytest.fixture(autouse=True)
def clean_notice():
    voice_catalog.clear_removed_engine_notice()
    yield
    voice_catalog.clear_removed_engine_notice()


def test_only_edge_tts_and_matcha_are_offered():
    assert set(TTS_ENGINE_META) == {"edgetts", "matcha", "googletts"}
    engines = {item["id"] for item in speech_snapshot(Config(), tts=in_process_tts())["tts"]["engines"]}
    assert engines == {"edgetts", "matcha", "googletts"}
    assert voice_catalog.TTS_ENGINES == frozenset(TTS_ENGINE_META)


def test_every_engine_tells_the_console_what_its_voice_is_chosen_from():
    from nova_tts.config_section import VOICE_SOURCE_EDGE, VOICE_SOURCE_GOOGLE, VOICE_SOURCE_MODEL

    catalog = {item["id"]: item for item in speech_snapshot(Config(), tts=in_process_tts())["tts"]["engines"]}
    assert {key: item["voice_source"] for key, item in catalog.items()} == {
        "edgetts": VOICE_SOURCE_EDGE,
        "matcha": VOICE_SOURCE_MODEL,
        "googletts": VOICE_SOURCE_GOOGLE,
    }


def test_removed_engine_settings_fields_are_gone():
    names = {item.name for item in fields(TTSConfig)}
    assert not names & set(LEGACY_FIELDS) and not names & set(BREEZYVOICE_FIELDS)
    snapshot = speech_snapshot(Config(), tts=in_process_tts())["tts"]
    assert not {"mode", "language", "speaker", "instruct", "device", "languages", "speakers"} & set(snapshot)


@pytest.mark.parametrize("engine", REMOVED)
def test_removed_engines_are_rejected_when_applied_or_built(engine):
    with pytest.raises(SettingsError, match="不支援"):
        apply_tts_settings(Config(), {"type": engine}, session_count=0, tts=in_process_tts())
    config = SimpleNamespace(audio=SimpleNamespace(fps=50), tts=SimpleNamespace(type=engine))
    with pytest.raises(ValueError):
        create_tts_engine(engine, config, None)


@pytest.mark.parametrize("engine", REMOVED)
def test_saved_removed_engine_falls_back_to_edge_tts_with_a_log_and_console_notice(engine, caplog):
    values = {"type": engine, "ref_file": "0123456789abcdef", **BREEZYVOICE_FIELDS, **LEGACY_FIELDS}
    with caplog.at_level(logging.WARNING):
        assert voice_catalog.migrate_tts_values(values, where="設定檔") is True
    assert values["type"] == "edgetts"
    assert values["ref_file"] == voice_catalog.DEFAULT_EDGE_VOICE
    assert not (set(LEGACY_FIELDS) | set(BREEZYVOICE_FIELDS)) & set(values)
    assert engine in caplog.text and "Edge TTS" in caplog.text
    notice = speech_snapshot(Config(), tts=in_process_tts())["tts"]["notice"]
    assert engine in notice and "Edge TTS" in notice


def test_supported_engines_keep_their_settings_and_leave_no_notice():
    values = {"type": "matcha", "ref_file": "my-voice"}
    assert voice_catalog.migrate_tts_values(values, where="設定檔") is False
    assert values["type"] == "matcha" and values["ref_file"] == "my-voice"
    assert speech_snapshot(Config(), tts=in_process_tts())["tts"]["notice"] == ""


def test_startup_config_with_a_removed_engine_and_legacy_fields_loads_on_edge_tts(
        tmp_path, monkeypatch, caplog):
    from nova_core.config import loader, overrides

    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml.safe_dump({"tts": {
        "type": "breezyvoice", "ref_file": "0123456789abcdef",
        **BREEZYVOICE_FIELDS, **LEGACY_FIELDS}}), "utf-8")
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "missing.yaml")
    with caplog.at_level(logging.WARNING):
        config = loader.load_config(str(config_file))
    assert config.tts.type == "edgetts"
    assert config.tts.ref_file == voice_catalog.DEFAULT_EDGE_VOICE
    assert "breezyvoice" in caplog.text
    assert "breezyvoice" in speech_snapshot(config, tts=in_process_tts())["tts"]["notice"]


def test_applying_a_tts_engine_clears_the_fallback_notice(monkeypatch):
    voice_catalog.migrate_tts_values({"type": "xtts", "ref_file": ""}, where="設定檔")
    monkeypatch.setattr("nova_core.server.runtime_settings.speech._preview_tts", lambda *a, **k: "data:audio/wav;base64,dA==")
    monkeypatch.setattr("nova_core.server.runtime_settings.shared.persist_runtime_overrides", lambda config: None)
    result = apply_tts_settings(Config(), {"type": "edgetts", "ref_file": "zh-TW-HsiaoYuNeural"},
                                session_count=0, tts=in_process_tts())
    assert result["notice"] == ""


def test_saved_role_with_a_removed_engine_starts_on_edge_tts(tmp_path, monkeypatch):
    from nova_core.profiles.store import ProfileError, ProfileStore

    monkeypatch.setattr("nova_core.profiles.store.avatar_settings", lambda _: {"enabled": False, "dataset_ids": []})
    config = Config()
    config.model.avatar_id = "musetalk_angela"
    store = ProfileStore(tmp_path / "profiles.yaml")
    store.initialize(config)

    raw = yaml.safe_load(store.path.read_text("utf-8"))
    raw["profiles"][0]["tts"].update(type="breezyvoice", ref_file="0123456789abcdef",
                                     **BREEZYVOICE_FIELDS, **LEGACY_FIELDS)
    store.path.write_text(yaml.safe_dump(raw, allow_unicode=True), "utf-8")
    loaded = store.initialize(config)
    tts = loaded["profiles"][0]["tts"]
    assert tts["type"] == "edgetts" and tts["ref_file"] == voice_catalog.DEFAULT_EDGE_VOICE
    assert not (set(LEGACY_FIELDS) | set(BREEZYVOICE_FIELDS)) & set(tts)
    saved = yaml.safe_load(store.path.read_text("utf-8"))["profiles"][0]["tts"]
    assert saved["type"] == "edgetts" and not (set(LEGACY_FIELDS) | set(BREEZYVOICE_FIELDS)) & set(saved)
    assert "breezyvoice" in speech_snapshot(config, tts=in_process_tts())["tts"]["notice"]

    attempt = store.load()
    attempt["profiles"][0]["tts"]["type"] = "xtts"
    with pytest.raises(ProfileError, match="xtts"):
        store.save_profiles(attempt["profiles"], expected_revision=attempt["profiles_revision"])
