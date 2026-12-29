# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Domain-split runtime settings package for Nova Avatar."""
from __future__ import annotations

from typing import Any, Dict

from src.avatars.catalog import list_avatar_characters, list_engines
from src.avatars.face_detectors import list_face_detectors
from src.avatars.mouth_quality import quality_from_model
from src.server.settings.avatar import (
    apply_avatar,
    apply_mouth_quality,
    apply_musetalk_weights,
    apply_video_settings,
    delete_musetalk_weights,
    musetalk_weights_snapshot,
    video_output_snapshot,
)
from src.server.settings.common import SettingsError, resolve_dep
from src.server.settings.llm import (
    apply_llm_behavior,
    apply_llm_model,
    apply_reply_rules,
    assistant_profile_snapshot,
    fetch_llm_catalog,
    fetch_ollama_models,
    is_ollama_endpoint,
    llm_snapshot,
    ollama_native_url,
    probe_openai_model,
    reply_rules_snapshot,
    resolve_provider,
    validate_assistant_profile,
)
from src.server.settings.speech import (
    apply_stt_settings,
    apply_tts_settings,
    apply_vad_settings,
    list_vad_engines,
    speech_snapshot,
    vad_snapshot,
)
from src.server.settings.stage import (
    apply_stage_background,
    apply_stage_settings,
    stage_snapshot,
    validate_board_max_items,
    validate_board_preset,
    validate_board_style,
    validate_greeting_mode,
    validate_greeting_prompt,
    validate_recommended_prompts_preview_payload,
    validate_stage_caption_max_chars,
    validate_stage_recommended_prompts,
    validate_stage_welcome_text,
    validate_welcome_preview_payload,
)
from src.server.settings.weather import (
    validate_weather_settings,
    weather_snapshot,
    weather_summary,
)


def current_snapshot(config) -> Dict[str, Any]:
    """Assemble the full runtime settings snapshot across all domains."""
    characters = resolve_dep("list_avatar_characters", list_avatar_characters)()
    engines = resolve_dep("list_engines", list_engines)(characters)
    model_cfg = config.model
    return {
        "llm": llm_snapshot(config),
        "avatar": {
            "type": model_cfg.type,
            "avatar_id": model_cfg.avatar_id,
            "face_detectors": list_face_detectors(),
            "musetalk_weights": musetalk_weights_snapshot(config),
        },
        "avatar_quality": quality_from_model(model_cfg),
        "video": video_output_snapshot(config),
        "engines": engines,
        "characters": characters,
        "vad": vad_snapshot(config),
        "speech": speech_snapshot(config),
        "stage": stage_snapshot(config),
        "weather": weather_summary(config),
    }


__all__ = [
    "SettingsError",
    "apply_avatar",
    "apply_llm_behavior",
    "apply_llm_model",
    "apply_mouth_quality",
    "apply_musetalk_weights",
    "apply_reply_rules",
    "apply_stage_background",
    "apply_stage_settings",
    "apply_stt_settings",
    "apply_tts_settings",
    "apply_vad_settings",
    "apply_video_settings",
    "assistant_profile_snapshot",
    "current_snapshot",
    "delete_musetalk_weights",
    "fetch_llm_catalog",
    "fetch_ollama_models",
    "is_ollama_endpoint",
    "list_vad_engines",
    "llm_snapshot",
    "musetalk_weights_snapshot",
    "ollama_native_url",
    "probe_openai_model",
    "quality_from_model",
    "reply_rules_snapshot",
    "resolve_provider",
    "speech_snapshot",
    "stage_snapshot",
    "vad_snapshot",
    "validate_assistant_profile",
    "validate_board_max_items",
    "validate_board_preset",
    "validate_board_style",
    "validate_greeting_mode",
    "validate_greeting_prompt",
    "validate_recommended_prompts_preview_payload",
    "validate_stage_caption_max_chars",
    "validate_stage_recommended_prompts",
    "validate_stage_welcome_text",
    "validate_welcome_preview_payload",
    "validate_weather_settings",
    "video_output_snapshot",
    "weather_snapshot",
    "weather_summary",
]
