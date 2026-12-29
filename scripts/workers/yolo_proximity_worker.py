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
import threading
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


def extract_person_detections(
    seg_result: Any,
    depth_result: Any,
    frame_shape: tuple[int, int],
) -> list[dict[str, Any]]:
    """Extract per-person median depth (meters), confidence, and bbox from YOLO results."""
    import cv2

    masks_obj = getattr(seg_result, "masks", None)
    boxes_obj = getattr(seg_result, "boxes", None)
    depth_obj = getattr(depth_result, "depth", None)
    if masks_obj is None or boxes_obj is None or depth_obj is None:
        return []

    depth = _to_numpy(depth_obj.data).astype(np.float32, copy=False)
    depth = np.squeeze(depth)
    if depth.ndim != 2:
        return []

    h, w = frame_shape
    if depth.shape != (h, w):
        depth = cv2.resize(depth, (w, h))

    masks = _to_numpy(masks_obj.data)
    classes = _to_numpy(boxes_obj.cls).reshape(-1)
    confidences = _to_numpy(boxes_obj.conf).reshape(-1)
    xyxy_raw = getattr(boxes_obj, "xyxy", None)
    xyxy = _to_numpy(xyxy_raw) if xyxy_raw is not None else None

    detections: list[dict[str, Any]] = []
    for idx, (mask, cls, conf) in enumerate(zip(masks, classes, confidences)):
        if int(cls) != 0:
            continue
        if mask.shape != (h, w):
            mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
        valid = depth[(mask > 0.5) & np.isfinite(depth) & (depth > 0)]
        if valid.size < 10:
            continue
        distance = round(float(np.median(valid)), 3)
        if xyxy is not None and idx < len(xyxy):
            x1, y1, x2, y2 = [int(v) for v in xyxy[idx][:4]]
        else:
            ys, xs = np.where(mask > 0.5)
            x1, y1, x2, y2 = (
                (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
                if xs.size
                else (0, 0, w, h)
            )
        detections.append(
            {
                "distance_m": distance,
                "confidence": round(float(conf), 3),
                "bbox": [x1, y1, x2, y2],
            }
        )
    return detections


def compute_nearest_person_distance(
    seg_result: Any,
    depth_result: Any,
    frame_shape: tuple[int, int],
) -> tuple[int, float | None, float | None]:
    """Compute nearest person median depth (meters) and confidence from YOLO results."""
    detections = extract_person_detections(seg_result, depth_result, frame_shape)
    if not detections:
        return 0, None, None
    nearest = min(detections, key=lambda item: item["distance_m"])
    return len(detections), nearest["distance_m"], nearest["confidence"]


def render_proximity_preview(
    frame: np.ndarray,
    detections: list[dict[str, Any]],
    *,
    trigger_distance_m: float = 0.5,
    fps: float = 0.0,
) -> np.ndarray:
    """Draw person bounding boxes, distances, and status HUD onto a copy of frame."""
    import cv2

    canvas = frame.copy()
    for det in detections:
        dist = float(det["distance_m"])
        x1, y1, x2, y2 = [int(v) for v in det.get("bbox", [0, 0, 0, 0])]
        if dist <= trigger_distance_m:
            color = (0, 255, 0)
        elif dist < 3.0:
            color = (0, 255, 255)
        else:
            color = (255, 0, 0)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
        cv2.putText(
            canvas,
            f"person: {dist:.2f} m",
            (x1, max(25, y1 - 10)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            color,
            2,
        )

    hud = f"FPS: {fps:.1f} | Trigger <= {trigger_distance_m:.2f}m | Persons: {len(detections)}"
    cv2.putText(canvas, hud, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    return canvas


def _write_preview_jpeg(preview_path: str, canvas: np.ndarray) -> None:
    import cv2

    ok, encoded = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
    if not ok:
        return
    target = Path(preview_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target.parent, 0o700)
    except OSError:
        pass
    if target.is_symlink():
        return
    tmp_path = target.with_name(f"{target.name}.tmp")
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(encoded.tobytes())
    os.replace(tmp_path, target)


def _resolve_device(raw_device: str) -> int | str:
    cleaned = str(raw_device or "auto").strip().lower() or "auto"
    if cleaned != "auto":
        return int(cleaned) if cleaned.isdigit() else raw_device
    try:
        import torch

        return 0 if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


class _LatestFrameReader:
    """Background camera grabber that drops stale buffered frames."""

    def __init__(self, cap: Any) -> None:
        self._cap = cap
        self._lock = threading.Lock()
        self._frame: np.ndarray | None = None
        self._seq = 0
        self._last_consumed_seq = 0
        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._loop,
            name="proximity-camera-reader",
            daemon=True,
        )
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop_event.is_set() and self._cap.isOpened():
            ret, frame = self._cap.read()
            if not ret or frame is None:
                time.sleep(0.01)
                continue
            with self._lock:
                self._frame = frame
                self._seq += 1

    def read_latest(self, timeout_s: float = 0.2) -> np.ndarray | None:
        deadline = time.monotonic() + timeout_s
        while not self._stop_event.is_set():
            with self._lock:
                if self._frame is not None and self._seq > self._last_consumed_seq:
                    self._last_consumed_seq = self._seq
                    return self._frame.copy()
            if time.monotonic() >= deadline:
                with self._lock:
                    if self._frame is not None:
                        self._last_consumed_seq = self._seq
                        return self._frame.copy()
                return None
            time.sleep(0.005)
        return None

    def stop(self) -> None:
        self._stop_event.set()
        self._thread.join(timeout=1.0)
        self._cap.release()


def run_worker(args: argparse.Namespace) -> int:
    project_root = str(Path(__file__).resolve().parents[2])
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

    try:
        import cv2
        from src.vision.gtr.runtime import GTRProximityEngine
    except Exception as exc:
        _emit({"type": "status", "state": "error", "error": f"視覺偵測依賴尚未就緒：{exc}"})
        return 1

    models_dir = args.models_dir or os.environ.get("NOVA_YOLO_MODELS_DIR", "").strip()
    if not models_dir:
        default_dir = Path(project_root) / "models" / "yolo"
        if default_dir.is_dir():
            models_dir = str(default_dir)
    cache_dir = os.environ.get("NOVA_AVATAR_CACHE_DIR", "").strip()
    if cache_dir:
        cache_dir = str(Path(cache_dir) / "yolo")

    try:
        engine = GTRProximityEngine(
            args.seg_model,
            args.depth_model,
            device=args.device,
            models_dir=models_dir,
            cache_dir=cache_dir,
        )
    except Exception as exc:
        _emit({"type": "status", "state": "error", "error": f"載入 LibreYOLO (GTR) 模型失敗：{exc}"})
        return 1

    camera_source = _parse_camera_source(args.camera)
    cap = cv2.VideoCapture(camera_source)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    if not cap.isOpened():
        _emit({"type": "status", "state": "error", "error": f"無法開啟攝影機：{camera_source}"})
        return 1

    _emit({"type": "status", "state": "ready", "device": str(engine.device), "camera": str(camera_source)})
    interval_s = 1.0 / max(1.0, min(10.0, float(args.fps)))
    preview_path = str(args.preview_path or "").strip()
    trigger_distance_m = float(args.trigger_distance)
    reader = _LatestFrameReader(cap)

    try:
        while not _STOP_REQUESTED and cap.isOpened():
            tick_start = time.monotonic()
            frame = reader.read_latest(timeout_s=min(interval_s, 0.2))
            if frame is None:
                continue

            detections = engine.predict_person_detections(frame, conf=float(args.conf))
            if detections:
                nearest = min(detections, key=lambda item: item["distance_m"])
                person_count = len(detections)
                nearest_m: float | None = nearest["distance_m"]
                conf: float | None = nearest["confidence"]
            else:
                person_count, nearest_m, conf = 0, None, None
            _emit(
                {
                    "type": "reading",
                    "ts": round(time.time(), 3),
                    "person_count": person_count,
                    "nearest_distance_m": nearest_m,
                    "confidence": conf,
                }
            )

            if preview_path:
                proc_s = max(time.monotonic() - tick_start, 1e-4)
                canvas = render_proximity_preview(
                    frame,
                    detections,
                    trigger_distance_m=trigger_distance_m,
                    fps=1.0 / proc_s,
                )
                _write_preview_jpeg(preview_path, canvas)

            elapsed = time.monotonic() - tick_start
            remaining = interval_s - elapsed
            if remaining > 0:
                time.sleep(remaining)
    finally:
        reader.stop()
    return 0


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    parser = argparse.ArgumentParser(description="Nova Avatar YOLO proximity worker")
    parser.add_argument("--camera", default="0")
    parser.add_argument("--seg-model", default="LibreGTRs-seg.pt")
    parser.add_argument("--depth-model", default="LibreGTRs-depth.pt")
    parser.add_argument("--models-dir", default="")
    parser.add_argument("--conf", type=float, default=0.5)
    parser.add_argument("--fps", type=float, default=3.0)
    parser.add_argument("--device", default="auto")
    parser.add_argument("--preview-path", default="")
    parser.add_argument("--trigger-distance", type=float, default=0.5)
    args = parser.parse_args()
    return run_worker(args)


if __name__ == "__main__":
    raise SystemExit(main())
