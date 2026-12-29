# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Stage layout, caption, board style, welcome message, and background settings."""
from __future__ import annotations

from typing import Any, Dict

from src.config.locale import validate_locale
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
GREETING_MODES = ("scripts", "ai")
DEFAULT_GREETING_MODE = "scripts"
MAX_GREETING_PROMPT_CHARS = 12000
DEFAULT_WELCOME_MIN_CHARS = 20
DEFAULT_WELCOME_MAX_CHARS = 60
MIN_WELCOME_CHARS = 1
MAX_WELCOME_CHARS = 500
DEFAULT_RECOMMENDED_PROMPTS_COUNT = 4
MIN_RECOMMENDED_PROMPTS_COUNT = 1
MAX_RECOMMENDED_PROMPTS_COUNT = MAX_STAGE_RECOMMENDED_PROMPTS
DEFAULT_RECOMMENDED_PROMPTS_MAX_CHARS = 24
MIN_RECOMMENDED_PROMPTS_MAX_CHARS = 6
MAX_RECOMMENDED_PROMPTS_MAX_CHARS = MAX_STAGE_RECOMMENDED_PROMPT_CHARS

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


def validate_greeting_mode(value: Any, *, field: str = "模式") -> str:
    """Validate that a greeting/prompt generation mode is 'scripts' or 'ai'."""
    if not isinstance(value, str):
        raise ValueError(f"{field}須為 scripts 或 ai")
    mode = value.strip()
    if mode not in GREETING_MODES:
        raise ValueError(f"{field}須為 scripts 或 ai")
    return mode


def validate_greeting_prompt(value: Any, *, field: str = "Prompt") -> str:
    """Validate and normalize an AI greeting/recommended-prompts prompt."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field}須為文字")
    text = value.strip()
    if len(text) > MAX_GREETING_PROMPT_CHARS:
        raise ValueError(f"{field}最多 {MAX_GREETING_PROMPT_CHARS} 字")
    return text


def _validate_optional_locale(value: Any) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return validate_locale(value)


def validate_welcome_preview_payload(payload: Any, stage) -> Dict[str, Any]:
    """Validate a draft stage-welcome preview request without mutating ``stage``."""
    if not isinstance(payload, dict):
        raise ValueError("預覽請求格式不正確")
    mode = validate_greeting_mode(
        payload.get("welcome_mode", getattr(stage, "welcome_mode", DEFAULT_GREETING_MODE)),
        field="舞台歡迎詞模式",
    )
    welcome_text = validate_stage_welcome_text(
        payload.get("welcome_text", getattr(stage, "welcome_text", ""))
    )
    welcome_prompt = validate_greeting_prompt(
        payload.get("welcome_prompt", getattr(stage, "welcome_prompt", "")),
        field="舞台歡迎詞 Prompt",
    )
    min_chars = _validate_int_range(
        payload.get("welcome_min_chars", getattr(stage, "welcome_min_chars", DEFAULT_WELCOME_MIN_CHARS)),
        field="歡迎詞最少字數",
        minimum=MIN_WELCOME_CHARS,
        maximum=MAX_WELCOME_CHARS,
    )
    max_chars = _validate_int_range(
        payload.get("welcome_max_chars", getattr(stage, "welcome_max_chars", DEFAULT_WELCOME_MAX_CHARS)),
        field="歡迎詞最多字數",
        minimum=MIN_WELCOME_CHARS,
        maximum=MAX_WELCOME_CHARS,
    )
    if min_chars > max_chars:
        raise ValueError("歡迎詞最少字數不可大於最多字數")
    if mode == "ai" and not welcome_prompt:
        raise ValueError("AI 自動生成舞台歡迎詞時，Prompt 不可為空白")
    return {
        "welcome_mode": mode,
        "welcome_text": welcome_text,
        "welcome_prompt": welcome_prompt,
        "welcome_min_chars": min_chars,
        "welcome_max_chars": max_chars,
        "locale": _validate_optional_locale(payload.get("locale")),
    }


def validate_recommended_prompts_preview_payload(payload: Any, stage) -> Dict[str, Any]:
    """Validate a draft recommended-prompts preview request without mutating ``stage``."""
    if not isinstance(payload, dict):
        raise ValueError("預覽請求格式不正確")
    mode = validate_greeting_mode(
        payload.get(
            "recommended_prompts_mode",
            getattr(stage, "recommended_prompts_mode", DEFAULT_GREETING_MODE),
        ),
        field="訪客推薦提問模式",
    )
    raw_prompts = payload.get("recommended_prompts", getattr(stage, "recommended_prompts", []))
    prompts = validate_stage_recommended_prompts(raw_prompts)
    prompt_text = validate_greeting_prompt(
        payload.get(
            "recommended_prompts_prompt",
            getattr(stage, "recommended_prompts_prompt", ""),
        ),
        field="訪客推薦提問 Prompt",
    )
    count = _validate_int_range(
        payload.get(
            "recommended_prompts_count",
            getattr(stage, "recommended_prompts_count", DEFAULT_RECOMMENDED_PROMPTS_COUNT),
        ),
        field="訪客推薦提問數量",
        minimum=MIN_RECOMMENDED_PROMPTS_COUNT,
        maximum=MAX_RECOMMENDED_PROMPTS_COUNT,
    )
    max_chars = _validate_int_range(
        payload.get(
            "recommended_prompts_max_chars",
            getattr(stage, "recommended_prompts_max_chars", DEFAULT_RECOMMENDED_PROMPTS_MAX_CHARS),
        ),
        field="訪客推薦提問單題字數上限",
        minimum=MIN_RECOMMENDED_PROMPTS_MAX_CHARS,
        maximum=MAX_RECOMMENDED_PROMPTS_MAX_CHARS,
    )
    use_kb = payload.get(
        "recommended_prompts_use_kb",
        getattr(stage, "recommended_prompts_use_kb", True),
    )
    if not isinstance(use_kb, bool):
        raise ValueError("推薦提問參考知識庫開關須為布林值")
    if mode == "ai" and not prompt_text:
        raise ValueError("AI 自動生成訪客推薦提問時，Prompt 不可為空白")
    return {
        "recommended_prompts_mode": mode,
        "recommended_prompts": prompts,
        "recommended_prompts_prompt": prompt_text,
        "recommended_prompts_count": count,
        "recommended_prompts_max_chars": max_chars,
        "recommended_prompts_use_kb": use_kb,
        "locale": _validate_optional_locale(payload.get("locale")),
    }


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
        "welcome_mode": validate_greeting_mode(
            getattr(stage, "welcome_mode", DEFAULT_GREETING_MODE),
            field="舞台歡迎詞模式",
        ),
        "welcome_prompt": validate_greeting_prompt(
            getattr(stage, "welcome_prompt", ""),
            field="舞台歡迎詞 Prompt",
        ),
        "welcome_min_chars": _validate_int_range(
            getattr(stage, "welcome_min_chars", DEFAULT_WELCOME_MIN_CHARS),
            field="歡迎詞最少字數",
            minimum=MIN_WELCOME_CHARS,
            maximum=MAX_WELCOME_CHARS,
        ),
        "welcome_max_chars": _validate_int_range(
            getattr(stage, "welcome_max_chars", DEFAULT_WELCOME_MAX_CHARS),
            field="歡迎詞最多字數",
            minimum=MIN_WELCOME_CHARS,
            maximum=MAX_WELCOME_CHARS,
        ),
        "recommended_prompts": validate_stage_recommended_prompts(getattr(stage, "recommended_prompts", [])),
        "recommended_prompts_mode": validate_greeting_mode(
            getattr(stage, "recommended_prompts_mode", DEFAULT_GREETING_MODE),
            field="訪客推薦提問模式",
        ),
        "recommended_prompts_prompt": validate_greeting_prompt(
            getattr(stage, "recommended_prompts_prompt", ""),
            field="訪客推薦提問 Prompt",
        ),
        "recommended_prompts_count": _validate_int_range(
            getattr(stage, "recommended_prompts_count", DEFAULT_RECOMMENDED_PROMPTS_COUNT),
            field="訪客推薦提問數量",
            minimum=MIN_RECOMMENDED_PROMPTS_COUNT,
            maximum=MAX_RECOMMENDED_PROMPTS_COUNT,
        ),
        "recommended_prompts_max_chars": _validate_int_range(
            getattr(stage, "recommended_prompts_max_chars", DEFAULT_RECOMMENDED_PROMPTS_MAX_CHARS),
            field="訪客推薦提問單題字數上限",
            minimum=MIN_RECOMMENDED_PROMPTS_MAX_CHARS,
            maximum=MAX_RECOMMENDED_PROMPTS_MAX_CHARS,
        ),
        "recommended_prompts_use_kb": bool(getattr(stage, "recommended_prompts_use_kb", True)),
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
        if "welcome_mode" in payload:
            staged["welcome_mode"] = validate_greeting_mode(
                payload["welcome_mode"], field="舞台歡迎詞模式"
            )
        if "welcome_prompt" in payload:
            staged["welcome_prompt"] = validate_greeting_prompt(
                payload["welcome_prompt"], field="舞台歡迎詞 Prompt"
            )
        if "welcome_min_chars" in payload:
            staged["welcome_min_chars"] = _validate_int_range(
                payload["welcome_min_chars"],
                field="歡迎詞最少字數",
                minimum=MIN_WELCOME_CHARS,
                maximum=MAX_WELCOME_CHARS,
            )
        if "welcome_max_chars" in payload:
            staged["welcome_max_chars"] = _validate_int_range(
                payload["welcome_max_chars"],
                field="歡迎詞最多字數",
                minimum=MIN_WELCOME_CHARS,
                maximum=MAX_WELCOME_CHARS,
            )
        if "recommended_prompts" in payload:
            staged["recommended_prompts"] = validate_stage_recommended_prompts(payload["recommended_prompts"])
        if "recommended_prompts_mode" in payload:
            staged["recommended_prompts_mode"] = validate_greeting_mode(
                payload["recommended_prompts_mode"], field="訪客推薦提問模式"
            )
        if "recommended_prompts_prompt" in payload:
            staged["recommended_prompts_prompt"] = validate_greeting_prompt(
                payload["recommended_prompts_prompt"], field="訪客推薦提問 Prompt"
            )
        if "recommended_prompts_count" in payload:
            staged["recommended_prompts_count"] = _validate_int_range(
                payload["recommended_prompts_count"],
                field="訪客推薦提問數量",
                minimum=MIN_RECOMMENDED_PROMPTS_COUNT,
                maximum=MAX_RECOMMENDED_PROMPTS_COUNT,
            )
        if "recommended_prompts_max_chars" in payload:
            staged["recommended_prompts_max_chars"] = _validate_int_range(
                payload["recommended_prompts_max_chars"],
                field="訪客推薦提問單題字數上限",
                minimum=MIN_RECOMMENDED_PROMPTS_MAX_CHARS,
                maximum=MAX_RECOMMENDED_PROMPTS_MAX_CHARS,
            )
        if "recommended_prompts_use_kb" in payload:
            if not isinstance(payload["recommended_prompts_use_kb"], bool):
                raise ValueError("推薦提問參考知識庫開關須為布林值")
            staged["recommended_prompts_use_kb"] = payload["recommended_prompts_use_kb"]

        eff_min = staged.get("welcome_min_chars", getattr(stage, "welcome_min_chars", DEFAULT_WELCOME_MIN_CHARS))
        eff_max = staged.get("welcome_max_chars", getattr(stage, "welcome_max_chars", DEFAULT_WELCOME_MAX_CHARS))
        if eff_min > eff_max:
            raise ValueError("歡迎詞最少字數不可大於最多字數")
        eff_welcome_mode = staged.get("welcome_mode", getattr(stage, "welcome_mode", DEFAULT_GREETING_MODE))
        eff_welcome_prompt = staged.get("welcome_prompt", getattr(stage, "welcome_prompt", ""))
        if eff_welcome_mode == "ai" and not str(eff_welcome_prompt or "").strip():
            raise ValueError("AI 自動生成舞台歡迎詞時，Prompt 不可為空白")
        eff_rec_mode = staged.get(
            "recommended_prompts_mode",
            getattr(stage, "recommended_prompts_mode", DEFAULT_GREETING_MODE),
        )
        eff_rec_prompt = staged.get(
            "recommended_prompts_prompt",
            getattr(stage, "recommended_prompts_prompt", ""),
        )
        if eff_rec_mode == "ai" and not str(eff_rec_prompt or "").strip():
            raise ValueError("AI 自動生成訪客推薦提問時，Prompt 不可為空白")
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
