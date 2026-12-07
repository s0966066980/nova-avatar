# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""執行時設定：Ollama 模型列表、LLM 切換、數字人切換與配置持久化。"""
from __future__ import annotations

import gc
import base64
import math
import threading
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from src.avatars.catalog import (
    ENGINE_META,
    avatars_root,
    apply_engine_paths,
    is_safe_avatar_id,
    list_avatar_characters,
    list_engines,
    find_preview_image,
)
from src.avatars.video_output import output_dimensions
from src.avatars.mouth_quality import (
    QualityError,
    apply_quality_to_model,
    quality_from_model,
)
from src.config.overrides import (
    MAX_STAGE_RECOMMENDED_PROMPTS,
    MAX_STAGE_RECOMMENDED_PROMPT_CHARS,
    normalize_recommended_prompts,
    persist_runtime_overrides,
)
from src.llm.base import (
    DEFAULT_RESPONSE_MAX_CHARS,
    load_system_prompt,
    response_token_budget,
    validate_response_max_chars,
)
from src.llm.cloud_presets import (
    CLOUD_PRESETS,
    PLACEHOLDER_API_KEYS,
    classify_openai_error,
    get_cloud_preset,
    match_cloud_preset,
    normalize_base_url,
    resolve_cloud_key_status,
    resolve_llm_api_key,
    validate_openai_base_url,
)
from src.llm.llamacpp import (
    ensure_server,
    find_llama_server,
    list_gguf_models,
    openai_base_url,
    server_status,
)
from src.llm.service import switch_llm_endpoint
from src.llm.rules import default_rules, rules_from_config, snapshot_from_config, validate_rules
from src.asr.factory import activate_asr_engine, create_asr_engine
from src.asr.engines.funasr import local_funasr_model_ready
from src.tts import google_auth, google_quota
from src.tts.engines.google import (
    DEFAULT_VOICE_EN_US,
    DEFAULT_VOICE_ZH_TW,
    MAX_SPEAKING_RATE,
    MIN_SPEAKING_RATE,
    _is_usable_google_voice,
    list_google_voices,
)
from src.tts.google_quota import GoogleTTSQuotaExceededError, classify_voice_tier
from src.utils.logging import logger
from src.avatars.presentation import mode as presentation_mode

_SWITCH_LOCK = threading.Lock()
_RULES_LOCK = threading.RLock()

DEFAULT_STAGE_CAPTION_MAX_CHARS = 120
MIN_STAGE_CAPTION_MAX_CHARS = 20
MAX_STAGE_CAPTION_MAX_CHARS = 2000
DEFAULT_STAGE_IDLE_RESET_SECONDS = 3
MIN_STAGE_IDLE_RESET_SECONDS = 3
MAX_STAGE_IDLE_RESET_SECONDS = 300
DEFAULT_CAPTION_X = 50
DEFAULT_CAPTION_Y = 90
DEFAULT_CAPTION_WIDTH = 100
MIN_CAPTION_WIDTH = 40
BOARD_STYLES = ("glass", "slate", "cue")
BOARD_PRESETS = ("tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br", "custom")
DEFAULT_BOARD_STYLE = "glass"
DEFAULT_BOARD_WIDTH = 252
DEFAULT_BOARD_HEIGHT = 300
DEFAULT_BOARD_TRANSPARENCY = 28
DEFAULT_BOARD_X = 100
DEFAULT_BOARD_Y = 0
DEFAULT_BOARD_PRESET = "tr"
DEFAULT_BOARD_OPEN_X = 50
DEFAULT_BOARD_OPEN_Y = 8
DEFAULT_MIC_X = 50
DEFAULT_MIC_Y = 62
DEFAULT_MIC_PRESET = "custom"
MIN_BOARD_WIDTH = 200
MAX_BOARD_WIDTH = 720
MIN_BOARD_HEIGHT = 180
MAX_BOARD_HEIGHT = 720
MIN_BOARD_MAX_ITEMS = 1
MAX_BOARD_MAX_ITEMS = 12
MAX_STAGE_WELCOME_TEXT_CHARS = 500


def validate_stage_welcome_text(value: Any) -> str:
    """Validate and normalize the stage welcome message text."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("舞台歡迎詞須為文字")
    text = value.strip()
    if len(text) > MAX_STAGE_WELCOME_TEXT_CHARS:
        raise ValueError(f"舞台歡迎詞最多 {MAX_STAGE_WELCOME_TEXT_CHARS} 字")
    return text


def validate_stage_recommended_prompts(value: Any) -> list[str]:
    """Validate and normalize 0–4 non-empty visitor recommended prompts."""
    return normalize_recommended_prompts(
        value,
        max_items=MAX_STAGE_RECOMMENDED_PROMPTS,
        max_length=MAX_STAGE_RECOMMENDED_PROMPT_CHARS,
        strict=True,
    )


def assistant_profile_snapshot(config) -> Dict[str, Any]:
    """Return the profile currently effective for this process, including migration."""
    profile = getattr(config.llm, "assistant_profile", None)
    return {
        "assistant_name": str(getattr(profile, "assistant_name", "") or ""),
        "system_prompt": load_system_prompt(config),
        "restriction_prompt": str(getattr(profile, "restriction_prompt", "") or ""),
        "output_locale": str(getattr(profile, "output_locale", "zh-TW") or "zh-TW"),
        "enforce_output_locale": bool(getattr(profile, "enforce_output_locale", True)),
        "forbidden_self_names": list(getattr(profile, "forbidden_self_names", []) or []),
    }


def validate_assistant_profile(values: Any) -> Dict[str, Any]:
    if not isinstance(values, dict):
        raise SettingsError("助手設定必須是物件")
    name = str(values.get("assistant_name", "") or "").strip()
    prompt = str(values.get("system_prompt", "") or "").strip()
    restrictions = str(values.get("restriction_prompt", "") or "").strip()
    locale = str(values.get("output_locale", "zh-TW") or "zh-TW").strip()
    enabled = values.get("enforce_output_locale", True)
    forbidden = values.get("forbidden_self_names", [])
    if not prompt:
        raise SettingsError("System Prompt 不可為空")
    if len(name) > 200 or len(prompt) > 8000 or len(restrictions) > 8000:
        raise SettingsError("助手名稱、System Prompt 或限制 Prompt 超過長度限制")
    if locale not in {"zh-TW", "en-US"}:
        raise SettingsError("輸出語系目前只支援 zh-TW 或 en-US")
    if not isinstance(enabled, bool):
        raise SettingsError("強制語系正規化必須是布林值")
    if not isinstance(forbidden, list) or not all(isinstance(item, str) for item in forbidden):
        raise SettingsError("禁止自稱名稱必須是字串陣列")
    return {
        "assistant_name": name,
        "system_prompt": prompt,
        "restriction_prompt": restrictions,
        "output_locale": locale,
        "enforce_output_locale": enabled,
        "forbidden_self_names": [item.strip() for item in forbidden if item.strip()][:100],
    }


class SettingsError(Exception):
    def __init__(self, message: str, status: int = 400, extra: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra or {}


def ollama_native_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[:-3]
    return url or "http://localhost:11434"


def is_ollama_endpoint(base_url: str) -> bool:
    raw = (base_url or "").lower()
    if "11434" in raw or "ollama" in raw:
        return True
    host = (urlparse(base_url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _is_embedding_model(name: str, family: str = "") -> bool:
    blob = f"{name} {family}".lower()
    return "embed" in blob or "bert" in blob


def format_bytes(size: Optional[int]) -> str:
    if not size or size <= 0:
        return ""
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            if unit in {"B", "KB"}:
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return ""


def resolve_provider(config) -> str:
    provider = (getattr(config.llm, "provider", "") or "").strip().lower()
    if provider in {"ollama", "llamacpp", "openai"}:
        return provider
    if "11434" in (config.llm.base_url or ""):
        return "ollama"
    if "8080" in (config.llm.base_url or "") or str(config.llm.model).endswith(".gguf"):
        return "llamacpp"
    return "ollama" if is_ollama_endpoint(config.llm.base_url) else "openai"


def _cloud_llm_snapshot(config) -> Dict[str, Any]:
    llm = config.llm
    base_url = str(getattr(llm, "base_url", "") or "")
    preset_id = match_cloud_preset(base_url)
    status = resolve_cloud_key_status(
        preset_id=preset_id,
        base_url=base_url,
        config_api_key=str(getattr(llm, "api_key", "") or ""),
    )
    return {
        "cloud_preset": preset_id,
        "key_configured": bool(status.get("configured", False)),
        "expected_env_var": str(status.get("expected_env_var", "NOVA_LLM_API_KEY") or "NOVA_LLM_API_KEY"),
        "key_source": str(status.get("source", "") or ""),
    }


def current_snapshot(config) -> Dict[str, Any]:
    characters = list_avatar_characters()
    engines = list_engines(characters)
    llm = config.llm
    model_cfg = config.model
    cloud_meta = _cloud_llm_snapshot(config)
    return {
        "llm": {
            "model": llm.model,
            "base_url": llm.base_url,
            "provider": resolve_provider(config),
            **cloud_meta,
            "system_prompt": load_system_prompt(config),
            "assistant_profile": assistant_profile_snapshot(config),
            "response_max_chars": int(
                getattr(llm, "response_max_chars", DEFAULT_RESPONSE_MAX_CHARS)
            ),
            "board_max_items": validate_board_max_items(
                getattr(getattr(llm, "board", None), "max_items", 8)
            ),
            "reply_mode": (
                "streaming"
                if bool(getattr(config.reply_streaming, "enabled", False))
                else "legacy"
            ),
            "semantic_wait_seconds": float(
                getattr(config.reply_streaming, "semantic_wait_seconds", 0.5) or 0.5
            ),
            "reply_rules": rules_from_config(config),
        },
        "avatar": {
            "type": model_cfg.type,
            "avatar_id": model_cfg.avatar_id,
            "presentation": presentation_mode(config),
        },
        "avatar_quality": quality_from_model(model_cfg),
        "video": video_output_snapshot(config),
        "engines": engines,
        "characters": characters,
        "vad": vad_snapshot(config),
        "speech": speech_snapshot(config),
        "stage": stage_snapshot(config),
        "weather": {
            "enabled": bool(getattr(getattr(config, "weather", None), "enabled", True)),
            "county": str(getattr(getattr(config, "weather", None), "county", "") or ""),
            "town": str(getattr(getattr(config, "weather", None), "town", "") or ""),
        },
    }


def video_output_snapshot(config) -> Dict[str, Any]:
    """Describe the next connection's output using the source image dimensions."""
    max_height = int(getattr(getattr(config, "video", None), "max_height", 0))
    source_width = source_height = output_width = output_height = None
    avatar_id = getattr(config.model, "avatar_id", "")
    if is_safe_avatar_id(avatar_id):
        preview = find_preview_image(avatars_root() / avatar_id)
        if preview is not None:
            from PIL import Image

            try:
                with Image.open(preview) as image:
                    source_width, source_height = image.size
                output_width, output_height = output_dimensions(source_width, source_height, max_height)
            except (OSError, ValueError):
                pass
    return {
        "max_height": max_height,
        "height_options": [450, 540, 720, 960, 1280, 1920, 0],
        "source_width": source_width,
        "source_height": source_height,
        "output_width": output_width,
        "output_height": output_height,
    }


def apply_video_settings(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """Persist output size for new sessions; existing recorders keep their size."""
    if not isinstance(params, dict) or "max_height" not in params:
        raise SettingsError("請指定數字人輸出解析度 max_height")
    height = params["max_height"]
    if isinstance(height, bool) or not isinstance(height, int) or (height != 0 and not 2 <= height <= 2160):
        raise SettingsError("輸出高度必須為 0（原始尺寸），或 2–2160 的整數")
    previous = config.video.max_height
    config.video.max_height = height
    try:
        persist_runtime_overrides(config)
    except Exception:
        config.video.max_height = previous
        raise
    return video_output_snapshot(config)


def reply_rules_snapshot(config) -> Dict[str, Any]:
    """Return the currently published Rule snapshot and editable defaults."""
    return {
        "rules": rules_from_config(config),
        "defaults": {"revision": 1, **default_rules()},
        "limits": {"max_rule_chars": 12000, "max_total_chars": 24000},
    }


def apply_reply_rules(config, values: Any, expected_revision: Any = None) -> Dict[str, Any]:
    """Validate, persist and publish all three rules as one version."""
    if not isinstance(values, dict):
        raise SettingsError("Rule 必須是物件")
    with _RULES_LOCK:
        current = snapshot_from_config(config)
        if expected_revision is not None:
            try:
                expected = int(expected_revision)
            except (TypeError, ValueError) as exc:
                raise SettingsError("expected_revision 必須是整數") from exc
            if isinstance(expected_revision, float) and not expected_revision.is_integer():
                raise SettingsError("expected_revision 必須是整數")
            if expected != current.revision:
                raise SettingsError(
                    "Rule 版本已更新，請重新載入後再儲存",
                    status=409,
                    extra={"current": current.as_dict()},
                )
        try:
            checked = validate_rules(values, revision=current.revision + 1)
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc
        rule_config = getattr(config.llm, "reply_rules", None)
        if rule_config is None:
            from src.config.schema import ReplyRulesConfig
            rule_config = ReplyRulesConfig()
            config.llm.reply_rules = rule_config
        rule_config.revision = int(checked["revision"])
        rule_config.activation = str(checked["activation"])
        rule_config.speech = str(checked["speech"])
        rule_config.board = str(checked["board"])
        try:
            persist_runtime_overrides(config)
        except Exception as exc:
            # Restore the in-memory snapshot when persistence fails.
            rule_config.revision = current.revision
            rule_config.activation = current.activation
            rule_config.speech = current.speech
            rule_config.board = current.board
            raise SettingsError(f"儲存 Rule 失敗：{exc}", status=500) from exc
        return {
            "rules": rules_from_config(config),
            "applied_revision": int(checked["revision"]),
        }


def apply_llm_behavior(config, assistant_profile: Any, rules: Any, expected_revision: Any = None) -> Dict[str, Any]:
    """Save the model-independent persona and Rules together, without loading a model."""
    from src.config.schema import AssistantProfileConfig, ReplyRulesConfig

    profile = validate_assistant_profile(assistant_profile)
    with _RULES_LOCK:
        current = snapshot_from_config(config)
        if expected_revision is not None:
            try:
                expected = int(expected_revision)
            except (TypeError, ValueError) as exc:
                raise SettingsError("expected_revision 必須是整數") from exc
            if isinstance(expected_revision, bool) or (
                isinstance(expected_revision, float) and not expected_revision.is_integer()
            ):
                raise SettingsError("expected_revision 必須是整數")
            if expected != current.revision:
                raise SettingsError("Rule 版本已更新，請重新載入後再儲存", status=409,
                                    extra={"current": current.as_dict()})
        try:
            checked = validate_rules(rules, revision=current.revision)
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc
        if any(checked[field] != getattr(current, field) for field in ("activation", "speech", "board")):
            checked["revision"] = current.revision + 1
        previous_profile = config.llm.assistant_profile
        previous_rules = config.llm.reply_rules
        profile_changed = assistant_profile_snapshot(config) != profile
        config.llm.assistant_profile = AssistantProfileConfig(**profile)
        config.llm.reply_rules = ReplyRulesConfig(**checked)
        try:
            persist_runtime_overrides(config)
        except Exception as exc:
            config.llm.assistant_profile = previous_profile
            config.llm.reply_rules = previous_rules
            raise SettingsError(f"儲存 Prompt 與規則失敗：{exc}", status=500) from exc
        switch_llm_endpoint(model=config.llm.model, system_prompt=profile["system_prompt"],
                            reset_history=profile_changed)
        return {"assistant_profile": profile, "system_prompt": profile["system_prompt"],
                "rules": checked, "applied_revision": checked["revision"],
                "history_reset": profile_changed}


def validate_stage_caption_max_chars(value) -> int:
    """驗證舞台字幕顯示上限。"""
    if isinstance(value, bool):
        raise ValueError("舞台字幕顯示上限必須是整數")
    try:
        normalized = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("舞台字幕顯示上限必須是整數") from exc
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("舞台字幕顯示上限必須是整數")
    if not MIN_STAGE_CAPTION_MAX_CHARS <= normalized <= MAX_STAGE_CAPTION_MAX_CHARS:
        raise ValueError(
            f"舞台字幕顯示上限必須介於 {MIN_STAGE_CAPTION_MAX_CHARS} 到 "
            f"{MAX_STAGE_CAPTION_MAX_CHARS} 之間"
        )
    return normalized


def validate_board_max_items(value) -> int:
    """驗證單輪看板可顯示的項目數。"""
    if isinstance(value, bool):
        raise ValueError("看板項目上限必須是整數")
    try:
        normalized = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("看板項目上限必須是整數") from exc
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("看板項目上限必須是整數")
    if not MIN_BOARD_MAX_ITEMS <= normalized <= MAX_BOARD_MAX_ITEMS:
        raise ValueError(
            f"看板項目上限必須介於 {MIN_BOARD_MAX_ITEMS} 到 "
            f"{MAX_BOARD_MAX_ITEMS} 之間"
        )
    return normalized


def _validate_int_range(value, *, field: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field}必須是整數")
    try:
        normalized = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field}必須是整數") from exc
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{field}必須是整數")
    if not minimum <= normalized <= maximum:
        raise ValueError(f"{field}必須介於 {minimum} 到 {maximum} 之間")
    return normalized


def validate_board_style(value) -> str:
    style = str(value or "").strip()
    if style not in BOARD_STYLES:
        raise ValueError("看板視窗樣式必須是 glass、slate 或 cue")
    return style


def validate_board_preset(value) -> str:
    preset = str(value or "").strip()
    if preset not in BOARD_PRESETS:
        raise ValueError("看板位置必須是九宮格預設或 custom")
    return preset


def stage_snapshot(config) -> Dict[str, Any]:
    from src.config.stage_composer import snapshot as composer_snapshot
    stage = getattr(config, "stage", None)
    caption = getattr(stage, "caption_max_chars", DEFAULT_STAGE_CAPTION_MAX_CHARS)
    return {
        **composer_snapshot(stage),
        "full_reset_seconds": 120,
        "background_id": str(getattr(stage, "background_id", "") or ""),
        "caption_max_chars": validate_stage_caption_max_chars(caption),
        "idle_reset_seconds": _validate_int_range(
            getattr(stage, "idle_reset_seconds", DEFAULT_STAGE_IDLE_RESET_SECONDS),
            field="舞台閒置清場時間",
            minimum=MIN_STAGE_IDLE_RESET_SECONDS,
            maximum=MAX_STAGE_IDLE_RESET_SECONDS,
        ),
        "caption_x": _validate_int_range(
            getattr(stage, "caption_x", DEFAULT_CAPTION_X),
            field="字幕帶左右位置",
            minimum=0,
            maximum=100,
        ),
        "caption_y": _validate_int_range(
            getattr(stage, "caption_y", DEFAULT_CAPTION_Y),
            field="字幕帶上下位置",
            minimum=0,
            maximum=100,
        ),
        "caption_width": _validate_int_range(
            getattr(stage, "caption_width", DEFAULT_CAPTION_WIDTH),
            field="字幕帶寬度",
            minimum=MIN_CAPTION_WIDTH,
            maximum=100,
        ),
        "board_style": validate_board_style(
            getattr(stage, "board_style", DEFAULT_BOARD_STYLE)
        ),
        "board_width": _validate_int_range(
            getattr(stage, "board_width", DEFAULT_BOARD_WIDTH),
            field="看板寬度",
            minimum=MIN_BOARD_WIDTH,
            maximum=MAX_BOARD_WIDTH,
        ),
        "board_height": _validate_int_range(
            getattr(stage, "board_height", DEFAULT_BOARD_HEIGHT),
            field="看板高度",
            minimum=MIN_BOARD_HEIGHT,
            maximum=MAX_BOARD_HEIGHT,
        ),
        "board_transparency": _validate_int_range(
            getattr(stage, "board_transparency", DEFAULT_BOARD_TRANSPARENCY),
            field="看板背景透明度",
            minimum=0,
            maximum=100,
        ),
        "board_x": _validate_int_range(
            getattr(stage, "board_x", DEFAULT_BOARD_X),
            field="看板左右位置",
            minimum=0,
            maximum=100,
        ),
        "board_y": _validate_int_range(
            getattr(stage, "board_y", DEFAULT_BOARD_Y),
            field="看板上下位置",
            minimum=0,
            maximum=100,
        ),
        "board_preset": validate_board_preset(
            getattr(stage, "board_preset", DEFAULT_BOARD_PRESET)
        ),
        "board_preview": bool(getattr(stage, "board_preview", False)),
        "board_open_x": _validate_int_range(
            getattr(stage, "board_open_x", DEFAULT_BOARD_OPEN_X),
            field="展開看板按鈕左右位置",
            minimum=0,
            maximum=100,
        ),
        "board_open_y": _validate_int_range(
            getattr(stage, "board_open_y", DEFAULT_BOARD_OPEN_Y),
            field="展開看板按鈕上下位置",
            minimum=0,
            maximum=100,
        ),
        "mic_x": _validate_int_range(
            getattr(stage, "mic_x", DEFAULT_MIC_X),
            field="麥克風左右位置",
            minimum=0,
            maximum=100,
        ),
        "mic_y": _validate_int_range(
            getattr(stage, "mic_y", DEFAULT_MIC_Y),
            field="麥克風上下位置",
            minimum=0,
            maximum=100,
        ),
        "mic_preset": validate_board_preset(
            getattr(stage, "mic_preset", DEFAULT_MIC_PRESET)
        ),
        "welcome_text": validate_stage_welcome_text(
            getattr(stage, "welcome_text", "")
        ),
        "welcome_speak": bool(getattr(stage, "welcome_speak", False)),
        "recommended_prompts": validate_stage_recommended_prompts(
            getattr(stage, "recommended_prompts", [])
        ),
    }


def apply_stage_settings(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """更新並持久化數字人舞台顯示設定。"""
    from src.config.stage_composer import validate as validate_composer
    stage = getattr(config, "stage", None)
    if stage is None:
        raise SettingsError("當前配置不支援舞台設定，請更新 config.yaml", status=400)
    payload = params or {}
    try:
        composer_values = validate_composer(payload, stage)
        if "caption_max_chars" in payload:
            stage.caption_max_chars = validate_stage_caption_max_chars(
                payload["caption_max_chars"]
            )
        if "idle_reset_seconds" in payload:
            stage.idle_reset_seconds = _validate_int_range(
                payload["idle_reset_seconds"],
                field="舞台閒置清場時間",
                minimum=MIN_STAGE_IDLE_RESET_SECONDS,
                maximum=MAX_STAGE_IDLE_RESET_SECONDS,
            )
        if "caption_x" in payload:
            stage.caption_x = _validate_int_range(
                payload["caption_x"],
                field="字幕帶左右位置",
                minimum=0,
                maximum=100,
            )
        if "caption_y" in payload:
            stage.caption_y = _validate_int_range(
                payload["caption_y"],
                field="字幕帶上下位置",
                minimum=0,
                maximum=100,
            )
        if "caption_width" in payload:
            stage.caption_width = _validate_int_range(
                payload["caption_width"],
                field="字幕帶寬度",
                minimum=MIN_CAPTION_WIDTH,
                maximum=100,
            )
        if "board_style" in payload:
            stage.board_style = validate_board_style(payload["board_style"])
        if "board_width" in payload:
            stage.board_width = _validate_int_range(
                payload["board_width"],
                field="看板寬度",
                minimum=MIN_BOARD_WIDTH,
                maximum=MAX_BOARD_WIDTH,
            )
        if "board_height" in payload:
            stage.board_height = _validate_int_range(
                payload["board_height"],
                field="看板高度",
                minimum=MIN_BOARD_HEIGHT,
                maximum=MAX_BOARD_HEIGHT,
            )
        if "board_transparency" in payload:
            stage.board_transparency = _validate_int_range(
                payload["board_transparency"],
                field="看板背景透明度",
                minimum=0,
                maximum=100,
            )
        if "board_x" in payload:
            stage.board_x = _validate_int_range(
                payload["board_x"],
                field="看板左右位置",
                minimum=0,
                maximum=100,
            )
        if "board_y" in payload:
            stage.board_y = _validate_int_range(
                payload["board_y"],
                field="看板上下位置",
                minimum=0,
                maximum=100,
            )
        if "board_preset" in payload:
            stage.board_preset = validate_board_preset(payload["board_preset"])
        if "board_preview" in payload:
            stage.board_preview = bool(payload["board_preview"])
        if "board_open_x" in payload:
            stage.board_open_x = _validate_int_range(
                payload["board_open_x"],
                field="展開看板按鈕左右位置",
                minimum=0,
                maximum=100,
            )
        if "board_open_y" in payload:
            stage.board_open_y = _validate_int_range(
                payload["board_open_y"],
                field="展開看板按鈕上下位置",
                minimum=0,
                maximum=100,
            )
        if "mic_x" in payload:
            stage.mic_x = _validate_int_range(
                payload["mic_x"],
                field="麥克風左右位置",
                minimum=0,
                maximum=100,
            )
        if "mic_y" in payload:
            stage.mic_y = _validate_int_range(
                payload["mic_y"],
                field="麥克風上下位置",
                minimum=0,
                maximum=100,
            )
        if "mic_preset" in payload:
            stage.mic_preset = validate_board_preset(payload["mic_preset"])
        if "welcome_text" in payload:
            stage.welcome_text = validate_stage_welcome_text(payload["welcome_text"])
        if "welcome_speak" in payload:
            if not isinstance(payload["welcome_speak"], bool):
                raise ValueError("進場歡迎語音開關須為布林值")
            stage.welcome_speak = payload["welcome_speak"]
        if "recommended_prompts" in payload:
            stage.recommended_prompts = validate_stage_recommended_prompts(
                payload["recommended_prompts"]
            )
    except ValueError as exc:
        raise SettingsError(str(exc)) from exc
    for key, value in composer_values.items():
        setattr(stage, key, value)
    persist_runtime_overrides(config)
    return stage_snapshot(config)


def apply_stage_background(config, background_id: str) -> Dict[str, Any]:
    """Switch the shared scene without rebuilding an avatar or WebRTC session."""
    from src.scene.service import SceneError, scene_service

    stage = getattr(config, "stage", None)
    if stage is None:
        raise SettingsError("當前配置不支援舞台背景", status=400)
    selected = str(background_id or "").strip()
    previous = str(getattr(stage, "background_id", "") or "")
    scene_options = {"preview_only": True} if presentation_mode(config) == "prerecorded" else {}
    try:
        result = scene_service.select(selected, **scene_options)
    except SceneError as exc:
        raise SettingsError(str(exc), status=400) from exc
    stage.background_id = selected
    try:
        persist_runtime_overrides(config)
    except Exception:
        stage.background_id = previous
        scene_service.select(previous, **scene_options)
        raise
    return result


async def fetch_ollama_models(base_url: str) -> Dict[str, Any]:
    import aiohttp

    native = ollama_native_url(base_url)
    timeout = aiohttp.ClientTimeout(total=5)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            models = await _fetch_ollama_tags(session, native)
            if models is None:
                models = await _fetch_openai_models(session, base_url)
            if models is None:
                return {
                    "reachable": False,
                    "models": [],
                    "error": f"無法連線 Ollama（{native}）",
                }
            return {"reachable": True, "models": models, "error": ""}
    except Exception as exc:
        logger.warning(f"列出 Ollama 模型失敗: {exc}")
        return {
            "reachable": False,
            "models": [],
            "error": f"無法連線 Ollama（{native}）",
        }


async def _fetch_ollama_tags(session, native_url: str):
    try:
        async with session.get(f"{native_url}/api/tags") as resp:
            if resp.status != 200:
                return None
            payload = await resp.json()
    except Exception:
        return None

    items = []
    for item in payload.get("models") or []:
        name = item.get("name") or item.get("model")
        if not name or _is_embedding_model(name, (item.get("details") or {}).get("family")):
            continue
        details = item.get("details") or {}
        items.append(
            {
                "name": name,
                "size": item.get("size"),
                "size_label": format_bytes(item.get("size")),
                "family": details.get("family") or "",
                "parameter_size": details.get("parameter_size") or "",
            }
        )
    items.sort(key=lambda m: m["name"].lower())
    return items


def _build_cloud_model_entries(
    recommended: tuple[str, ...] | list[str],
    remote: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for name in recommended:
        clean = str(name or "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        items.append(
            {
                "name": clean,
                "size": None,
                "size_label": "推薦",
                "family": "",
                "parameter_size": "",
                "recommended": True,
            }
        )
    for item in remote or []:
        clean = str(item.get("name") or "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        items.append({**item, "recommended": False})
    return items


async def _fetch_openai_models(
    session,
    base_url: str,
    *,
    api_key: str = "",
    append_v1: bool = True,
    strip_models_prefix: bool = False,
):
    url = normalize_base_url(base_url)
    if append_v1 and not url.endswith("/v1"):
        url = f"{url}/v1"
    headers = {}
    if api_key and api_key.strip().lower() not in PLACEHOLDER_API_KEYS:
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    try:
        async with session.get(f"{url}/models", headers=headers or None) as resp:
            if resp.status != 200:
                return None
            payload = await resp.json()
    except Exception:
        return None

    items = []
    for item in payload.get("data") or []:
        name = item.get("id")
        if strip_models_prefix and isinstance(name, str) and name.startswith("models/"):
            name = name[len("models/"):]
        if name and not _is_embedding_model(name, ""):
            items.append(
                {
                    "name": name,
                    "size": None,
                    "size_label": "",
                    "family": "",
                    "parameter_size": "",
                }
            )
    items.sort(key=lambda m: m["name"].lower())
    return items


async def _probe_openai_models_catalog(
    base_url: str,
    *,
    api_key: str = "",
    strip_models_prefix: bool = False,
) -> tuple[list[dict[str, Any]] | None, str]:
    import aiohttp

    url = normalize_base_url(base_url)
    if not url:
        return None, "請先輸入端點的 Base URL"
    headers = {}
    if api_key and api_key.strip().lower() not in PLACEHOLDER_API_KEYS:
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{url}/models", headers=headers or None) as resp:
                if resp.status in {401, 403}:
                    return None, "API 金鑰無效或權限不足，請檢查伺服器端 config/llm.env"
                if resp.status == 429:
                    return None, "請求頻率或免費額度已達上限（429），暫改顯示推薦模型清單"
                if resp.status == 404:
                    return None, "端點未提供 /models 清單（可直接選擇推薦模型或手動輸入模型 ID 驗證）"
                if resp.status != 200:
                    return None, f"遠端模型清單查詢失敗（HTTP {resp.status}）"
                payload = await resp.json()
    except Exception:
        return None, "無法連線取得遠端模型清單，請檢查網路或手動輸入模型 ID"

    items = []
    for item in payload.get("data") or []:
        name = item.get("id")
        if strip_models_prefix and isinstance(name, str) and name.startswith("models/"):
            name = name[len("models/"):]
        if name and not _is_embedding_model(name, ""):
            items.append(
                {
                    "name": name,
                    "size": None,
                    "size_label": "",
                    "family": "",
                    "parameter_size": "",
                }
            )
    items.sort(key=lambda m: m["name"].lower())
    return items, ""


def probe_openai_model(base_url: str, api_key: str, model: str, *, label: str = "雲端 LLM") -> None:
    """Verify cloud/OpenAI-compatible credentials, endpoint, and model ID with a tiny request."""
    from openai import OpenAI, OpenAIError

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=15.0, max_retries=0)
    try:
        client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "OK"}],
            max_tokens=8,
            stream=False,
        )
    except OpenAIError as exc:
        _code, http_status, message = classify_openai_error(exc, label=label)
        raise SettingsError(message, status=http_status) from exc
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()


def apply_llm_model(
    config,
    model: str,
    provider: str = "",
    system_prompt: Optional[str] = None,
    response_max_chars: Optional[int] = None,
    reply_mode: Optional[str] = None,
    board_max_items: Optional[int] = None,
    assistant_profile: Optional[Dict[str, Any]] = None,
    semantic_wait_seconds: Optional[float] = None,
    base_url: Optional[str] = None,
    cloud_preset: Optional[str] = None,
) -> Dict[str, Any]:
    model = (model or "").strip()
    if not model:
        raise SettingsError("請選擇或輸入一個對話模型")
    provider = (provider or resolve_provider(config)).strip().lower()
    if provider not in {"ollama", "llamacpp", "openai"}:
        raise SettingsError("不支援的對話後端，請選擇 Ollama、llama.cpp 或雲端 API")
    profile_requested = assistant_profile is not None or system_prompt is not None
    previous_profile = assistant_profile_snapshot(config)
    profile_values = assistant_profile
    if profile_values is None:
        profile_values = {**previous_profile}
        if system_prompt is not None:
            profile_values["system_prompt"] = system_prompt
    next_profile = validate_assistant_profile(profile_values)
    next_system_prompt = next_profile["system_prompt"]
    if not next_system_prompt:
        raise SettingsError("預設 Prompt 不可為空")
    try:
        next_response_max_chars = validate_response_max_chars(
            getattr(config.llm, "response_max_chars", DEFAULT_RESPONSE_MAX_CHARS)
            if response_max_chars is None
            else response_max_chars
        )
    except ValueError as exc:
        raise SettingsError(str(exc)) from exc
    try:
        next_board_max_items = validate_board_max_items(
            getattr(getattr(config.llm, "board", None), "max_items", 8)
            if board_max_items is None
            else board_max_items
        )
    except ValueError as exc:
        raise SettingsError(str(exc)) from exc
    next_max_tokens = response_token_budget(next_response_max_chars)
    next_reply_mode = (
        "streaming" if bool(config.reply_streaming.enabled) else "legacy"
    ) if reply_mode is None else str(reply_mode).strip().lower()
    if next_reply_mode not in {"legacy", "streaming"}:
        raise SettingsError("回覆模式必須是 legacy 或 streaming")
    next_semantic_wait = float(
        getattr(config.reply_streaming, "semantic_wait_seconds", 0.5)
        if semantic_wait_seconds is None
        else semantic_wait_seconds
    )
    if not 0.5 <= next_semantic_wait <= 30.0:
        raise SettingsError("語意等待上限必須介於 0.5 至 30 秒")

    previous = f"{resolve_provider(config)}/{config.llm.model}"
    cloud_meta: Dict[str, Any] = {}
    if provider == "llamacpp":
        host = getattr(config.llm, "llamacpp_host", "127.0.0.1") or "127.0.0.1"
        port = int(getattr(config.llm, "llamacpp_port", 8080) or 8080)
        extra_dir = getattr(config.llm, "llamacpp_dir", "") or ""
        try:
            resolved_base_url = ensure_server(
                model,
                extra_dir=extra_dir,
                host=host,
                port=port,
                ctx=int(getattr(config.llm, "llamacpp_ctx", 8192) or 8192),
                threads=int(getattr(config.llm, "llamacpp_threads", 0) or 0),
            )
        except Exception as exc:
            raise SettingsError(f"無法啟動 llama.cpp：{exc}", status=500) from exc
        extra_body = {}
        config_api_key = config.llm.api_key or "llamacpp"
        runtime_api_key = config_api_key
    elif provider == "openai":
        preset_id = (cloud_preset or "").strip().lower()
        preset = get_cloud_preset(preset_id) if preset_id else None
        if preset_id and preset is None:
            raise SettingsError(f"不支援的雲端預設供應商：{cloud_preset}")
        candidate_url = (base_url or "").strip()
        if not candidate_url and preset is not None and preset.base_url:
            candidate_url = preset.base_url
        if not candidate_url and not preset_id:
            candidate_url = str(getattr(config.llm, "base_url", "") or "").strip()
        try:
            resolved_base_url = validate_openai_base_url(candidate_url)
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc
        resolved_preset_id = preset.id if preset is not None else match_cloud_preset(resolved_base_url)
        effective_preset = get_cloud_preset(resolved_preset_id) or get_cloud_preset("custom")
        key_status = resolve_cloud_key_status(
            preset_id=resolved_preset_id,
            base_url=resolved_base_url,
            config_api_key=str(getattr(config.llm, "api_key", "") or ""),
        )
        if key_status["error"]:
            raise SettingsError(key_status["error"])
        if effective_preset.requires_api_key and not key_status["configured"]:
            env_var = key_status["expected_env_var"]
            raise SettingsError(
                f"尚未設定 {effective_preset.label} API 金鑰，請在伺服器端 config/llm.env 或環境變數設定 {env_var}",
                extra={"missing_env_var": env_var},
            )
        runtime_api_key = key_status["api_key"] or resolve_llm_api_key(
            config, preset_id=resolved_preset_id, base_url=resolved_base_url
        )
        probe_openai_model(
            resolved_base_url,
            runtime_api_key,
            model,
            label=effective_preset.label,
        )
        extra_body = {}
        # Never retain cloud secrets on config or in runtime_overrides.yaml when backed by server env/file.
        config_api_key = "" if key_status["source"] != "伺服器主設定" else str(getattr(config.llm, "api_key", "") or "")
        cloud_meta = {
            "cloud_preset": resolved_preset_id,
            "key_configured": bool(key_status["configured"]),
            "expected_env_var": key_status["expected_env_var"],
            "key_source": key_status["source"],
        }
    else:
        resolved_base_url = config.llm.base_url
        if "11434" not in (resolved_base_url or ""):
            resolved_base_url = "http://localhost:11434/v1"
        existing_extra = dict(getattr(config.llm, "extra_body", None) or {})
        options = dict(existing_extra.get("options") or {})
        options.update(
            {
                "num_predict": next_max_tokens,
                "num_ctx": options.get("num_ctx", 2048),
                "temperature": options.get("temperature", 0.6),
            }
        )
        extra_body = {
            "reasoning_effort": "none",
            "think": False,
            "keep_alive": -1,
            **existing_extra,
            "options": options,
        }
        config_api_key = config.llm.api_key or "ollama"
        runtime_api_key = config_api_key

    with _RULES_LOCK:
        if not profile_requested:
            next_profile = assistant_profile_snapshot(config)
            next_system_prompt = next_profile["system_prompt"]
        config.llm.provider = provider
        config.llm.model = model
        config.llm.base_url = resolved_base_url
        config.llm.api_key = config_api_key
        config.llm.max_tokens = next_max_tokens
        config.llm.response_max_chars = next_response_max_chars
        config.llm.board.max_items = next_board_max_items
        if profile_requested:
            from src.config.schema import AssistantProfileConfig
            config.llm.assistant_profile = AssistantProfileConfig(**next_profile)
        # Model loading may have overlapped a behavior save. Model-only requests
        # always use the latest published profile instead of an earlier snapshot.
        profile_changed = profile_requested and previous_profile != next_profile
        config.llm.extra_body = extra_body
        config.reply_streaming.enabled = next_reply_mode == "streaming"
        config.reply_streaming.semantic_wait_seconds = next_semantic_wait
        switch_llm_endpoint(
            model=model,
            base_url=resolved_base_url,
            extra_body=extra_body,
            api_key=runtime_api_key,
            max_tokens=next_max_tokens,
            response_max_chars=next_response_max_chars,
            system_prompt=next_system_prompt,
            reset_history=profile_changed,
        )
        persist_runtime_overrides(config)
    logger.info(f"LLM 已切換: {previous} -> {provider}/{model} @ {resolved_base_url}")
    return {
        "model": model,
        "provider": provider,
        "base_url": resolved_base_url,
        **cloud_meta,
        "system_prompt": next_system_prompt,
        "assistant_profile": next_profile,
        "history_reset": profile_changed,
        "response_max_chars": next_response_max_chars,
        "board_max_items": next_board_max_items,
        "reply_mode": next_reply_mode,
        "semantic_wait_seconds": next_semantic_wait,
    }


async def fetch_llm_catalog(
    config,
    *,
    cloud_preset: str = "",
    cloud_base_url: str = "",
) -> Dict[str, Any]:
    extra_dir = getattr(config.llm, "llamacpp_dir", "") or ""
    host = getattr(config.llm, "llamacpp_host", "127.0.0.1") or "127.0.0.1"
    port = int(getattr(config.llm, "llamacpp_port", 8080) or 8080)
    ggufs = list_gguf_models(extra_dir)
    llama_status = server_status(host, port)
    binary = find_llama_server()
    ollama = await fetch_ollama_models(
        config.llm.base_url if "11434" in (config.llm.base_url or "") else "http://localhost:11434/v1"
    )

    current_provider = resolve_provider(config)
    cfg_base_url = str(getattr(config.llm, "base_url", "") or "")
    cfg_api_key = str(getattr(config.llm, "api_key", "") or "")
    presets_payload = []
    for preset in CLOUD_PRESETS:
        preset_url = cloud_base_url.strip() if preset.id == "custom" and cloud_base_url.strip() else preset.base_url
        key_status = resolve_cloud_key_status(
            preset_id=preset.id,
            base_url=preset_url,
            config_api_key=cfg_api_key if current_provider == "openai" and match_cloud_preset(cfg_base_url) == preset.id else "",
        )
        presets_payload.append(preset.to_public_dict(key_status=key_status))

    selected_preset_id = (cloud_preset or "").strip().lower()
    if not selected_preset_id:
        if current_provider == "openai":
            selected_preset_id = match_cloud_preset(cfg_base_url)
        else:
            selected_preset_id = "gemini"
    selected_preset = get_cloud_preset(selected_preset_id) or get_cloud_preset("custom")
    effective_cloud_url = (cloud_base_url or "").strip()
    if not effective_cloud_url:
        if selected_preset.id == "custom":
            effective_cloud_url = cfg_base_url if current_provider == "openai" and match_cloud_preset(cfg_base_url) == "custom" else ""
        else:
            effective_cloud_url = selected_preset.base_url
    active_key_status = resolve_cloud_key_status(
        preset_id=selected_preset.id,
        base_url=effective_cloud_url,
        config_api_key=cfg_api_key if current_provider == "openai" else "",
    )

    cloud_reachable = False
    cloud_error = active_key_status["error"]
    remote_models: list[dict[str, Any]] | None = None
    if not cloud_error:
        if selected_preset.requires_api_key and not active_key_status["configured"]:
            cloud_error = (
                f"尚未設定 {selected_preset.label} API 金鑰，請在伺服器端 config/llm.env 設定 {active_key_status['expected_env_var']}"
            )
        elif effective_cloud_url:
            remote_models, probe_error = await _probe_openai_models_catalog(
                effective_cloud_url,
                api_key=active_key_status["api_key"],
                strip_models_prefix=(selected_preset.id == "gemini"),
            )
            if remote_models is not None:
                cloud_reachable = True
            else:
                cloud_error = probe_error
        else:
            cloud_error = "請先選擇雲端預設供應商或輸入自訂 Base URL"

    cloud_models = _build_cloud_model_entries(selected_preset.recommended_models, remote_models)

    return {
        "current": {
            "provider": current_provider,
            "model": config.llm.model,
            "base_url": config.llm.base_url,
            "cloud_preset": match_cloud_preset(cfg_base_url) if current_provider == "openai" else selected_preset.id,
        },
        "providers": {
            "ollama": {
                "id": "ollama",
                "label": "Ollama",
                "reachable": ollama.get("reachable", False),
                "error": ollama.get("error", ""),
                "models": ollama.get("models") or [],
                "base_url": "http://localhost:11434/v1",
            },
            "llamacpp": {
                "id": "llamacpp",
                "label": "llama.cpp",
                "reachable": bool(binary) or bool(ggufs),
                "error": "" if (binary or ggufs) else "找不到 llama-server 或 GGUF 模型",
                "models": ggufs,
                "base_url": openai_base_url(host, port),
                "server_running": llama_status["running"],
                "binary": llama_status["binary"],
            },
            "openai": {
                "id": "openai",
                "label": "雲端 API (OpenAI 相容)",
                "reachable": cloud_reachable,
                "error": cloud_error,
                "models": cloud_models,
                "base_url": effective_cloud_url,
                "preset": selected_preset.id,
                "key_configured": bool(active_key_status["configured"]),
                "expected_env_var": active_key_status["expected_env_var"],
                "key_source": active_key_status["source"],
                "presets": presets_payload,
            },
        },
    }


def apply_avatar(config, engine: str, avatar_id: str, *, session_count: int) -> Dict[str, Any]:
    engine = (engine or "").strip().lower()
    avatar_id = (avatar_id or "").strip()

    if engine not in ENGINE_META:
        raise SettingsError(f"不支援的數字人引擎: {engine}")
    if not is_safe_avatar_id(avatar_id):
        raise SettingsError("無效的角色 ID")

    characters = list_avatar_characters()
    engines = {item["id"]: item for item in list_engines(characters)}
    engine_info = engines[engine]
    from src.avatars.presentation import mode
    if not engine_info["available"] and mode(config, avatar_id) != "prerecorded":
        raise SettingsError(engine_info["message"] or f"{engine} 當前不可用")

    match = next((item for item in characters if item["id"] == avatar_id), None)
    if match is None:
        raise SettingsError(f"找不到角色: {avatar_id}")
    if match["type"] != engine:
        raise SettingsError(f"角色 {avatar_id} 屬於 {match['type']}，與所選引擎不一致")

    from src.server.state import state as server_state

    already_selected = config.model.type == engine and config.model.avatar_id == avatar_id
    if already_selected and getattr(server_state, "model_ready", False):
        return {
            "type": engine,
            "avatar_id": avatar_id,
            "reloaded": False,
            "type_changed": False,
        }

    if session_count > 0:
        raise SettingsError(
            "請先斷開當前連線，再切換數字人",
            status=409,
            extra={"sessions": session_count, "need_disconnect": True},
        )

    if not _SWITCH_LOCK.acquire(blocking=False):
        raise SettingsError("正在切換數字人，請稍候", status=409)

    try:
        return _reload_avatar(config, engine, avatar_id)
    finally:
        _SWITCH_LOCK.release()


def apply_mouth_quality(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and persist mouth paste-back / character-build quality settings."""
    try:
        quality = apply_quality_to_model(config.model, params or {})
    except QualityError as exc:
        raise SettingsError(str(exc)) from exc
    persist_runtime_overrides(config)
    return quality


def _reload_avatar(config, engine: str, avatar_id: str) -> Dict[str, Any]:
    from copy import deepcopy

    from src.avatars.factory import load_avatar_data, prepare_avatar_model
    from src.server.state import state

    from src.avatars.presentation import mode
    previous = f"{config.model.type}/{config.model.avatar_id}"
    pending = deepcopy(config)
    apply_engine_paths(pending, engine, avatar_id)
    pending.model.type = engine
    pending.model.avatar_id = avatar_id
    type_changed = config.model.type != engine or state.model is None or mode(pending) == "prerecorded"
    old_settings = deepcopy(config.model)
    from src.scene.service import scene_service
    old_preview_only = scene_service._preview_only
    scene_changed = False

    state.switching = True
    try:
        if type_changed:
            new_model, new_avatar = prepare_avatar_model(pending)
        else:
            new_model, new_avatar = state.model, load_avatar_data(pending)

        scene_options = {"preview_only": True} if mode(pending) == "prerecorded" else {}
        scene_service.select(getattr(pending.stage, "background_id", ""), **scene_options)
        scene_changed = True
        apply_engine_paths(config, engine, avatar_id)
        config.model.type = engine
        config.model.avatar_id = avatar_id
        persist_runtime_overrides(config)

        old_model, old_avatar = state.model, state.avatar
        state.model, state.avatar = new_model, new_avatar
        state.model_ready = new_avatar is not None and (mode(pending) == "prerecorded" or new_model is not None)

        if type_changed and old_model is not new_model:
            del old_model, old_avatar
            _release_gpu_resources(clear_state=False)

        logger.info(f"數字人已切換: {previous} -> {engine}/{avatar_id}")
        return {
            "type": engine,
            "avatar_id": avatar_id,
            "reloaded": True,
            "type_changed": type_changed,
        }
    except SettingsError:
        config.model = old_settings
        if scene_changed:
            scene_service.select(getattr(config.stage, "background_id", ""), preview_only=old_preview_only)
        raise
    except Exception as exc:
        config.model = old_settings
        if scene_changed:
            scene_service.select(getattr(config.stage, "background_id", ""), preview_only=old_preview_only)
        logger.exception("切換數字人失敗")
        raise SettingsError(f"切換數字人失敗: {exc}", status=500) from exc
    finally:
        state.switching = False


def _release_gpu_resources(*, clear_state: bool = True) -> None:
    from src.server.state import state

    if clear_state:
        state.model = None
        state.avatar = None
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


# --------------------------------------------------------------------- VAD

VAD_ENGINE_META = {
    "silero": {
        "label": "Silero VAD",
        "package": "silero-vad",
        "module": "silero_vad",
        "install": 'uv pip install "silero-vad>=5.1"',
        "description": "神經網路，抗噪更好，適合真實麥克風",
    },
}

# 前端可調的 VAD 數值引數與取值範圍
VAD_RANGES = {
    "threshold": (0.1, 0.95),
    "aggressiveness": (0, 3),
    "min_speech_ms": (50, 2000),
    "min_silence_ms": (100, 3000),
    "speech_pad_ms": (0, 1000),
}


def _module_installed(module: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(module) is not None


def list_vad_engines() -> list:
    """The microphone endpoint detector is intentionally Silero-only."""
    return [
        {
            "id": engine_id,
            "label": meta["label"],
            "description": meta.get("description", ""),
            "package": meta["package"],
            "install": meta["install"],
            "available": _module_installed(meta["module"]),
        }
        for engine_id, meta in VAD_ENGINE_META.items()
    ]


def vad_snapshot(config) -> Dict[str, Any]:
    """VAD 當前配置 + 是否真的會生效（瀏覽器識別時服務端拿不到音訊）"""
    vad = getattr(config, "vad", None)
    asr_mode = "server"
    if vad is None:
        return {"supported": False, "engines": list_vad_engines(), "asr_mode": asr_mode}

    return {
        "supported": True,
        "enabled": bool(vad.enabled),
        "type": vad.type,
        "threshold": float(vad.threshold),
        "aggressiveness": int(vad.aggressiveness),
        "min_speech_ms": int(vad.min_speech_ms),
        "min_silence_ms": int(vad.min_silence_ms),
        "speech_pad_ms": int(vad.speech_pad_ms),
        "sample_rate": int(vad.sample_rate),
        "engines": list_vad_engines(),
        "asr_mode": asr_mode,
        # 只有音訊送到後端（服務端識別）時，服務端 VAD 才有音訊可分析
        "effective": bool(vad.enabled),
    }


def _clamp_number(name: str, value, current):
    low, high = VAD_RANGES[name]
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SettingsError(f"{name} 需要是數字")
    number = max(low, min(high, number))
    return number if isinstance(current, float) else int(round(number))


def apply_vad_settings(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """
    應用 Silero VAD 開關、閾值與端點引數，並立即重建、預熱引擎。
    """
    vad = getattr(config, "vad", None)
    if vad is None:
        raise SettingsError("當前配置不支援 VAD，請更新 config.yaml", status=400)

    requested_type = str(params.get("type", "silero") or "silero").strip().lower()
    if requested_type != "silero":
        raise SettingsError("VAD 固定使用 Silero；WebRTC 只負責音訊傳輸")
    engine_type = "silero"

    enabled = bool(params.get("enabled", vad.enabled))
    if enabled and not _module_installed(VAD_ENGINE_META[engine_type]["module"]):
        meta = VAD_ENGINE_META[engine_type]
        raise SettingsError(
            f"{meta['label']} 依賴未安裝，請先執行：{meta['install']}",
            extra={"missing_package": meta["package"]},
        )

    previous = f"{vad.type}({'on' if vad.enabled else 'off'})"

    vad.type = engine_type
    vad.enabled = enabled
    for name in VAD_RANGES:
        if name in params and params[name] is not None:
            setattr(vad, name, _clamp_number(name, params[name], getattr(vad, name)))
    config.asr.mode = "server"

    # 引擎引數變了就重建單例；順手預熱，避免第一次識別時才報缺依賴
    warmup_error = ""
    from src.vad import get_vad_engine_from_config, release_vad_engine

    release_vad_engine()
    if enabled:
        try:
            get_vad_engine_from_config(vad, config=config).ensure_ready()
        except Exception as exc:
            warmup_error = str(exc)
            logger.warning(f"[VAD] 預熱 {engine_type} 失敗: {exc}")

    persist_runtime_overrides(config)
    logger.info(f"VAD 已更新: {previous} -> {vad.type}({'on' if vad.enabled else 'off'})")

    snapshot = vad_snapshot(config)
    snapshot["warmup_error"] = warmup_error
    return snapshot


# --------------------------------------------------------------------- STT / TTS

STT_ENGINE_META = {
    "whisper": {
        "label": "faster-whisper",
        "module": "faster_whisper",
        "install": 'uv pip install "faster-whisper>=1.1"',
        "description": "CTranslate2 Whisper，GPU FP16 / CPU INT8",
    },
    "funasr": {
        "label": "FunASR",
        "module": "funasr",
        "install": "uv sync --extra funasr",
        "description": "paraformer-zh，中文優先",
    },
}
STT_OUTPUT_SCRIPTS = ("traditional-tw", "simplified")

TTS_ENGINE_META = {
    "edgetts": {
        "label": "Edge TTS",
        "module": "edge_tts",
        "description": "免金鑰雲端語音；預設繁體中文女聲",
        "setup": "",
    },
    "googletts": {
        "label": "Google Cloud TTS",
        "module": "cryptography",
        "description": "Google Cloud 雙語雲端語音（cmn-TW / en-US）；含額度護欄",
        "setup": "在伺服器端設定 config/google_tts.env 或環境變數 NOVA_GOOGLE_TTS_CREDENTIALS",
    },
}

STT_MODEL_SIZES = ("tiny", "base", "small", "medium", "large-v3", "turbo")
STT_MODELS_BY_ENGINE = {
    "whisper": STT_MODEL_SIZES,
    "funasr": ("paraformer-zh",),
}
STT_LANGUAGES = ("zh", "en", "auto")
STT_DEVICES = ("auto", "cpu", "cuda")
EDGE_TTS_ZH_TW_VOICES = (
    {"id": "zh-TW-HsiaoChenNeural", "name": "HsiaoChen", "label": "曉臻 HsiaoChen（女聲）", "gender": "female", "locale": "zh-TW"},
    {"id": "zh-TW-HsiaoYuNeural", "name": "HsiaoYu", "label": "曉雨 HsiaoYu（女聲）", "gender": "female", "locale": "zh-TW"},
    {"id": "zh-TW-YunJheNeural", "name": "YunJhe", "label": "雲哲 YunJhe（男聲）", "gender": "male", "locale": "zh-TW"},
)
EDGE_TTS_EN_US_VOICES = (
    {"id": "en-US-JennyNeural", "name": "Jenny", "label": "Jenny（美式女聲）", "gender": "female", "locale": "en-US"},
    {"id": "en-US-AriaNeural", "name": "Aria", "label": "Aria（美式女聲）", "gender": "female", "locale": "en-US"},
    {"id": "en-US-GuyNeural", "name": "Guy", "label": "Guy（美式男聲）", "gender": "male", "locale": "en-US"},
)
EDGE_TTS_VOICES = EDGE_TTS_ZH_TW_VOICES + EDGE_TTS_EN_US_VOICES
EDGE_TTS_ZH_TW_VOICE_IDS = frozenset(
    voice["id"] for voice in EDGE_TTS_ZH_TW_VOICES
)
EDGE_TTS_EN_US_VOICE_IDS = frozenset(
    voice["id"] for voice in EDGE_TTS_EN_US_VOICES
)
EDGE_TTS_VOICE_IDS = EDGE_TTS_ZH_TW_VOICE_IDS | EDGE_TTS_EN_US_VOICE_IDS


def _engine_available(item: Dict[str, str]) -> bool:
    return _module_installed(item["module"])


def _google_credentials_hint(cred_status: Dict[str, Any]) -> str:
    if cred_status.get("ready"):
        return f"已就緒（來源：{cred_status.get('source') or '伺服器端憑證'}）"
    if cred_status.get("configured"):
        source = cred_status.get("source") or "config/google_tts.env"
        msg = cred_status.get("message") or "請檢查 Service Account JSON"
        return f"憑證設定異常（來源：{source}）：{msg}"
    return (
        "請在伺服器端設定 config/google_tts.env（參考 config/google_tts.env.example）"
        "或設定 NOVA_GOOGLE_TTS_CREDENTIALS / GOOGLE_APPLICATION_CREDENTIALS 指向 Service Account JSON"
    )


def _catalog(meta: Dict[str, Dict[str, str]]) -> list:
    items = []
    for engine_id, item in meta.items():
        deps_ready = _engine_available(item)
        available = deps_ready
        message = "" if deps_ready else f"缺少依賴：{item['module']}"
        entry: Dict[str, Any] = {
            "id": engine_id,
            "label": item["label"],
            "description": item.get("description", ""),
            "setup": item.get("setup", ""),
            "available": available,
            "message": message,
            "install": item.get("install", ""),
        }
        if engine_id == "googletts":
            cred = google_auth.credentials_status()
            cred_ready = bool(cred.get("ready"))
            entry["credentials_ready"] = cred_ready
            entry["available"] = deps_ready and cred_ready
            if deps_ready and not cred_ready:
                entry["message"] = _google_credentials_hint(cred)
        items.append(entry)
    return items


def _resolve_google_voice_default(raw_voice: object, ref_file: str, *, locale: str) -> str:
    prefix = "en-US-" if locale == "en-US" else "cmn-TW-"
    fallback = DEFAULT_VOICE_EN_US if locale == "en-US" else DEFAULT_VOICE_ZH_TW
    candidate = str(raw_voice or "").strip()
    if _is_usable_google_voice(candidate) and candidate.startswith(prefix):
        return candidate
    if _is_usable_google_voice(ref_file) and ref_file.startswith(prefix):
        return ref_file
    return fallback


def speech_snapshot(config) -> Dict[str, Any]:
    asr = config.asr
    tts = config.tts
    conv = getattr(config, "conversation", None)
    tts_type = str(getattr(tts, "type", "edgetts") or "edgetts").strip().lower()
    if tts_type == "googletts":
        voice_zh_tw = _resolve_google_voice_default(
            getattr(conv, "voice_zh_tw", None),
            str(getattr(tts, "ref_file", "") or "").strip(),
            locale="zh-TW",
        )
        voice_en_us = _resolve_google_voice_default(
            getattr(conv, "voice_en_us", None),
            str(getattr(tts, "ref_file", "") or "").strip(),
            locale="en-US",
        )
    else:
        voice_zh_tw = getattr(conv, "voice_zh_tw", None) or (
            tts.ref_file if tts.ref_file in EDGE_TTS_ZH_TW_VOICE_IDS else "zh-TW-HsiaoChenNeural"
        )
        voice_en_us = getattr(conv, "voice_en_us", None) or (
            tts.ref_file if tts.ref_file in EDGE_TTS_EN_US_VOICE_IDS else "en-US-JennyNeural"
        )
    cred_status = google_auth.credentials_status()
    quota_snap = (
        google_quota.sync_from_cloud(force=True)
        if cred_status.get("ready")
        else google_quota.quota_snapshot()
    )
    google_voices = list_google_voices(refresh=False)
    raw_speaking_rate = getattr(tts, "speaking_rate", 1.0)
    speaking_rate = float(1.0 if raw_speaking_rate is None else raw_speaking_rate)
    return {
        "stt": {
            "type": asr.type,
            "model_size": asr.model_size,
            "language": asr.language,
            "output_script": getattr(asr, "output_script", "traditional-tw"),
            "device": asr.device,
            "mode": "server",
            "local_model_ready": local_funasr_model_ready(),
            "engines": _catalog(STT_ENGINE_META),
            "model_sizes": list(STT_MODEL_SIZES),
            "models_by_engine": {
                key: list(values) for key, values in STT_MODELS_BY_ENGINE.items()
            },
            "languages": list(STT_LANGUAGES),
            "devices": list(STT_DEVICES),
        },
        "tts": {
            "type": tts.type,
            "mode": getattr(tts, "mode", "auto"),
            "ref_file": tts.ref_file,
            "voice_zh_tw": voice_zh_tw,
            "voice_en_us": voice_en_us,
            "ref_text": tts.ref_text or "",
            "tts_server": tts.tts_server,
            "model": tts.model,
            "language": tts.language,
            "speaker": tts.speaker,
            "instruct": tts.instruct,
            "device": tts.device,
            "speaking_rate": speaking_rate,
            "engines": _catalog(TTS_ENGINE_META),
            "models": [],
            "models_by_engine": {
                "edgetts": [],
                "googletts": [],
            },
            "languages": [],
            "speakers": [],
            "edge_voices": [dict(voice) for voice in EDGE_TTS_VOICES],
            "edge_voices_zh_tw": [dict(voice) for voice in EDGE_TTS_ZH_TW_VOICES],
            "edge_voices_en_us": [dict(voice) for voice in EDGE_TTS_EN_US_VOICES],
            "google_credentials_ready": bool(cred_status.get("ready", False)),
            "google_credentials_hint": _google_credentials_hint(cred_status),
            "google_credentials": cred_status,
            "google_voices_zh_tw": google_voices["zh-TW"],
            "google_voices_en_us": google_voices["en-US"],
            "google_voices_source": google_voices["source"],
            "google_quota": quota_snap,
            "devices": list(STT_DEVICES),
        },
    }


def _require_no_sessions(session_count: int) -> None:
    if session_count:
        raise SettingsError(
            "請先斷開當前連線，再套用語音引擎",
            status=409,
            extra={"sessions": session_count, "need_disconnect": True},
        )


def apply_stt_settings(config, params: Dict[str, Any], *, session_count: int) -> Dict[str, Any]:
    """Validate and prewarm a keyless STT engine before committing it."""
    from copy import deepcopy

    _require_no_sessions(session_count)
    engine = str(params.get("type", config.asr.type)).strip().lower()
    model_size = str(params.get("model_size", config.asr.model_size)).strip()
    language = str(params.get("language", config.asr.language)).strip().lower()
    output_script = str(
        params.get(
            "output_script",
            getattr(config.asr, "output_script", "traditional-tw"),
        )
    ).strip().lower()
    device = str(params.get("device", config.asr.device)).strip().lower()
    if engine not in STT_ENGINE_META:
        raise SettingsError(f"不支援的 STT 引擎: {engine}")
    if not _engine_available(STT_ENGINE_META[engine]):
        raise SettingsError(
            f"{STT_ENGINE_META[engine]['label']} 依賴未安裝",
            extra={"missing_package": STT_ENGINE_META[engine]["module"]},
        )
    if engine == "whisper" and model_size not in STT_MODEL_SIZES:
        raise SettingsError(f"不支援的 faster-whisper 模型: {model_size}")
    if language not in STT_LANGUAGES:
        raise SettingsError(f"不支援的識別語言: {language}")
    if output_script not in STT_OUTPUT_SCRIPTS:
        raise SettingsError(f"不支援的 FunASR 輸出文字: {output_script}")
    if device not in STT_DEVICES:
        raise SettingsError(f"不支援的運算裝置: {device}")

    pending = deepcopy(config)
    pending.asr.mode = "server"
    pending.asr.type = engine
    pending.asr.model_size = model_size
    pending.asr.language = language
    pending.asr.output_script = output_script
    pending.asr.device = device
    candidate = create_asr_engine(engine, config=pending, model_size=model_size)
    candidate.set_language(language)
    try:
        candidate.ensure_ready()
    except Exception as exc:
        raise SettingsError(f"STT 預熱失敗: {exc}", status=500) from exc

    config.asr.mode = "server"
    config.asr.type = engine
    config.asr.model_size = model_size
    config.asr.language = language
    config.asr.output_script = output_script
    config.asr.device = device
    candidate.config = config
    activate_asr_engine(
        candidate,
        asr_type=engine,
        model_size=model_size,
        config=config,
    )
    persist_runtime_overrides(config)
    return speech_snapshot(config)["stt"]


def _parse_google_speaking_rate(raw_value: object) -> float:
    if raw_value is None:
        return 1.0
    if isinstance(raw_value, bool):
        raise SettingsError("Google Cloud TTS 語速倍率須為數字")
    try:
        rate = float(raw_value)
    except (TypeError, ValueError) as exc:
        raise SettingsError("Google Cloud TTS 語速倍率須為數字") from exc
    if not math.isfinite(rate) or not (MIN_SPEAKING_RATE <= rate <= MAX_SPEAKING_RATE):
        raise SettingsError(
            f"Google Cloud TTS speaking_rate 須介於 {MIN_SPEAKING_RATE} 與 {MAX_SPEAKING_RATE} 之間"
        )
    return rate


def _validate_google_voice_choice(
    voice: str,
    *,
    locale: str,
    catalog: Dict[str, Any],
    quota_snap: Dict[str, Any],
) -> None:
    prefix = "en-US-" if locale == "en-US" else "cmn-TW-"
    locale_label = "美式英語" if locale == "en-US" else "台灣華語"
    if not _is_usable_google_voice(voice) or not voice.startswith(prefix):
        raise SettingsError(f"請選擇可用的 Google Cloud TTS {locale_label}聲線（{prefix}*）")
    known_ids = {item["id"] for item in catalog.get(locale, ())}
    tier = classify_voice_tier(voice)
    if voice not in known_ids and (
        catalog.get("source") == "api" or tier not in google_quota.TIER_FREE_LIMITS
    ):
        raise SettingsError(f"無法辨識的 Google Cloud TTS {locale_label}聲線：{voice}")
    tier_info = (quota_snap.get("tiers") or {}).get(tier) or {}
    if tier_info.get("blocked"):
        raise SettingsError(
            f"Google Cloud TTS 聲線階級（{tier}）目前受額度鎖定或已達上限，請切換其他階級聲線或於額度設定調整",
            status=429,
            extra={"reason": "google_tts_quota_exceeded", "tier": tier, "voice": voice},
        )


def _resolve_google_tts_settings(
    config,
    params: Dict[str, Any],
    *,
    ref_file: str,
) -> tuple[str, str, str, str, float]:
    cred = google_auth.credentials_status()
    if not cred.get("ready"):
        raise SettingsError(
            f"Google Cloud TTS 憑證尚未就緒：{_google_credentials_hint(cred)}",
            status=400,
            extra={"reason": "google_credentials_not_ready"},
        )
    speaking_rate = _parse_google_speaking_rate(
        params.get("speaking_rate", getattr(config.tts, "speaking_rate", 1.0))
    )
    catalog = list_google_voices(refresh=False)
    quota_snap = google_quota.sync_from_cloud(force=True)
    conv = getattr(config, "conversation", None)
    locale = str(getattr(conv, "locale", "zh-TW") or "zh-TW").strip()
    prev_zh = _resolve_google_voice_default(getattr(conv, "voice_zh_tw", None), "", locale="zh-TW")
    prev_en = _resolve_google_voice_default(getattr(conv, "voice_en_us", None), "", locale="en-US")
    has_dual_voices = "voice_zh_tw" in params or "voice_en_us" in params

    if has_dual_voices:
        if "voice_zh_tw" in params:
            voice_zh_tw = str(params.get("voice_zh_tw") or "").strip()
            _validate_google_voice_choice(
                voice_zh_tw, locale="zh-TW", catalog=catalog, quota_snap=quota_snap
            )
        else:
            voice_zh_tw = (
                ref_file
                if _is_usable_google_voice(ref_file) and ref_file.startswith("cmn-TW-")
                else prev_zh
            )
        if "voice_en_us" in params:
            voice_en_us = str(params.get("voice_en_us") or "").strip()
            _validate_google_voice_choice(
                voice_en_us, locale="en-US", catalog=catalog, quota_snap=quota_snap
            )
        else:
            voice_en_us = prev_en
        if voice_en_us != prev_en and voice_zh_tw == prev_zh:
            preview_ref_file = voice_en_us
        elif locale == "en-US" and voice_en_us != prev_en:
            preview_ref_file = voice_en_us
        else:
            preview_ref_file = voice_zh_tw
        preview_locale = "en-US" if preview_ref_file.startswith("en-US-") else "zh-TW"
        _validate_google_voice_choice(
            preview_ref_file, locale=preview_locale, catalog=catalog, quota_snap=quota_snap
        )
        final_ref_file = voice_en_us if locale == "en-US" else voice_zh_tw
        return final_ref_file, preview_ref_file, voice_zh_tw, voice_en_us, speaking_rate

    if "ref_file" in params and ref_file:
        if ref_file.startswith("en-US-"):
            _validate_google_voice_choice(
                ref_file, locale="en-US", catalog=catalog, quota_snap=quota_snap
            )
            voice_en_us = ref_file
            voice_zh_tw = prev_zh
        elif ref_file.startswith("cmn-TW-"):
            _validate_google_voice_choice(
                ref_file, locale="zh-TW", catalog=catalog, quota_snap=quota_snap
            )
            voice_zh_tw = ref_file
            voice_en_us = prev_en
        else:
            raise SettingsError("請選擇可用的 Google Cloud TTS 台灣華語或美式英語聲線")
        return ref_file, ref_file, voice_zh_tw, voice_en_us, speaking_rate

    voice_zh_tw = prev_zh
    voice_en_us = prev_en
    final_ref_file = voice_en_us if locale == "en-US" else voice_zh_tw
    target_locale = "en-US" if final_ref_file.startswith("en-US-") else "zh-TW"
    _validate_google_voice_choice(
        final_ref_file, locale=target_locale, catalog=catalog, quota_snap=quota_snap
    )
    return final_ref_file, final_ref_file, voice_zh_tw, voice_en_us, speaking_rate


def apply_tts_settings(config, params: Dict[str, Any], *, session_count: int) -> Dict[str, Any]:
    """Validate reference/connectivity and synthesize a short preview before commit."""
    _require_no_sessions(session_count)
    engine = str(params.get("type", config.tts.type)).strip().lower()
    if engine not in TTS_ENGINE_META:
        raise SettingsError(f"不支援的 TTS 引擎: {engine}")
    meta = TTS_ENGINE_META[engine]
    if not _engine_available(meta):
        raise SettingsError(
            f"{meta['label']} 依賴未安裝",
            extra={"missing_package": meta["module"]},
        )
    ref_file = str(params.get("ref_file", config.tts.ref_file) or "").strip()
    ref_text = str(params.get("ref_text", config.tts.ref_text) or "").strip()
    tts_server = str(params.get("tts_server", config.tts.tts_server) or "").strip()
    model = str(params.get("model", config.tts.model) or "").strip()
    mode = str(params.get("mode", getattr(config.tts, "mode", "auto")) or "auto").strip().lower()
    language = str(params.get("language", config.tts.language) or "Auto").strip()
    speaker = str(params.get("speaker", config.tts.speaker) or "").strip()
    instruct = str(params.get("instruct", config.tts.instruct) or "").strip()
    device = str(params.get("device", config.tts.device) or "auto").strip().lower()
    raw_speaking_rate = getattr(config.tts, "speaking_rate", 1.0)
    speaking_rate = float(1.0 if raw_speaking_rate is None else raw_speaking_rate)
    conv = getattr(config, "conversation", None)
    has_dual_voices = "voice_zh_tw" in params or "voice_en_us" in params
    voice_zh_tw = str(
        params.get("voice_zh_tw")
        or getattr(conv, "voice_zh_tw", "zh-TW-HsiaoChenNeural")
        or "zh-TW-HsiaoChenNeural"
    ).strip()
    voice_en_us = str(
        params.get("voice_en_us")
        or getattr(conv, "voice_en_us", "en-US-JennyNeural")
        or "en-US-JennyNeural"
    ).strip()
    preview_ref_file = ref_file
    if engine == "edgetts":
        if has_dual_voices:
            if "voice_zh_tw" in params and voice_zh_tw not in EDGE_TTS_ZH_TW_VOICE_IDS:
                raise SettingsError("請選擇可用的 Edge TTS 台灣華語聲線")
            if "voice_en_us" in params and voice_en_us not in EDGE_TTS_EN_US_VOICE_IDS:
                raise SettingsError("請選擇可用的 Edge TTS 美式英語聲線")
            if ref_file in EDGE_TTS_ZH_TW_VOICE_IDS and "voice_zh_tw" not in params:
                voice_zh_tw = ref_file
            prev_en = getattr(conv, "voice_en_us", "en-US-JennyNeural")
            prev_zh = getattr(conv, "voice_zh_tw", "zh-TW-HsiaoChenNeural")
            if voice_en_us != prev_en and voice_zh_tw == prev_zh:
                preview_ref_file = voice_en_us
            else:
                preview_ref_file = voice_zh_tw
            ref_file = (
                voice_en_us
                if getattr(conv, "locale", "zh-TW") == "en-US"
                else voice_zh_tw
            )
        else:
            if ref_file not in EDGE_TTS_VOICE_IDS:
                raise SettingsError("請選擇可用的 Edge TTS 台灣華語聲線或美式英語聲線")
            preview_ref_file = ref_file
            if ref_file in EDGE_TTS_ZH_TW_VOICE_IDS:
                voice_zh_tw = ref_file
            elif ref_file in EDGE_TTS_EN_US_VOICE_IDS:
                voice_en_us = ref_file
    elif engine == "googletts":
        ref_file, preview_ref_file, voice_zh_tw, voice_en_us, speaking_rate = (
            _resolve_google_tts_settings(config, params, ref_file=ref_file)
        )

    preview_audio = _preview_tts(
        config,
        engine=engine,
        ref_file=preview_ref_file if engine in {"edgetts", "googletts"} else ref_file,
        ref_text=ref_text,
        tts_server=tts_server,
        model=model,
        mode=mode,
        language=language,
        speaker=speaker,
        instruct=instruct,
        device=device,
        speaking_rate=speaking_rate,
    )

    config.tts.type = engine
    config.tts.ref_file = ref_file
    config.tts.ref_text = ref_text or None
    config.tts.tts_server = tts_server
    config.tts.model = model
    config.tts.mode = mode
    config.tts.language = language
    config.tts.speaker = speaker
    config.tts.instruct = instruct
    config.tts.device = device
    config.tts.speaking_rate = speaking_rate
    if engine in {"edgetts", "googletts"} and hasattr(config, "conversation"):
        config.conversation.voice_zh_tw = voice_zh_tw
        config.conversation.voice_en_us = voice_en_us
        if not has_dual_voices:
            is_en = (
                ref_file in EDGE_TTS_EN_US_VOICE_IDS
                if engine == "edgetts"
                else ref_file.startswith("en-US-") and "ref_file" in params
            )
            is_zh = (
                ref_file in EDGE_TTS_ZH_TW_VOICE_IDS
                if engine == "edgetts"
                else ref_file.startswith("cmn-TW-") and "ref_file" in params
            )
            if is_en:
                config.conversation.locale = "en-US"
                config.llm.assistant_profile.output_locale = "en-US"
            elif is_zh:
                config.conversation.locale = "zh-TW"
                config.llm.assistant_profile.output_locale = "zh-TW"
    persist_runtime_overrides(config)
    result = speech_snapshot(config)["tts"]
    result["preview_audio"] = preview_audio
    return result


def _preview_tts(
    config,
    *,
    engine: str,
    ref_file: str,
    ref_text: str,
    tts_server: str,
    model: str,
    mode: str,
    language: str,
    speaker: str,
    instruct: str,
    device: str,
    speaking_rate: float = 1.0,
) -> str:
    """Run the real engine against a bounded phrase and return a WAV data URI."""
    pending = deepcopy(config)
    pending.tts.type = engine
    pending.tts.ref_file = ref_file
    pending.tts.ref_text = ref_text or None
    pending.tts.tts_server = tts_server
    pending.tts.model = model
    pending.tts.mode = mode
    pending.tts.language = language
    pending.tts.speaker = speaker
    pending.tts.instruct = instruct
    pending.tts.device = device
    pending.tts.speaking_rate = speaking_rate

    class PreviewSink:
        def __init__(self):
            self.frames = []

        def put_audio_frame(self, audio_chunk, datainfo=None):
            if sum(len(item) for item in self.frames) < 16000 * 5:
                self.frames.append(np.asarray(audio_chunk, dtype=np.float32))

    import numpy as np
    from src.tts.factory import create_tts_engine

    sink = PreviewSink()
    is_english = (
        (engine == "edgetts" and ref_file in EDGE_TTS_EN_US_VOICE_IDS)
        or (engine == "googletts" and ref_file.startswith("en-US-"))
    )
    preview_text = "Voice configuration complete" if is_english else "語音設定完成"
    try:
        candidate = create_tts_engine(engine, pending, sink)
        candidate.txt_to_audio((preview_text, {"preview": True}))
    except GoogleTTSQuotaExceededError as exc:
        raise SettingsError(
            f"Google Cloud TTS 聲線階級（{exc.tier}）額度已達上限或已鎖定，請切換其他階級聲線或於額度設定調整：{exc}",
            status=429,
            extra={"reason": "google_tts_quota_exceeded", "tier": exc.tier, "voice": exc.voice_name},
        ) from exc
    except Exception as exc:
        raise SettingsError(f"TTS 連線或試聽失敗: {exc}", status=502) from exc
    if not sink.frames:
        raise SettingsError("TTS 試聽沒有產生音訊，請檢查服務與參考資料", status=502)
    audio = np.concatenate(sink.frames)[: 16000 * 5]
    wav = BytesIO()
    import soundfile as sf

    sf.write(wav, audio, 16000, format="WAV", subtype="PCM_16")
    return "data:audio/wav;base64," + base64.b64encode(wav.getvalue()).decode("ascii")
