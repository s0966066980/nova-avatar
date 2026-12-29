# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""設定面板寫入的執行時覆蓋，啟動時疊在主配置之上。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import yaml

from src.utils.files import atomic_write_text
from src.utils.logging import logger
from src.utils.paths import get_state_dir
from src.config.locale import VOICE_FIELDS
from src.config.stage_composer import snapshot as composer_snapshot

_DEFAULT_RUNTIME_OVERRIDES_FILE = get_state_dir() / "runtime_overrides.yaml"
RUNTIME_OVERRIDES_FILE = _DEFAULT_RUNTIME_OVERRIDES_FILE
MAX_STAGE_RECOMMENDED_PROMPTS = 4
MAX_STAGE_RECOMMENDED_PROMPT_CHARS = 200


def _runtime_overrides_file() -> Path:
    if RUNTIME_OVERRIDES_FILE != _DEFAULT_RUNTIME_OVERRIDES_FILE:
        return Path(RUNTIME_OVERRIDES_FILE)
    return get_state_dir() / "runtime_overrides.yaml"


def normalize_recommended_prompts(
    prompts: Any,
    *,
    max_items: int | None = MAX_STAGE_RECOMMENDED_PROMPTS,
    max_length: int | None = None,
    strict: bool = False,
) -> list[str]:
    """Normalize visitor recommended prompts by stripping blanks and enforcing optional bounds."""
    if prompts is None:
        return []
    if strict and not isinstance(prompts, list):
        raise ValueError("訪客推薦提問須為清單")
    items = prompts if isinstance(prompts, (list, tuple)) else []
    cleaned: list[str] = []
    for item in items:
        if strict and not isinstance(item, str):
            raise ValueError("訪客推薦提問項目須為文字")
        text = item.strip() if strict else str(item or "").strip()
        if not text:
            continue
        if max_length is not None and len(text) > max_length:
            if strict:
                raise ValueError(f"每題訪客推薦提問最多 {max_length} 字")
            text = text[:max_length]
        cleaned.append(text)
    if max_items is not None and len(cleaned) > max_items:
        if strict:
            raise ValueError(f"訪客推薦提問最多 {max_items} 題")
        return cleaned[:max_items]
    return cleaned


def load_runtime_overrides() -> Dict[str, Any]:
    target = _runtime_overrides_file()
    if not target.exists():
        return {}
    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            return {}
        llm_data = data.get("llm")
        if isinstance(llm_data, dict) and str(llm_data.get("provider") or "").strip().lower() == "openai":
            llm_data.pop("api_key", None)
        return data
    except Exception as exc:
        logger.warning(f"讀取 runtime_overrides.yaml 失敗: {exc}")
        return {}


def persist_runtime_overrides(config) -> None:
    # Loading a YAML configuration is also used by offline release checks. Keep
    # OpenCV-dependent avatar quality code on the write path, where it is
    # actually needed, rather than making every configuration read import it.
    from src.avatars.mouth_quality import quality_from_model
    from src.llm.rules import rules_from_config
    from src.config.schema import ConversationConfig
    conversation = getattr(config, 'conversation', ConversationConfig())
    model_quality = quality_from_model(config.model)
    musetalk_overrides = dict(model_quality.get("musetalk") or {})
    musetalk_overrides["weights"] = str(
        getattr(getattr(config.model, "musetalk", None), "weights", "") or ""
    )
    model_quality["musetalk"] = musetalk_overrides

    payload = {
        "conversation": {
            key: getattr(conversation, key)
            for key in ("locale", "history_max_messages", *VOICE_FIELDS)
        },
        "llm": {
            "model": config.llm.model,
            "provider": getattr(config.llm, "provider", "ollama"),
            "base_url": getattr(config.llm, "base_url", ""),
            "max_tokens": getattr(config.llm, "max_tokens", 128),
            "response_max_chars": getattr(config.llm, "response_max_chars", 120),
            "assistant_profile": {
                "assistant_name": str(getattr(getattr(config.llm, "assistant_profile", None), "assistant_name", "") or ""),
                "system_prompt": str(getattr(getattr(config.llm, "assistant_profile", None), "system_prompt", "") or ""),
                "restriction_prompt": str(getattr(getattr(config.llm, "assistant_profile", None), "restriction_prompt", "") or ""),
                "output_locale": str(getattr(getattr(config.llm, "assistant_profile", None), "output_locale", "zh-TW") or "zh-TW"),
                "enforce_output_locale": bool(getattr(getattr(config.llm, "assistant_profile", None), "enforce_output_locale", True)),
                "forbidden_self_names": list(getattr(getattr(config.llm, "assistant_profile", None), "forbidden_self_names", []) or []),
            },
            "extra_body": getattr(config.llm, "extra_body", {}) or {},
            "board": {
                "max_items": int(
                    getattr(getattr(config.llm, "board", None), "max_items", 8)
                ),
            },
            "reply_rules": rules_from_config(config),
        },
        "model": {
            "type": config.model.type,
            "avatar_id": config.model.avatar_id,
            **model_quality,
        },
        "video": {
            "max_height": int(getattr(getattr(config, "video", None), "max_height", 0)),
        },
        "reply_streaming": {
            "decoupled_audio_clock": bool(
                getattr(
                    getattr(config, "reply_streaming", None),
                    "decoupled_audio_clock",
                    False,
                )
            ),
            "strong_min_chars": int(
                getattr(
                    getattr(config, "reply_streaming", None),
                    "strong_min_chars",
                    1,
                )
            ),
        },
        "stage": {
            **composer_snapshot(getattr(config, 'stage', None)),
            "background_id": str(getattr(getattr(config, "stage", None), "background_id", "") or ""),
            "caption_max_chars": int(
                getattr(getattr(config, "stage", None), "caption_max_chars", 120)
            ),
            "idle_reset_seconds": int(
                getattr(getattr(config, "stage", None), "idle_reset_seconds", 10)
            ),
            "caption_x": int(
                getattr(getattr(config, "stage", None), "caption_x", 50)
            ),
            "caption_y": int(
                getattr(getattr(config, "stage", None), "caption_y", 90)
            ),
            "caption_width": int(
                getattr(getattr(config, "stage", None), "caption_width", 100)
            ),
            "board_style": str(
                getattr(getattr(config, "stage", None), "board_style", "glass")
            ),
            "board_width": int(
                getattr(getattr(config, "stage", None), "board_width", 252)
            ),
            "board_height": int(
                getattr(getattr(config, "stage", None), "board_height", 300)
            ),
            "board_transparency": int(
                getattr(getattr(config, "stage", None), "board_transparency", 28)
            ),
            "board_x": int(getattr(getattr(config, "stage", None), "board_x", 100)),
            "board_y": int(getattr(getattr(config, "stage", None), "board_y", 0)),
            "board_preset": str(
                getattr(getattr(config, "stage", None), "board_preset", "tr")
            ),
            "board_preview": False,
            "board_open_x": int(
                getattr(getattr(config, "stage", None), "board_open_x", 50)
            ),
            "board_open_y": int(
                getattr(getattr(config, "stage", None), "board_open_y", 8)
            ),
            "mic_x": int(getattr(getattr(config, "stage", None), "mic_x", 50)),
            "mic_y": int(getattr(getattr(config, "stage", None), "mic_y", 62)),
            "mic_preset": str(
                getattr(getattr(config, "stage", None), "mic_preset", "custom")
            ),
            "welcome_text": str(
                getattr(getattr(config, "stage", None), "welcome_text", "") or ""
            ).strip(),
            "welcome_speak": bool(
                getattr(getattr(config, "stage", None), "welcome_speak", False)
            ),
            "welcome_mode": str(
                getattr(getattr(config, "stage", None), "welcome_mode", "scripts") or "scripts"
            ),
            "welcome_prompt": str(
                getattr(getattr(config, "stage", None), "welcome_prompt", "") or ""
            ),
            "welcome_min_chars": int(
                getattr(getattr(config, "stage", None), "welcome_min_chars", 20)
            ),
            "welcome_max_chars": int(
                getattr(getattr(config, "stage", None), "welcome_max_chars", 60)
            ),
            "recommended_prompts": normalize_recommended_prompts(
                getattr(getattr(config, "stage", None), "recommended_prompts", [])
            ),
            "recommended_prompts_mode": str(
                getattr(getattr(config, "stage", None), "recommended_prompts_mode", "scripts") or "scripts"
            ),
            "recommended_prompts_prompt": str(
                getattr(getattr(config, "stage", None), "recommended_prompts_prompt", "") or ""
            ),
            "recommended_prompts_count": int(
                getattr(getattr(config, "stage", None), "recommended_prompts_count", 4)
            ),
            "recommended_prompts_max_chars": int(
                getattr(getattr(config, "stage", None), "recommended_prompts_max_chars", 24)
            ),
            "recommended_prompts_use_kb": bool(
                getattr(getattr(config, "stage", None), "recommended_prompts_use_kb", True)
            ),
        },
    }

    vad = getattr(config, "vad", None)
    if vad is not None:
        payload["vad"] = {
            "enabled": bool(vad.enabled),
            "type": vad.type,
            "threshold": float(vad.threshold),
            "aggressiveness": int(vad.aggressiveness),
            "min_speech_ms": int(vad.min_speech_ms),
            "min_silence_ms": int(vad.min_silence_ms),
            "speech_pad_ms": int(vad.speech_pad_ms),
        }

    asr = getattr(config, "asr", None)
    if asr is not None:
        payload["asr"] = {
            "mode": "server",
            "type": asr.type,
            "model_size": asr.model_size,
            "language": asr.language,
            "device": asr.device,
        }
    tts = getattr(config, "tts", None)
    if tts is not None:
        raw_overrides = getattr(tts, "locale_overrides", None)
        persisted_overrides: dict[str, dict[str, str]] = {}
        if isinstance(raw_overrides, dict):
            for loc, entry in raw_overrides.items():
                if isinstance(entry, dict) and entry:
                    cleaned_entry = {
                        str(k): str(v)
                        for k, v in entry.items()
                        if v is not None and str(v) != ""
                    }
                    if cleaned_entry:
                        persisted_overrides[str(loc)] = cleaned_entry
        payload["tts"] = {
            "type": tts.type,
            "variant": str(getattr(tts, "variant", "") or ""),
            "locale_overrides": persisted_overrides,
            "mode": getattr(tts, "mode", "auto"),
            "ref_file": tts.ref_file,
            "ref_text": tts.ref_text,
            "tts_server": tts.tts_server,
            "model": tts.model,
            "language": tts.language,
            "speaker": tts.speaker,
            "instruct": tts.instruct,
            "device": tts.device,
            "num_threads": int(getattr(tts, "num_threads", 4) or 4),
            "length_scale": float(getattr(tts, "length_scale", 1.0) or 1.0),
            "speaking_rate": float(
                1.0
                if getattr(tts, "speaking_rate", None) is None
                else getattr(tts, "speaking_rate")
            ),
        }
    weather = getattr(config, "weather", None)
    if weather is not None:
        payload["weather"] = {
            "enabled": bool(getattr(weather, "enabled", True)),
            "county": str(getattr(weather, "county", "") or ""),
            "town": str(getattr(weather, "town", "") or ""),
        }
    proximity = getattr(config, "proximity", None)
    if proximity is not None:
        payload["proximity"] = {
            "enabled": bool(getattr(proximity, "enabled", False)),
            "camera_source": str(getattr(proximity, "camera_source", "0") or "0"),
            "trigger_distance_m": float(getattr(proximity, "trigger_distance_m", 0.5)),
            "leave_distance_m": float(getattr(proximity, "leave_distance_m", 0.8)),
            "dwell_seconds": float(getattr(proximity, "dwell_seconds", 0.8)),
            "absent_reset_seconds": float(getattr(proximity, "absent_reset_seconds", 5.0)),
            "cooldown_seconds": float(getattr(proximity, "cooldown_seconds", 30.0)),
            "poll_fps": float(getattr(proximity, "poll_fps", 3.0)),
            "seg_model": str(getattr(proximity, "seg_model", "LibreGTRs-seg.pt") or "LibreGTRs-seg.pt"),
            "depth_model": str(getattr(proximity, "depth_model", "LibreGTRs-depth.pt") or "LibreGTRs-depth.pt"),
            "confidence": float(getattr(proximity, "confidence", 0.5)),
        }
    target = _runtime_overrides_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# 由設定面板自動生成，請勿手改關鍵結構。\n"
        "# 會在啟動時覆蓋主配置中的 llm（含 reply_rules）/ model / video / reply_streaming / vad / asr / tts。\n"
    )
    text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
    # Write and replace in the same directory so a process restart sees either
    # the previous complete file or the new complete file, never half YAML.
    atomic_write_text(target, header + text)
