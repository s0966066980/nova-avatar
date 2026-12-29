# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Settings snapshot and validation for YOLO person-proximity auto-greeting."""
from __future__ import annotations

from src.config.schema import ProximityConfig
from src.vision.proximity import proximity_service


def _parse_float(value, *, label: str, min_value: float, max_value: float) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label} 必須是數字")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 必須是數字") from exc
    if not min_value <= parsed <= max_value:
        raise ValueError(f"{label} 必須介於 {min_value} 至 {max_value} 之間")
    return round(parsed, 3)


def proximity_snapshot(config, *, service=None) -> dict:
    prox = getattr(config, "proximity", None) or ProximityConfig()
    svc = service or proximity_service
    runtime_status = svc.status()
    return {
        "enabled": bool(getattr(prox, "enabled", False)),
        "camera_source": str(getattr(prox, "camera_source", "0") or "0"),
        "trigger_distance_m": float(getattr(prox, "trigger_distance_m", 0.5)),
        "leave_distance_m": float(getattr(prox, "leave_distance_m", 0.8)),
        "dwell_seconds": float(getattr(prox, "dwell_seconds", 0.8)),
        "absent_reset_seconds": float(getattr(prox, "absent_reset_seconds", 5.0)),
        "cooldown_seconds": float(getattr(prox, "cooldown_seconds", 30.0)),
        "poll_fps": float(getattr(prox, "poll_fps", 3.0)),
        "seg_model": str(getattr(prox, "seg_model", "LibreGTRs-seg.pt") or "LibreGTRs-seg.pt"),
        "depth_model": str(getattr(prox, "depth_model", "LibreGTRs-depth.pt") or "LibreGTRs-depth.pt"),
        "confidence": float(getattr(prox, "confidence", 0.5)),
        "status": runtime_status,
    }


def validate_proximity_settings(payload: dict, current: ProximityConfig) -> ProximityConfig:
    if not isinstance(payload, dict):
        raise ValueError("人物靠近設定必須是物件")
    allowed = {
        "enabled",
        "camera_source",
        "trigger_distance_m",
        "leave_distance_m",
        "dwell_seconds",
        "absent_reset_seconds",
        "cooldown_seconds",
        "poll_fps",
        "confidence",
    }
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError(f"不支援的人物靠近設定欄位: {', '.join(sorted(unknown))}")

    enabled = payload.get("enabled", current.enabled)
    if not isinstance(enabled, bool):
        raise ValueError("enabled 必須是布林值")

    camera_source = str(payload.get("camera_source", current.camera_source) or "").strip()
    if not camera_source or len(camera_source) > 256:
        raise ValueError("攝影機來源不可為空")
    if camera_source.startswith("-") or any(ch in camera_source for ch in ("\x00", "\n", "\r")):
        raise ValueError("攝影機來源格式不正確")

    trigger_distance_m = _parse_float(
        payload.get("trigger_distance_m", current.trigger_distance_m),
        label="觸發距離（公尺）",
        min_value=0.2,
        max_value=5.0,
    )
    if "leave_distance_m" in payload:
        leave_distance_m = _parse_float(
            payload["leave_distance_m"],
            label="離開重設距離（公尺）",
            min_value=0.3,
            max_value=8.0,
        )
        if leave_distance_m <= trigger_distance_m:
            raise ValueError("離開重設距離必須大於觸發距離")
    else:
        existing_leave = getattr(current, "leave_distance_m", None)
        if (
            existing_leave is None
            or isinstance(existing_leave, bool)
            or float(existing_leave) < trigger_distance_m + 0.1
        ):
            leave_distance_m = round(trigger_distance_m + 0.3, 2)
        else:
            leave_distance_m = round(float(existing_leave), 3)

    dwell_seconds = _parse_float(
        payload.get("dwell_seconds", current.dwell_seconds),
        label="停留確認秒數",
        min_value=0.0,
        max_value=10.0,
    )
    absent_reset_seconds = _parse_float(
        payload.get("absent_reset_seconds", current.absent_reset_seconds),
        label="無人重設秒數",
        min_value=1.0,
        max_value=60.0,
    )
    cooldown_seconds = _parse_float(
        payload.get("cooldown_seconds", current.cooldown_seconds),
        label="冷卻秒數",
        min_value=5.0,
        max_value=600.0,
    )
    poll_fps = _parse_float(
        payload.get("poll_fps", current.poll_fps),
        label="偵測取樣 FPS",
        min_value=1.0,
        max_value=10.0,
    )
    confidence = _parse_float(
        payload.get("confidence", current.confidence),
        label="偵測信心門檻",
        min_value=0.1,
        max_value=0.95,
    )

    return ProximityConfig(
        enabled=enabled,
        camera_source=camera_source,
        trigger_distance_m=trigger_distance_m,
        leave_distance_m=leave_distance_m,
        dwell_seconds=dwell_seconds,
        absent_reset_seconds=absent_reset_seconds,
        cooldown_seconds=cooldown_seconds,
        poll_fps=poll_fps,
        seg_model=current.seg_model,
        depth_model=current.depth_model,
        confidence=confidence,
    )
