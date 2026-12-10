#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Headless opt-in YOLO person-segmentation + median-depth worker.

Reads frames from a local camera or stream, detects ``person`` (class 0) masks,
estimates median distance only when a person is present, and emits JSON lines to
stdout for ``src/vision/proximity.py``.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import sys
import time
from typing import Any

import numpy as np

_STOP_REQUESTED = False


def _handle_signal(_signum: int, _frame: Any) -> None:
    global _STOP_REQUESTED
    _STOP_REQUESTED = True


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _parse_camera_source(raw: str) -> int | str:
    text = str(raw or "0").strip() or "0"
    return int(text) if text.isdigit() else text


def _resolve_model_path(model_spec: str, models_dir: str) -> str:
    candidate = Path(model_spec).expanduser()
    if candidate.is_file() or "/" in model_spec or "\\" in model_spec:
        return str(candidate)
    if models_dir:
        nested = Path(models_dir).expanduser() / model_spec
        if nested.is_file():
            return str(nested)
    return model_spec


def _to_numpy(value: Any) -> np.ndarray:
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "numpy"):
        return np.asarray(value.numpy())
    return np.asarray(value)


def compute_nearest_person_distance(
    seg_result: Any,
    depth_result: Any,
    frame_shape: tuple[int, int],
) -> tuple[int, float | None, float | None]:
    """Compute nearest person median depth (meters) and confidence from YOLO results."""
    import cv2

    masks_obj = getattr(seg_result, "masks", None)
    boxes_obj = getattr(seg_result, "boxes", None)
    depth_obj = getattr(depth_result, "depth", None)
    if masks_obj is None or boxes_obj is None or depth_obj is None:
        return 0, None, None

    depth = _to_numpy(depth_obj.data).astype(np.float32, copy=False)
    depth = np.squeeze(depth)
    if depth.ndim != 2:
        return 0, None, None

    h, w = frame_shape
    if depth.shape != (h, w):
        depth = cv2.resize(depth, (w, h))

    masks = _to_numpy(masks_obj.data)
    classes = _to_numpy(boxes_obj.cls).reshape(-1)
    confidences = _to_numpy(boxes_obj.conf).reshape(-1)

    person_count = 0
    nearest_distance: float | None = None
    nearest_conf: float | None = None

    for mask, cls, conf in zip(masks, classes, confidences):
        if int(cls) != 0:
            continue
        if mask.shape != (h, w):
            mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
        valid = depth[(mask > 0.5) & np.isfinite(depth) & (depth > 0)]
        if valid.size < 10:
            continue
        person_count += 1
        distance = float(np.median(valid))
        if nearest_distance is None or distance < nearest_distance:
            nearest_distance = round(distance, 3)
            nearest_conf = round(float(conf), 3)

    return person_count, nearest_distance, nearest_conf


def _resolve_device(raw_device: str) -> int | str:
    cleaned = str(raw_device or "auto").strip().lower() or "auto"
    if cleaned != "auto":
        return int(cleaned) if cleaned.isdigit() else raw_device
    try:
        import torch

        return 0 if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def run_worker(args: argparse.Namespace) -> int:
    try:
        import cv2
        from ultralytics import YOLO
    except Exception as exc:
        _emit({"type": "status", "state": "error", "error": f"YOLO 依賴尚未安裝：{exc}"})
        return 1

    models_dir = args.models_dir or os.environ.get("NOVA_YOLO_MODELS_DIR", "").strip()
    if not models_dir:
        default_dir = Path(__file__).resolve().parents[2] / "models" / "yolo"
        if default_dir.is_dir():
            models_dir = str(default_dir)

    seg_path = _resolve_model_path(args.seg_model, models_dir)
    depth_path = _resolve_model_path(args.depth_model, models_dir)
    device = _resolve_device(args.device)

    try:
        seg_model = YOLO(seg_path)
        depth_model = YOLO(depth_path)
    except Exception as exc:
        _emit({"type": "status", "state": "error", "error": f"載入 YOLO 模型失敗：{exc}"})
        return 1

    camera_source = _parse_camera_source(args.camera)
    cap = cv2.VideoCapture(camera_source)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    if not cap.isOpened():
        _emit({"type": "status", "state": "error", "error": f"無法開啟攝影機：{camera_source}"})
        return 1

    _emit({"type": "status", "state": "ready", "device": str(device), "camera": str(camera_source)})
    interval_s = 1.0 / max(1.0, min(10.0, float(args.fps)))

    try:
        while not _STOP_REQUESTED and cap.isOpened():
            tick_start = time.monotonic()
            ret, frame = cap.read()
            if not ret or frame is None:
                time.sleep(min(interval_s, 0.2))
                continue

            h, w = frame.shape[:2]
            seg = seg_model.predict(
                frame,
                imgsz=640,
                retina_masks=True,
                conf=float(args.conf),
                classes=[0],
                device=device,
                verbose=False,
            )[0]

            if seg.masks is None or len(seg.masks) == 0:
                _emit(
                    {
                        "type": "reading",
                        "ts": round(time.time(), 3),
                        "person_count": 0,
                        "nearest_distance_m": None,
                        "confidence": None,
                    }
                )
            else:
                depth_res = depth_model.predict(
                    frame,
                    imgsz=768,
                    device=device,
                    verbose=False,
                )[0]
                person_count, nearest_m, conf = compute_nearest_person_distance(
                    seg, depth_res, (h, w)
                )
                _emit(
                    {
                        "type": "reading",
                        "ts": round(time.time(), 3),
                        "person_count": person_count,
                        "nearest_distance_m": nearest_m,
                        "confidence": conf,
                    }
                )

            elapsed = time.monotonic() - tick_start
            remaining = interval_s - elapsed
            if remaining > 0:
                time.sleep(remaining)
    finally:
        cap.release()
    return 0


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    parser = argparse.ArgumentParser(description="Nova Avatar YOLO proximity worker")
    parser.add_argument("--camera", default="0")
    parser.add_argument("--seg-model", default="yolo26n-seg.pt")
    parser.add_argument("--depth-model", default="yolo26n-depth.pt")
    parser.add_argument("--models-dir", default="")
    parser.add_argument("--conf", type=float, default=0.5)
    parser.add_argument("--fps", type=float, default=3.0)
    parser.add_argument("--device", default="auto")
    args = parser.parse_args()
    return run_worker(args)


if __name__ == "__main__":
    raise SystemExit(main())
