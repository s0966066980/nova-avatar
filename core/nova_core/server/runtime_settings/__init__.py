# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""執行時設定：把各功能的快照與套用函式組成一份（各功能的程式在同資料夾的模組）。

- `shared`：SettingsError 與共用工具。
- `llm`、`stage`、`avatar`、`speech`：各自的快照、驗證與套用。
- 這裡只有 `current_snapshot`（把各功能的快照合成），並重新匯出
  其他模組從這裡匯入的名稱。
"""
from __future__ import annotations

from typing import Any, Dict
from nova_llm.config_section import (
    DEFAULT_RESPONSE_MAX_CHARS,
    active_endpoint_name,
    load_system_prompt,
    rules_from_config,
)
from nova_contracts.avatar import AvatarService
from nova_contracts.tts import TtsService
from nova_core.server.runtime_settings.shared import SettingsError  # noqa: F401
from nova_core.server.runtime_settings.stage import (  # noqa: F401
    MIN_STAGE_CAPTION_MAX_CHARS,
    MAX_STAGE_CAPTION_MAX_CHARS,
    stage_snapshot,
    apply_stage_settings,
    apply_stage_background,
)
from nova_core.server.runtime_settings.llm import (  # noqa: F401
    assistant_profile_snapshot,
    ollama_native_url,
    _is_embedding_model,
    format_bytes,
    resolve_provider,
    endpoint_choices,
    reply_rules_snapshot,
    apply_reply_rules,
    apply_llm_behavior,
    validate_board_max_items,
    fetch_ollama_models,
    apply_llm_model,
    fetch_llm_catalog,
)
from nova_core.server.runtime_settings.avatar import (  # noqa: F401
    video_output_snapshot,
    apply_video_settings,
    apply_avatar,
    apply_mouth_quality,
    apply_musetalk_weights,
    delete_musetalk_weights,
    musetalk_weights_snapshot,
)
from nova_core.server.runtime_settings.speech import (  # noqa: F401
    vad_snapshot,
    apply_vad_settings,
    TTS_ENGINE_META,
    _catalog,
    stt_snapshot,
    speech_snapshot,
    apply_stt_settings,
    apply_pronunciations,
    validate_role_tts_settings,
    preview_profile_voice,
)


def current_snapshot(config, *, tts: TtsService, avatars: AvatarService) -> Dict[str, Any]:
    characters = avatars.list_characters()
    engines = avatars.list_engines(characters)
    llm = config.llm
    model_cfg = config.model
    return {
        "llm": {
            "model": llm.model,
            "endpoint": active_endpoint_name(llm),
            "endpoints": endpoint_choices(config),
            "base_url": llm.base_url,
            "provider": resolve_provider(config),
            "system_prompt": load_system_prompt(config),
            "assistant_profile": assistant_profile_snapshot(config),
            "response_max_chars": int(
                getattr(llm, "response_max_chars", DEFAULT_RESPONSE_MAX_CHARS)
            ),
            "board_max_items": validate_board_max_items(
                getattr(getattr(llm, "board", None), "max_items", 8)
            ),
            "semantic_wait_seconds": float(
                getattr(config.reply_streaming, "semantic_wait_seconds", 0.5) or 0.5
            ),
            "reply_rules": rules_from_config(config),
        },
        "avatar": {
            "type": model_cfg.type,
            "avatar_id": model_cfg.avatar_id,
        },
        "musetalk_weights": musetalk_weights_snapshot(config, avatars=avatars),
        "face_detectors": avatars.list_face_detectors(),
        "avatar_quality": avatars.quality_from_model(model_cfg),
        "video": video_output_snapshot(config, avatars=avatars),
        "engines": engines,
        "characters": characters,
        "vad": vad_snapshot(config),
        "speech": speech_snapshot(config, tts=tts),
        "stage": stage_snapshot(config),
    }
