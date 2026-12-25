# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Face detectors an administrator can choose when building a MuseTalk avatar
or training a FeatherTalk character.

S3FD is the bundled default; FeatherTalk's preprocessing then keeps its own SCRFD. The anime detector is ``face_detect_v1.4_s`` of
``deepghs/anime_face_detection``, an optional download.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

from nova_core.utils.paths import get_models_dir

S3FD = "s3fd"
ANIME = "anime"
INPUT_SIZE = 640
THRESHOLD = 0.307  # published with the model


def anime_model_path() -> Path:
    return get_models_dir() / "musetalk" / "anime-face" / "face_detect_v1.4_s" / "model.onnx"


def list_face_detectors() -> list[dict[str, Any]]:
    """The choices, default first; ``reason`` says why an unavailable one is."""
    downloaded = anime_model_path().is_file()
    return [
        {"id": S3FD, "label": "S3FD", "description": "真人臉（預設）", "available": True, "reason": ""},
        {
            "id": ANIME,
            "label": "動漫臉偵測器",
            "description": "動漫、卡通或 3D 動畫風格的臉",
            "available": downloaded,
            "reason": "" if downloaded else
            "尚未下載模型，請在主機執行 bash avatar/scripts/download_musetalk_weights.sh --anime-face",
        },
    ]


def smooth_boxes(boxes: list, median: int = 25, mean: int = 13) -> list[tuple[int, int, int, int]]:
    """Remove frame-to-frame detector noise from face boxes, without delaying motion.

    shortcut: a fixed window of about one second also flattens quicker real head
    movement; make it follow the picture's motion if a lively source needs that.
    """
    values = np.asarray(boxes, dtype=float)
    for width, reduce in ((median, np.median), (mean, np.mean)):
        padded = np.pad(values, ((width // 2, width // 2), (0, 0)), mode="reflect")
        values = np.array([reduce(padded[i:i + width], axis=0) for i in range(len(values))])
    return [tuple(box) for box in np.rint(values).astype(int).tolist()]


class AnimeFaceDetector:
    """Same ``detect_from_image`` result as ``SFDDetector``, best face only."""

    def __init__(self) -> None:
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 8
        self._session = onnxruntime.InferenceSession(
            str(anime_model_path()), options, providers=["CPUExecutionProvider"])
        self._input = self._session.get_inputs()[0].name

    def detect_from_image(self, image: np.ndarray) -> list[np.ndarray]:
        """Faces in an RGB image as ``[x1, y1, x2, y2, score]`` in image pixels."""
        height, width = image.shape[:2]
        scale = INPUT_SIZE / max(height, width)
        resized = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))))
        canvas = np.full((INPUT_SIZE, INPUT_SIZE, 3), 114, np.uint8)
        canvas[:resized.shape[0], :resized.shape[1]] = resized
        batch = canvas[None].transpose(0, 3, 1, 2).astype(np.float32) / 255
        x, y, w, h, score = self._session.run(None, {self._input: batch})[0][0][:5]
        best = int(score.argmax())
        if score[best] < THRESHOLD:
            return []
        box = np.array([x[best] - w[best] / 2, y[best] - h[best] / 2,
                        x[best] + w[best] / 2, y[best] + h[best] / 2]) / scale
        return [np.append(box, score[best])]
