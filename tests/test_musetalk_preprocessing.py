# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

import cv2
import numpy as np


def test_musetalk_preprocessing_uses_bundled_face_detector_without_dwpose(tmp_path, monkeypatch):
    from src.avatars.musetalk.utils import preprocessing

    assert not hasattr(preprocessing, "_pose_runtime")
    frame = np.full((240, 320, 3), (50, 180, 50), np.uint8)
    path = tmp_path / "00000000.png"
    assert cv2.imwrite(str(path), frame)

    class Detector:
        def detect_from_image(self, _image):
            return [np.array([100, 50, 200, 180, 0.99])]

    monkeypatch.setattr(preprocessing, "_face_detector", lambda: Detector())
    coordinates, frames = preprocessing.get_landmark_and_bbox([str(path)], 0)
    assert len(frames) == 1
    assert coordinates == [(98, 42, 202, 188)]


def test_download_script_excludes_removed_dwpose():
    script = (Path(__file__).resolve().parents[1] / "scripts/ops/download_musetalk_weights.sh").read_text(
        encoding="utf-8"
    )
    assert "dwpose" not in script.lower()
    assert "yzd-v" not in script.lower()
