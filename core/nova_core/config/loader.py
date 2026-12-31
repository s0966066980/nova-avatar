# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""Build the configuration from its file, the console's saved settings and the environment."""
from __future__ import annotations

import os
import re
from dataclasses import fields
from pathlib import Path
from typing import Any, Optional

import yaml

from nova_core.config.schema import (
    AppConfig, AssistantProfileConfig, AudioConfig, BoardConfig, Config, ConversationConfig, GreetingConfig,
    LLMConfig, ModelConfig, MuseTalkQualityConfig, ReplyRulesConfig, ReplyStreamingConfig, StageConfig, VADConfig,
    VideoConfig,
)
from nova_core.utils.logging import logger
from nova_core.utils.paths import get_config_dir, get_project_root
from nova_llm import config_section as llm_section
from nova_render import config_section as avatar_section
from nova_stt import config_section as asr_section
from nova_stt.config_section import ASRConfig
from nova_tts import config_section as tts_section
from nova_tts.config_section import TTSConfig

# libyaml parses the same files several times faster than PyYAML's own parser.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_ENV_REFERENCE = re.compile(r"\$\{([^}]+)\}")
_SWITCH_VALUES = {"1": True, "true": True, "0": False, "false": False}

# Settings removed because nothing read them; an older file may still set them. Fields of a
# processing layer's own section are dropped by that layer's ``migrate_config``.
_UNUSED_SETTINGS = {
    "vad": ("aggressiveness",),
    "audio": ("m", "sample_rate"),
    "video": ("width", "height"),
    "reply_streaming": ("soft_limit_chars", "hard_limit_chars"),
}
# The old rollout switch of a reply mode that is now the only one.
_UNUSED_ENVIRONMENT = (
    "NOVA_AVATAR_REPLY_STREAMING_ENABLED",
    "_".join(("LINLY", "REPLY", "STREAMING", "ENABLED")),
)
_LLM_PARTS = {"board": BoardConfig, "reply_rules": ReplyRulesConfig, "assistant_profile": AssistantProfileConfig}


# --------------------------------------------------------------------- dictionaries


def load_yaml_config(config_file: Path) -> dict[str, Any]:
    """A YAML file's settings, or none when it is missing.

    ``${NAME}`` is replaced by that environment variable, and left alone when it is unset.
    """
    try:
        text = config_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    text = _ENV_REFERENCE.sub(lambda reference: os.environ.get(reference[1], reference[0]), text)
    return yaml.load(text, Loader=_YAML_LOADER) or {}


def _merge_dicts(base: dict, override: dict) -> dict:
    """``base`` with ``override``'s values, section by section; neither is changed."""
    merged = {**base, **override}
    for key in base.keys() & override.keys():
        if isinstance(base[key], dict) and isinstance(override[key], dict):
            merged[key] = _merge_dicts(base[key], override[key])
    return merged


def _drop_unused_settings(settings: dict) -> dict:
    """The settings without those nothing reads, naming them once in the log."""
    kept, dropped = dict(settings), []
    for section, names in _UNUSED_SETTINGS.items():
        values = kept.get(section)
        if isinstance(values, dict):
            dropped += [f"{section}.{name}" for name in names if name in values]
            kept[section] = {name: value for name, value in values.items() if name not in names}
    if dropped:
        logger.info(f"設定 {'、'.join(dropped)} 沒有作用且已移除，忽略檔案中的值")
    return kept


# ------------------------------------------------------------------------- sections


def _known_only(kind: type, values: dict) -> Any:
    """``kind`` built from the values it has fields for; an older or newer file may hold others."""
    names = {field.name for field in fields(kind)}
    return kind(**{name: value for name, value in values.items() if name in names})


def _model_section(values: dict) -> ModelConfig:
    model = avatar_section.migrate_config(values)
    quality = MuseTalkQualityConfig(**(model.pop("musetalk", None) or {}))
    return ModelConfig(**model, musetalk=quality)


def _llm_section(values: dict) -> LLMConfig:
    llm = llm_section.migrate_config(values)
    for name, kind in _LLM_PARTS.items():
        if llm.get(name) is None:
            llm.pop(name, None)
        elif isinstance(llm[name], dict):
            llm[name] = _known_only(kind, llm[name])
    config = LLMConfig(**llm)
    llm_section.validate_config(config)
    return config


def _reply_streaming_section(values: dict) -> ReplyStreamingConfig:
    streaming = dict(values)
    if streaming.pop("enabled", None) is not None:
        logger.info("reply_streaming.enabled 已不再使用：串流是唯一的回覆模式")
    return ReplyStreamingConfig(**streaming)


def _stage_section(values: Any) -> StageConfig:
    from nova_core.config.stage_ask import validate_ask_set, validate_ask_sets
    from nova_core.greetings.content import validate_interval

    stage = _known_only(StageConfig, values if isinstance(values, dict) else {})
    if type(stage.idle_greeting_enabled) is not bool:
        raise ValueError("招呼開關須為布林值")
    stage.idle_greeting_seconds = validate_interval(stage.idle_greeting_seconds)
    stage.ask_sets = validate_ask_sets(stage.ask_sets)
    stage.ask_set = validate_ask_set(stage.ask_set, stage.ask_sets)
    return stage


def dict_to_config(config_dict: dict) -> Config:
    """Validate the settings and build the configuration.

    Each processing layer migrates and validates its own sections; the core only
    builds the dataclasses.
    """
    from nova_core.greetings.content import validate_content

    settings = _drop_unused_settings(config_dict)
    if settings.get("custom_video") is not None:
        logger.info("custom_video 設定段落已不再使用：自訂影音片段功能已移除")

    def section(name: str) -> dict:
        return settings.get(name) or {}

    return Config(
        app=AppConfig(**section("app")),
        model=_model_section(section("model")),
        tts=TTSConfig(**tts_section.migrate_config(section("tts"))),
        asr=ASRConfig(**asr_section.migrate_config(section("asr"))),
        vad=VADConfig(**section("vad")),
        llm=_llm_section(section("llm")),
        audio=AudioConfig(**section("audio")),
        video=VideoConfig(**section("video")),
        reply_streaming=_reply_streaming_section(section("reply_streaming")),
        stage=_stage_section(section("stage")),
        greeting=GreetingConfig(**validate_content(settings.get("greeting"))),
        conversation=ConversationConfig(**section("conversation")),
        pronunciations=tts_section.validate_pronunciations(settings.get("pronunciations") or []),
    )


# -------------------------------------------------------------------------- loading


def _switch(name: str, value: str) -> bool:
    try:
        return _SWITCH_VALUES[value.strip().lower()]
    except KeyError:
        raise ValueError(f"{name} must be 0, 1, false, or true") from None


def _saved_settings() -> dict:
    """What the console saved, unless an isolated diagnostic profile turned it off."""
    from nova_core.config.overrides import load_runtime_overrides

    name = "NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED"
    if not _switch(name, os.getenv(name, "1")):
        return {}
    saved = load_runtime_overrides()
    # The main role profile is the only source of the default voice. A tts
    # block an older console saved is ignored here and dropped on the next save.
    if saved.pop("tts", None) is not None:
        logger.info("runtime_overrides.yaml 的 tts 區塊已不再使用：預設聲音改由主數位人設定檔決定")
    return saved


def _environment_settings() -> dict:
    """Process-only settings; a benchmark's choice must never reach the saved ones."""
    for name in _UNUSED_ENVIRONMENT:
        if name in os.environ:
            logger.info(f"環境變數 {name} 已不再使用：串流是唯一的回覆模式")
    name = "NOVA_AVATAR_PREWARM_ENABLED"
    prewarm = os.getenv(name)
    return {} if prewarm is None else {"app": {"prewarm": _switch(name, prewarm)}}


def load_config(config_file: Optional[str] = None) -> Config:
    """The configuration to run with: the file, then the console's settings, then the environment.

    A relative ``config_file`` is taken from the project folder; without one,
    ``config/config.yaml`` is read.
    """
    path = get_project_root() / config_file if config_file else get_config_dir() / "config.yaml"
    settings = _merge_dicts(load_yaml_config(path), _saved_settings())
    config = dict_to_config(_merge_dicts(settings, _environment_settings()))
    # Saved TTS sources obey the same rules as settings requests: reference
    # audio paths move into the voice library or are cleared.
    tts_section.migrate_voice_sources(config.tts, where="設定檔")
    return config
