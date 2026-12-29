# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Silero VAD runtime settings, dependency checks, and warmup."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import math
from typing import Any, Dict

from src.server.settings.common import (
    SettingsError,
    persist_overrides,
    register_dep,
    resolve_dep,
)
from src.utils.logging import logger

VAD_ENGINE_META = {
    "silero": {
        "label": "Silero VAD",
        "package": "silero-vad",
        "module": "silero_vad",
        "install": 'uv pip install "silero-vad>=5.1"',
        "description": "神經網路，抗噪更好，適合真實麥克風",
    },
}

VAD_RANGES = {
    "threshold": (0.1, 0.95),
    "aggressiveness": (0, 3),
    "min_speech_ms": (50, 2000),
    "min_silence_ms": (100, 3000),
    "speech_pad_ms": (0, 1000),
}


def _module_installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


register_dep("_module_installed", _module_installed)


def list_vad_engines() -> list:
    """The microphone endpoint detector is intentionally Silero-only."""
    check_mod = resolve_dep("_module_installed", _module_installed)
    return [
        {
            "id": engine_id,
            "label": meta["label"],
            "description": meta.get("description", ""),
            "package": meta["package"],
            "install": meta["install"],
            "available": check_mod(meta["module"]),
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
        "effective": bool(vad.enabled),
    }


def _clamp_number(name: str, value, current):
    low, high = VAD_RANGES[name]
    if isinstance(value, bool):
        raise SettingsError(f"{name} 需要是數字")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SettingsError(f"{name} 需要是數字")
    if not math.isfinite(number):
        raise SettingsError(f"{name} 需要是數字")
    number = max(low, min(high, number))
    return number if isinstance(current, float) else int(round(number))


def apply_vad_settings(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """應用 Silero VAD 開關、閾值與端點引數，並立即重建、預熱引擎。"""
    vad = getattr(config, "vad", None)
    if vad is None:
        raise SettingsError("當前配置不支援 VAD，請更新 config.yaml", status=400)

    requested_type = str(params.get("type", "silero") or "silero").strip().lower()
    if requested_type != "silero":
        raise SettingsError("VAD 固定使用 Silero；WebRTC 只負責音訊傳輸")
    engine_type = "silero"

    enabled = bool(params.get("enabled", vad.enabled))
    if enabled and not resolve_dep("_module_installed", _module_installed)(VAD_ENGINE_META[engine_type]["module"]):
        meta = VAD_ENGINE_META[engine_type]
        raise SettingsError(
            f"{meta['label']} 依賴未安裝，請先執行：{meta['install']}",
            extra={"missing_package": meta["package"]},
        )

    staged = {
        name: _clamp_number(name, params[name], getattr(vad, name))
        for name in VAD_RANGES
        if name in params and params[name] is not None
    }

    previous = f"{vad.type}({'on' if vad.enabled else 'off'})"
    prev_vad_state = deepcopy(vars(vad))
    prev_asr_mode = config.asr.mode

    vad.type = engine_type
    vad.enabled = enabled
    for name, value in staged.items():
        setattr(vad, name, value)
    config.asr.mode = "server"

    warmup_error = ""
    from src.vad import get_vad_engine_from_config, release_vad_engine

    release_vad_engine()
    if enabled:
        try:
            get_vad_engine_from_config(vad, config=config).ensure_ready()
        except Exception as exc:
            warmup_error = str(exc)
            logger.warning(f"[VAD] 預熱 {engine_type} 失敗: {exc}")

    try:
        persist_overrides(config)
    except Exception:
        for key, value in prev_vad_state.items():
            setattr(vad, key, value)
        config.asr.mode = prev_asr_mode
        raise
    logger.info(f"VAD 已更新: {previous} -> {vad.type}({'on' if vad.enabled else 'off'})")

    snapshot = vad_snapshot(config)
    snapshot["warmup_error"] = warmup_error
    return snapshot
