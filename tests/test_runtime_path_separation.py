# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for separating runtime state, secrets, and hardware cache paths."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.utils import paths


def test_path_helpers_default_to_bare_metal_locations(monkeypatch):
    monkeypatch.delenv("NOVA_AVATAR_STATE_DIR", raising=False)
    monkeypatch.delenv("NOVA_AVATAR_SECRETS_DIR", raising=False)
    monkeypatch.delenv("NOVA_AVATAR_CACHE_DIR", raising=False)

    assert paths.get_state_dir() == paths.get_config_dir()
    assert paths.get_secrets_dir() == paths.get_config_dir()
    assert paths.get_cache_dir() == paths.get_project_root() / ".local" / "jetson"
    assert (
        paths.resolve_cache_path(".local/jetson/musetalk-unet-fp16.engine")
        == ".local/jetson/musetalk-unet-fp16.engine"
    )


def test_path_helpers_honor_env_overrides(tmp_path: Path, monkeypatch):
    state_dir = tmp_path / "state"
    secrets_dir = tmp_path / "secrets"
    cache_dir = tmp_path / "cache"

    monkeypatch.setenv("NOVA_AVATAR_STATE_DIR", str(state_dir))
    monkeypatch.setenv("NOVA_AVATAR_SECRETS_DIR", str(secrets_dir))
    monkeypatch.setenv("NOVA_AVATAR_CACHE_DIR", str(cache_dir))

    assert paths.get_state_dir() == state_dir
    assert paths.get_secrets_dir() == secrets_dir
    assert paths.get_cache_dir() == cache_dir
    assert paths.resolve_cache_path(".local/jetson/musetalk-unet-fp16.engine") == str(
        cache_dir / "musetalk-unet-fp16.engine"
    )
    assert paths.resolve_cache_path("./.local/jetson/taesd") == str(cache_dir / "taesd")
    assert paths.resolve_cache_path("/custom/path/unet.engine") == "/custom/path/unet.engine"


def test_runtime_overrides_use_state_dir_and_preserve_monkeypatch(tmp_path: Path, monkeypatch):
    from src.config import overrides
    from src.config.schema import Config

    state_dir = tmp_path / "state"
    monkeypatch.setenv("NOVA_AVATAR_STATE_DIR", str(state_dir))

    config_override = paths.get_config_dir() / "runtime_overrides.yaml"
    existed_before = config_override.exists()
    mtime_before = config_override.stat().st_mtime_ns if existed_before else None

    cfg = Config()
    cfg.llm.model = "state-dir-model"
    overrides.persist_runtime_overrides(cfg)

    state_override = state_dir / "runtime_overrides.yaml"
    assert state_override.is_file()
    loaded = overrides.load_runtime_overrides()
    assert loaded["llm"]["model"] == "state-dir-model"

    if existed_before:
        assert config_override.stat().st_mtime_ns == mtime_before
    else:
        assert not config_override.exists()

    # Explicit monkeypatch on RUNTIME_OVERRIDES_FILE continues to work for legacy tests
    patched_path = tmp_path / "patched" / "runtime_overrides.yaml"
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", patched_path)
    cfg.llm.model = "monkeypatched-model"
    overrides.persist_runtime_overrides(cfg)
    assert patched_path.is_file()
    assert overrides.load_runtime_overrides()["llm"]["model"] == "monkeypatched-model"


def test_knowledge_settings_and_embedding_supervisor_use_state_dir(tmp_path: Path, monkeypatch):
    from src.knowledge import settings as knowledge_settings
    from src.knowledge.embedding_supervisor import EmbeddingSupervisor

    state_dir = tmp_path / "state"
    monkeypatch.setenv("NOVA_AVATAR_STATE_DIR", str(state_dir))

    config_settings = paths.get_config_dir() / "knowledge_settings.yaml"
    existed_before = config_settings.exists()

    knowledge_settings.save_avatar_settings(
        "avatar_a",
        enabled=True,
        dataset_ids=["ds_1"],
    )
    knowledge_settings.save_embedding_section(
        model_id="bge-small-zh-v1.5",
        dim=512,
        pooling="cls",
        context_size=512,
    )

    state_settings = state_dir / "knowledge_settings.yaml"
    state_lock = state_dir / ".knowledge_settings.yaml.lock"
    assert state_settings.is_file()
    assert state_lock.is_file()
    assert knowledge_settings.avatar_settings("avatar_a")["dataset_ids"] == ["ds_1"]
    assert knowledge_settings.load_embedding_section()["model_id"] == "bge-small-zh-v1.5"
    if not existed_before:
        assert not config_settings.exists()

    sup = EmbeddingSupervisor(models_dir=tmp_path / "models", log_path=tmp_path / "embed.log")
    assert sup.active_config().model_id == "bge-small-zh-v1.5"

    # Explicit env override passed to EmbeddingSupervisor
    other_state = tmp_path / "other_state"
    knowledge_settings.save_embedding_section(
        model_id="nomic-embed-text-v1.5",
        dim=768,
        pooling="mean",
        context_size=2048,
        settings_path=other_state / "knowledge_settings.yaml",
    )
    sup_env = EmbeddingSupervisor(
        models_dir=tmp_path / "models",
        log_path=tmp_path / "embed2.log",
        env={"NOVA_AVATAR_STATE_DIR": str(other_state)},
    )
    assert sup_env.active_config().model_id == "nomic-embed-text-v1.5"

    # Monkeypatching SETTINGS_FILE still takes precedence
    patched = tmp_path / "patched_knowledge.yaml"
    monkeypatch.setattr(knowledge_settings, "SETTINGS_FILE", patched)
    knowledge_settings.save_avatar_settings("avatar_b", enabled=True, dataset_ids=["ds_2"])
    assert patched.is_file()
    assert knowledge_settings.avatar_settings("avatar_b")["dataset_ids"] == ["ds_2"]


def test_cloud_llm_secrets_dir_precedence_and_symlink_rejection(tmp_path: Path, monkeypatch):
    from src.llm.cloud_presets import LLMAuthError, read_llm_env_values, resolve_cloud_key_status

    monkeypatch.delenv("NOVA_GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("NOVA_LLM_API_KEY", raising=False)

    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    env_file = secrets_dir / "llm.env"
    env_file.write_text('NOVA_GEMINI_API_KEY="secrets-dir-gemini-key"\n', encoding="utf-8")
    monkeypatch.setenv("NOVA_AVATAR_SECRETS_DIR", str(secrets_dir))

    values = read_llm_env_values()
    assert values["NOVA_GEMINI_API_KEY"] == "secrets-dir-gemini-key"

    status = resolve_cloud_key_status(preset_id="gemini")
    assert status["configured"] is True
    assert status["api_key"] == "secrets-dir-gemini-key"
    assert "llm.env" in status["source"]
    assert str(secrets_dir) not in status["source"]

    # OS environment variable takes precedence over secrets/llm.env
    monkeypatch.setenv("NOVA_GEMINI_API_KEY", "os-override-gemini-key")
    status_os = resolve_cloud_key_status(preset_id="gemini")
    assert status_os["api_key"] == "os-override-gemini-key"
    assert status_os["source"] == "環境變數 NOVA_GEMINI_API_KEY"

    # Symlink rejection still enforced in secrets dir
    monkeypatch.delenv("NOVA_GEMINI_API_KEY", raising=False)
    target = tmp_path / "real.env"
    target.write_text("NOVA_GEMINI_API_KEY=bad-link\n", encoding="utf-8")
    env_file.unlink()
    env_file.symlink_to(target)

    with pytest.raises(LLMAuthError):
        read_llm_env_values()
    status_sym = resolve_cloud_key_status(preset_id="gemini")
    assert status_sym["configured"] is False
    assert "符號連結" in status_sym["error"]


def test_google_tts_auth_uses_secrets_dir_and_rejects_symlinks(tmp_path: Path, monkeypatch):
    from src.tts import google_auth

    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_QUOTA_PROJECT", raising=False)

    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    sa_file = secrets_dir / "google-tts-sa.json"
    sa_file.write_text("{}", encoding="utf-8")
    env_file = secrets_dir / "google_tts.env"
    env_file.write_text(
        "NOVA_GOOGLE_TTS_CREDENTIALS=google-tts-sa.json\n"
        "NOVA_GOOGLE_TTS_QUOTA_PROJECT=my-proj\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("NOVA_AVATAR_SECRETS_DIR", str(secrets_dir))

    resolved, source = google_auth.resolve_credentials_path()
    assert resolved == sa_file.resolve()
    assert source == "secrets/google_tts.env"
    assert google_auth.read_env_setting("NOVA_GOOGLE_TTS_QUOTA_PROJECT") == "my-proj"

    # Default google-tts-sa.json inside secrets dir when google_tts.env is absent
    env_file.unlink()
    resolved_default, source_default = google_auth.resolve_credentials_path()
    assert resolved_default == sa_file.resolve()
    assert source_default == "secrets/google-tts-sa.json"

    # Symlinked google_tts.env in secrets dir must be rejected
    real_env = tmp_path / "real_google.env"
    real_env.write_text("NOVA_GOOGLE_TTS_CREDENTIALS=google-tts-sa.json\n", encoding="utf-8")
    env_file.symlink_to(real_env)
    with pytest.raises(google_auth.GoogleAuthError):
        google_auth.resolve_credentials_path()
    status = google_auth.credentials_status()
    assert status["ready"] is False
    assert status["error"]
    assert str(secrets_dir) not in status["error"]


def test_cwa_weather_key_uses_secrets_dir_and_rejects_symlinks(tmp_path: Path, monkeypatch):
    from src.weather.weather import cwa_key

    monkeypatch.delenv("NOVA_CWA_API_KEY", raising=False)
    monkeypatch.delenv("CWA_API_KEY", raising=False)

    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    cwa_env = secrets_dir / "cwa.env"
    cwa_env.write_text('NOVA_CWA_API_KEY="secrets-cwa-key"\n', encoding="utf-8")
    monkeypatch.setenv("NOVA_AVATAR_SECRETS_DIR", str(secrets_dir))

    assert cwa_key() == "secrets-cwa-key"

    # OS env overrides secrets/cwa.env
    monkeypatch.setenv("NOVA_CWA_API_KEY", "os-cwa-key")
    assert cwa_key() == "os-cwa-key"

    # Symlinked cwa.env is rejected
    monkeypatch.delenv("NOVA_CWA_API_KEY", raising=False)
    real_env = tmp_path / "real_cwa.env"
    real_env.write_text("NOVA_CWA_API_KEY=bad-link\n", encoding="utf-8")
    cwa_env.unlink()
    cwa_env.symlink_to(real_env)
    assert cwa_key() == ""


def test_musetalk_cache_paths_follow_cache_dir_without_breaking_defaults(tmp_path: Path, monkeypatch):
    from src.config.loader import load_config

    monkeypatch.setenv("NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED", "0")
    monkeypatch.delenv("NOVA_AVATAR_CACHE_DIR", raising=False)

    cfg_default = load_config("config/config_jetson.yaml")
    assert cfg_default.model.musetalk.unet_engine_path == ".local/jetson/musetalk-unet-fp16.engine"
    assert cfg_default.model.musetalk.tiny_vae_path == ".local/jetson/taesd"
    assert cfg_default.model.musetalk.tiny_vae_engine_path == ".local/jetson/musetalk-taesd-fp16.engine"

    cache_dir = tmp_path / "cache" / "jetson"
    monkeypatch.setenv("NOVA_AVATAR_CACHE_DIR", str(cache_dir))

    cfg_override = load_config("config/config_jetson.yaml")
    assert cfg_override.model.musetalk.unet_engine_path == str(
        cache_dir / "musetalk-unet-fp16.engine"
    )
    assert cfg_override.model.musetalk.tiny_vae_path == str(cache_dir / "taesd")
    assert cfg_override.model.musetalk.tiny_vae_engine_path == str(
        cache_dir / "musetalk-taesd-fp16.engine"
    )


def test_google_tts_resolves_config_prefixed_sa_path_from_secrets_dir(tmp_path: Path, monkeypatch):
    from src.tts import google_auth

    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)

    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    sa_file = secrets_dir / "google-tts-sa.json"
    sa_file.write_text('{"project_id": "demo-proj"}\n', encoding="utf-8")
    (secrets_dir / "google_tts.env").write_text(
        "NOVA_GOOGLE_TTS_CREDENTIALS=config/google-tts-sa.json\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("NOVA_AVATAR_SECRETS_DIR", str(secrets_dir))
    resolved, source = google_auth.resolve_credentials_path()
    assert resolved == sa_file.resolve()
    assert source == "secrets/google_tts.env"


def test_pytest_conftest_isolates_runtime_overrides_by_default():
    from src.config import overrides
    from src.config.schema import Config

    config_override = paths.get_config_dir() / "runtime_overrides.yaml"
    existed_before = config_override.exists()
    mtime_before = config_override.stat().st_mtime_ns if existed_before else None

    cfg = Config()
    cfg.llm.assistant_profile.assistant_name = "Test Isolated Assistant"
    overrides.persist_runtime_overrides(cfg)

    assert paths.get_state_dir() != paths.get_config_dir()
    isolated_file = paths.get_state_dir() / "runtime_overrides.yaml"
    assert isolated_file.is_file()
    assert overrides.load_runtime_overrides()["llm"]["assistant_profile"]["assistant_name"] == "Test Isolated Assistant"
    if existed_before:
        assert config_override.stat().st_mtime_ns == mtime_before
    else:
        assert not config_override.exists()






