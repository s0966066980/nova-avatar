# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Backward-compatible facade for runtime settings (re-exports src.server.settings)."""
from __future__ import annotations

from src.asr.factory import activate_asr_engine, create_asr_engine
from src.avatars.catalog import avatars_root, list_avatar_characters, list_engines
from src.avatars.mouth_quality import quality_from_model
from src.config.overrides import persist_runtime_overrides
from src.llm.llamacpp import ensure_server, find_llama_server, list_gguf_models, server_status
from src.llm.service import switch_llm_endpoint
from src.server.settings import current_snapshot
from src.server.settings.avatar import (
    _release_gpu_resources, _reload_avatar, apply_avatar, apply_mouth_quality,
    apply_musetalk_weights, apply_video_settings, delete_musetalk_weights,
    musetalk_weights_snapshot, video_output_snapshot,
)
from src.server.settings.common import _RULES_LOCK, _SWITCH_LOCK, SettingsError
from src.server.settings.llm import (
    _build_cloud_model_entries, _cloud_llm_snapshot, _fetch_ollama_tags, _fetch_openai_models,
    _is_embedding_model, _probe_openai_models_catalog, apply_llm_behavior, apply_llm_model,
    apply_reply_rules, assistant_profile_snapshot, fetch_llm_catalog, fetch_ollama_models,
    format_bytes, is_ollama_endpoint, ollama_native_url, probe_openai_model,
    reply_rules_snapshot, resolve_provider, validate_assistant_profile,
)
from src.server.settings.speech import (
    STT_DEVICES, STT_ENGINE_META, STT_LANGUAGES, STT_MODELS_BY_ENGINE, STT_MODEL_SIZES,
    TTS_ENGINE_META, VAD_ENGINE_META, VAD_RANGES, _catalog, _clamp_number, _engine_available,
    _google_credentials_hint, _module_installed, _parse_google_speaking_rate,
    _pick_preview_voice, _preview_tts, _require_no_sessions, _resolve_edge_voice_default,
    _resolve_google_tts_settings, _resolve_google_voice_default, _resolve_melotts_voice_default,
    apply_stt_settings, apply_tts_settings, apply_vad_settings,
    list_vad_engines, speech_snapshot, vad_snapshot,
)
from src.server.settings.stage import (
    BOARD_PRESETS, BOARD_STYLES, DEFAULT_BOARD_HEIGHT, DEFAULT_BOARD_OPEN_X,
    DEFAULT_BOARD_OPEN_Y, DEFAULT_BOARD_PRESET, DEFAULT_BOARD_STYLE, DEFAULT_BOARD_TRANSPARENCY,
    DEFAULT_BOARD_WIDTH, DEFAULT_BOARD_X, DEFAULT_BOARD_Y, DEFAULT_CAPTION_WIDTH,
    DEFAULT_CAPTION_X, DEFAULT_CAPTION_Y, DEFAULT_GREETING_MODE, DEFAULT_MIC_PRESET,
    DEFAULT_MIC_X, DEFAULT_MIC_Y, DEFAULT_RECOMMENDED_PROMPTS_COUNT,
    DEFAULT_RECOMMENDED_PROMPTS_MAX_CHARS, DEFAULT_STAGE_CAPTION_MAX_CHARS,
    DEFAULT_STAGE_IDLE_RESET_SECONDS, DEFAULT_WELCOME_MAX_CHARS, DEFAULT_WELCOME_MIN_CHARS,
    GREETING_MODES, MAX_BOARD_HEIGHT, MAX_BOARD_MAX_ITEMS, MAX_BOARD_WIDTH,
    MAX_GREETING_PROMPT_CHARS, MAX_RECOMMENDED_PROMPTS_COUNT,
    MAX_RECOMMENDED_PROMPTS_MAX_CHARS, MAX_STAGE_CAPTION_MAX_CHARS,
    MAX_STAGE_IDLE_RESET_SECONDS, MAX_STAGE_WELCOME_TEXT_CHARS, MAX_WELCOME_CHARS,
    MIN_BOARD_HEIGHT, MIN_BOARD_MAX_ITEMS, MIN_BOARD_WIDTH, MIN_CAPTION_WIDTH,
    MIN_RECOMMENDED_PROMPTS_COUNT, MIN_RECOMMENDED_PROMPTS_MAX_CHARS,
    MIN_STAGE_CAPTION_MAX_CHARS, MIN_STAGE_IDLE_RESET_SECONDS, MIN_WELCOME_CHARS,
    _validate_int_range, apply_stage_background, apply_stage_settings, stage_snapshot,
    validate_board_max_items, validate_board_preset, validate_board_style,
    validate_greeting_mode, validate_greeting_prompt,
    validate_recommended_prompts_preview_payload, validate_stage_caption_max_chars,
    validate_stage_recommended_prompts, validate_stage_welcome_text,
    validate_welcome_preview_payload,
)
from src.server.settings.weather import (
    validate_weather_settings, weather_snapshot, weather_summary,
)

__all__ = [
    "BOARD_PRESETS", "BOARD_STYLES", "DEFAULT_BOARD_HEIGHT", "DEFAULT_BOARD_OPEN_X",
    "DEFAULT_BOARD_OPEN_Y", "DEFAULT_BOARD_PRESET", "DEFAULT_BOARD_STYLE",
    "DEFAULT_BOARD_TRANSPARENCY", "DEFAULT_BOARD_WIDTH", "DEFAULT_BOARD_X", "DEFAULT_BOARD_Y",
    "DEFAULT_CAPTION_WIDTH", "DEFAULT_CAPTION_X", "DEFAULT_CAPTION_Y", "DEFAULT_GREETING_MODE",
    "DEFAULT_MIC_PRESET", "DEFAULT_MIC_X", "DEFAULT_MIC_Y", "DEFAULT_RECOMMENDED_PROMPTS_COUNT",
    "DEFAULT_RECOMMENDED_PROMPTS_MAX_CHARS", "DEFAULT_STAGE_CAPTION_MAX_CHARS",
    "DEFAULT_STAGE_IDLE_RESET_SECONDS", "DEFAULT_WELCOME_MAX_CHARS", "DEFAULT_WELCOME_MIN_CHARS",
    "GREETING_MODES", "MAX_BOARD_HEIGHT", "MAX_BOARD_MAX_ITEMS",
    "MAX_BOARD_WIDTH", "MAX_GREETING_PROMPT_CHARS", "MAX_RECOMMENDED_PROMPTS_COUNT",
    "MAX_RECOMMENDED_PROMPTS_MAX_CHARS", "MAX_STAGE_CAPTION_MAX_CHARS",
    "MAX_STAGE_IDLE_RESET_SECONDS", "MAX_STAGE_WELCOME_TEXT_CHARS", "MAX_WELCOME_CHARS",
    "MIN_BOARD_HEIGHT", "MIN_BOARD_MAX_ITEMS", "MIN_BOARD_WIDTH", "MIN_CAPTION_WIDTH",
    "MIN_RECOMMENDED_PROMPTS_COUNT", "MIN_RECOMMENDED_PROMPTS_MAX_CHARS",
    "MIN_STAGE_CAPTION_MAX_CHARS", "MIN_STAGE_IDLE_RESET_SECONDS", "MIN_WELCOME_CHARS", "STT_DEVICES", "STT_ENGINE_META", "STT_LANGUAGES",
    "STT_MODELS_BY_ENGINE", "STT_MODEL_SIZES", "SettingsError", "TTS_ENGINE_META",
    "VAD_ENGINE_META", "VAD_RANGES", "activate_asr_engine", "apply_avatar",
    "apply_llm_behavior", "apply_llm_model", "apply_mouth_quality", "apply_musetalk_weights",
    "apply_reply_rules",
    "apply_stage_background", "apply_stage_settings", "apply_stt_settings", "apply_tts_settings",
    "apply_vad_settings", "apply_video_settings", "assistant_profile_snapshot", "avatars_root",
    "create_asr_engine", "current_snapshot", "delete_musetalk_weights", "ensure_server",
    "fetch_llm_catalog",
    "fetch_ollama_models", "find_llama_server", "format_bytes", "is_ollama_endpoint",
    "list_avatar_characters", "list_engines", "list_gguf_models", "list_vad_engines",
    "ollama_native_url", "musetalk_weights_snapshot", "persist_runtime_overrides",
    "probe_openai_model", "quality_from_model",
    "reply_rules_snapshot", "resolve_provider", "server_status", "speech_snapshot",
    "stage_snapshot", "switch_llm_endpoint", "vad_snapshot", "validate_assistant_profile",
    "validate_board_max_items", "validate_board_preset", "validate_board_style",
    "validate_greeting_mode", "validate_greeting_prompt",
    "validate_recommended_prompts_preview_payload", "validate_stage_caption_max_chars",
    "validate_stage_recommended_prompts", "validate_stage_welcome_text",
    "validate_welcome_preview_payload", "validate_weather_settings", "video_output_snapshot",
    "weather_snapshot", "weather_summary",
]
