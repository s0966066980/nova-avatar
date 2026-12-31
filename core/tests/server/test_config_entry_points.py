# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The core's configuration reaches each processing layer through one entry point."""
from __future__ import annotations

import ast
from pathlib import Path

import yaml
import pytest

pytestmark = pytest.mark.runtime

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = PROJECT_ROOT / "core" / "nova_core" / "config"
LAYER_PACKAGES = ("nova_stt", "nova_llm", "nova_tts", "nova_render")


def _layer_imports(path: Path) -> list[str]:
    modules = []
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            # ``from nova_llm import config_section`` names the submodule.
            if node.module in LAYER_PACKAGES:
                modules.extend(f"{node.module}.{alias.name}" for alias in node.names)
            else:
                modules.append(node.module)
        elif isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
    return [name for name in modules if name.split(".")[0] in LAYER_PACKAGES]


def test_config_reaches_processing_layers_only_through_their_config_entry_points():
    files = sorted(CONFIG_DIR.glob("*.py"))
    assert files, f"no modules under {CONFIG_DIR}"
    reached = {
        f"{path.name}: {module}"
        for path in files
        for module in _layer_imports(path)
        if module.split(".")[1:] != ["config_section"]
    }
    assert reached == set()


def test_an_old_runtime_overrides_file_with_removed_engines_and_fields_still_loads(
        tmp_path, monkeypatch):
    from nova_core.config import loader, overrides

    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml.safe_dump({
        "tts": {"type": "edgetts", "ref_file": "zh-TW-HsiaoYuNeural",
                "mode": "sft", "speaker": "old", "device": "cuda"},
    }), "utf-8")
    overrides_file = tmp_path / "runtime_overrides.yaml"
    overrides_file.write_text(yaml.safe_dump({
        "asr": {"type": "funasr", "model_size": "Fun-ASR-Nano-2512",
                "output_script": "simplified"},
        "llm": {"response_router": {"enabled": True}, "system_prompt": "舊的角色設定"},
        "model": {"type": "musetalk", "avatar_id": "musetalk_avatar",
                  "ernerf": {"x": 1}, "talkinggaussian": {"x": 1},
                  "wav2lip": {"pad_bottom": 10}},
        "tts": {"type": "cosyvoice", "ref_file": "/tmp/old.wav"},
    }), "utf-8")
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", overrides_file)

    config = loader.load_config(str(config_file))

    assert (config.asr.type, config.asr.model_size) == ("whisper", "small")
    assert not hasattr(config.asr, "output_script")
    assert not hasattr(config.llm, "response_router")
    assert config.llm.assistant_profile.system_prompt == "舊的角色設定"
    assert (config.model.type, config.model.avatar_id) == ("musetalk", "musetalk_avatar")
    assert not hasattr(config.model, "wav2lip")
    assert (config.tts.type, config.tts.ref_file) == ("edgetts", "zh-TW-HsiaoYuNeural")
    assert not hasattr(config.tts, "speaker")


# Settings removed because nothing read them. Older files still carry them.
UNUSED_SETTINGS = {
    "model": {"model_path": "./models"},
    "asr": {"mode": "browser", "language": "zh"},
    "vad": {"aggressiveness": 3},
    "audio": {"m": 8, "sample_rate": 16000},
    "video": {"width": 450, "height": 450},
    "reply_streaming": {"soft_limit_chars": 72, "hard_limit_chars": 120},
    "custom_video": {"config_path": "clips.json"},
}


def test_old_files_with_settings_nothing_reads_change_neither_config_nor_role_library(
        tmp_path, monkeypatch):
    from nova_core.config import loader, overrides
    from nova_core.profiles.store import ProfileStore

    shipped = yaml.safe_load((PROJECT_ROOT / "config" / "config.yaml").read_text("utf-8"))
    for section, values in UNUSED_SETTINGS.items():
        assert not set(values) & set(shipped.get(section) or {}), f"config.yaml still sets {section}"
    saved = {"model": {"avatar_id": "musetalk_2"}, "asr": {"model_size": "base"},
             "vad": {"threshold": 0.7}, "video": {"max_height": 720}}
    overrides_file = tmp_path / "runtime_overrides.yaml"
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", overrides_file)
    config_file = tmp_path / "config.yaml"
    library_file = tmp_path / "avatar_profiles.yaml"

    def start(config_values, override_values):
        config_file.write_text(yaml.safe_dump(config_values), "utf-8")
        overrides_file.write_text(yaml.safe_dump(override_values), "utf-8")
        config = loader.load_config(str(config_file))
        return config, ProfileStore(library_file).initialize(config)

    current = start(shipped, saved)
    library_bytes = library_file.read_bytes()
    messages = []
    monkeypatch.setattr(loader.logger, "info", messages.append)

    old = start(loader._merge_dicts(shipped, UNUSED_SETTINGS), loader._merge_dicts(saved, UNUSED_SETTINGS))

    assert old == current
    assert library_file.read_bytes() == library_bytes
    names = {f"{section}.{key}" for section, values in UNUSED_SETTINGS.items()
             for key in values if section not in {"custom_video", "model", "asr"}}
    assert len([text for text in messages if any(name in text for name in names)]) == 1
    assert all(any(name in text for text in messages) for name in names)

    overrides.persist_runtime_overrides(old[0])
    rewritten = yaml.safe_load(overrides_file.read_text("utf-8"))
    for section, values in UNUSED_SETTINGS.items():
        assert not set(values) & set(rewritten.get(section) or {})


@pytest.mark.parametrize("section", [{"config_path": "clips.json"}, {"config_path": ""}, None])
def test_an_old_config_file_with_a_custom_video_section_still_loads(tmp_path, monkeypatch, section):
    from nova_core.config import loader

    monkeypatch.setenv("NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED", "0")
    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml.safe_dump({
        "video": {"fps": 30}, "custom_video": section,
    }), "utf-8")

    config = loader.load_config(str(config_file))

    assert config.video.fps == 30
    assert not hasattr(config, "custom_video")


@pytest.mark.parametrize("section, name", [
    ("model", "musetalk"), ("llm", "board"), ("llm", "reply_rules"), ("llm", "assistant_profile"),
])
def test_a_nested_section_left_empty_uses_the_defaults(section, name):
    from nova_core.config import loader

    empty = loader.dict_to_config({section: {name: None}})

    assert getattr(empty, section) == getattr(loader.dict_to_config({}), section)
