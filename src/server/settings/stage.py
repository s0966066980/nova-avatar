# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Stage layout, caption, board style, welcome message, and background settings."""
from __future__ import annotations

from typing import Any, Dict

from src.config.overrides import (
    MAX_STAGE_RECOMMENDED_PROMPTS,
    MAX_STAGE_RECOMMENDED_PROMPT_CHARS,
    normalize_recommended_prompts,
)
from src.server.settings.common import SettingsError, persist_overrides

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

_STAGE_INT_FIELDS: tuple[tuple[str, str, int, int, int], ...] = (
    ("idle_reset_seconds", "舞台閒置清場時間", DEFAULT_STAGE_IDLE_RESET_SECONDS, MIN_STAGE_IDLE_RESET_SECONDS, MAX_STAGE_IDLE_RESET_SECONDS),
    ("caption_x", "字幕帶左右位置", DEFAULT_CAPTION_X, 0, 100),
    ("caption_y", "字幕帶上下位置", DEFAULT_CAPTION_Y, 0, 100),
    ("caption_width", "字幕帶寬度", DEFAULT_CAPTION_WIDTH, MIN_CAPTION_WIDTH, 100),
    ("board_width", "看板寬度", DEFAULT_BOARD_WIDTH, MIN_BOARD_WIDTH, MAX_BOARD_WIDTH),
    ("board_height", "看板高度", DEFAULT_BOARD_HEIGHT, MIN_BOARD_HEIGHT, MAX_BOARD_HEIGHT),
    ("board_transparency", "看板背景透明度", DEFAULT_BOARD_TRANSPARENCY, 0, 100),
    ("board_x", "看板左右位置", DEFAULT_BOARD_X, 0, 100),
    ("board_y", "看板上下位置", DEFAULT_BOARD_Y, 0, 100),
    ("board_open_x", "展開看板按鈕左右位置", DEFAULT_BOARD_OPEN_X, 0, 100),
    ("board_open_y", "展開看板按鈕上下位置", DEFAULT_BOARD_OPEN_Y, 0, 100),
    ("mic_x", "麥克風左右位置", DEFAULT_MIC_X, 0, 100),
    ("mic_y", "麥克風上下位置", DEFAULT_MIC_Y, 0, 100),
)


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


def validate_stage_caption_max_chars(value) -> int:
    """驗證舞台字幕顯示上限。"""
    return _validate_int_range(
        value,
        field="舞台字幕顯示上限",
        minimum=MIN_STAGE_CAPTION_MAX_CHARS,
        maximum=MAX_STAGE_CAPTION_MAX_CHARS,
    )


def validate_board_max_items(value) -> int:
    """驗證單輪看板可顯示的項目數。"""
    return _validate_int_range(
        value,
        field="看板項目上限",
        minimum=MIN_BOARD_MAX_ITEMS,
        maximum=MAX_BOARD_MAX_ITEMS,
    )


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
    int_values = {
        key: _validate_int_range(getattr(stage, key, default), field=label, minimum=lo, maximum=hi)
        for key, label, default, lo, hi in _STAGE_INT_FIELDS
    }
    return {
        **composer_snapshot(stage),
        "full_reset_seconds": 120,
        "background_id": str(getattr(stage, "background_id", "") or ""),
        "caption_max_chars": validate_stage_caption_max_chars(caption),
        **int_values,
        "board_style": validate_board_style(getattr(stage, "board_style", DEFAULT_BOARD_STYLE)),
        "board_preset": validate_board_preset(getattr(stage, "board_preset", DEFAULT_BOARD_PRESET)),
        "board_preview": bool(getattr(stage, "board_preview", False)),
        "mic_preset": validate_board_preset(getattr(stage, "mic_preset", DEFAULT_MIC_PRESET)),
        "welcome_text": validate_stage_welcome_text(getattr(stage, "welcome_text", "")),
        "welcome_speak": bool(getattr(stage, "welcome_speak", False)),
        "recommended_prompts": validate_stage_recommended_prompts(getattr(stage, "recommended_prompts", [])),
    }


def apply_stage_settings(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """更新並持久化數字人舞台顯示設定。"""
    from src.config.stage_composer import validate as validate_composer

    stage = getattr(config, "stage", None)
    if stage is None:
        raise SettingsError("當前配置不支援舞台設定，請更新 config.yaml", status=400)
    payload = params or {}
    staged: Dict[str, Any] = {}
    try:
        staged.update(validate_composer(payload, stage))
        if "caption_max_chars" in payload:
            staged["caption_max_chars"] = validate_stage_caption_max_chars(payload["caption_max_chars"])
        for key, label, _default, lo, hi in _STAGE_INT_FIELDS:
            if key in payload:
                staged[key] = _validate_int_range(payload[key], field=label, minimum=lo, maximum=hi)
        if "board_style" in payload:
            staged["board_style"] = validate_board_style(payload["board_style"])
        if "board_preset" in payload:
            staged["board_preset"] = validate_board_preset(payload["board_preset"])
        if "board_preview" in payload:
            staged["board_preview"] = bool(payload["board_preview"])
        if "mic_preset" in payload:
            staged["mic_preset"] = validate_board_preset(payload["mic_preset"])
        if "welcome_text" in payload:
            staged["welcome_text"] = validate_stage_welcome_text(payload["welcome_text"])
        if "welcome_speak" in payload:
            if not isinstance(payload["welcome_speak"], bool):
                raise ValueError("進場歡迎語音開關須為布林值")
            staged["welcome_speak"] = payload["welcome_speak"]
        if "recommended_prompts" in payload:
            staged["recommended_prompts"] = validate_stage_recommended_prompts(payload["recommended_prompts"])
    except ValueError as exc:
        raise SettingsError(str(exc)) from exc
    previous = {key: getattr(stage, key) for key in staged}
    for key, value in staged.items():
        setattr(stage, key, value)
    try:
        persist_overrides(config)
    except Exception:
        for key, value in previous.items():
            setattr(stage, key, value)
        raise
    return stage_snapshot(config)


def apply_stage_background(config, background_id: str) -> Dict[str, Any]:
    """Switch the shared scene without rebuilding an avatar or WebRTC session."""
    from src.scene.service import SceneError, scene_service

    stage = getattr(config, "stage", None)
    if stage is None:
        raise SettingsError("當前配置不支援舞台背景", status=400)
    selected = str(background_id or "").strip()
    previous = str(getattr(stage, "background_id", "") or "")
    try:
        result = scene_service.select(selected)
    except SceneError as exc:
        raise SettingsError(str(exc), status=400) from exc
    stage.background_id = selected
    try:
        persist_overrides(config)
    except Exception:
        stage.background_id = previous
        scene_service.select(previous)
        raise
    return result
