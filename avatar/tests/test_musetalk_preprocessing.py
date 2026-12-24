# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import cv2
import numpy as np
import pytest

pytestmark = pytest.mark.avatar


def test_musetalk_preprocessing_uses_bundled_face_detector_without_mmpose(tmp_path, monkeypatch):
    from nova_render.musetalk.utils import preprocessing

    frame = np.full((240, 320, 3), (50, 180, 50), np.uint8)
    path = tmp_path / "00000000.png"
    assert cv2.imwrite(str(path), frame)

    class Detector:
        def detect_from_image(self, _image):
            return [np.array([100, 50, 200, 180, 0.99])]

    monkeypatch.setattr(preprocessing, "_face_detector", lambda: Detector())
    monkeypatch.setattr(preprocessing, "_pose_runtime", lambda: None)
    coordinates, frames = preprocessing.get_landmark_and_bbox([str(path)], 0)
    assert len(frames) == 1
    assert coordinates == [(98, 42, 202, 188)]


def test_the_anime_detector_box_is_used_without_margins_or_landmarks(tmp_path, monkeypatch):
    from nova_render import face_detectors
    from nova_render.musetalk.utils import preprocessing

    path = tmp_path / "00000000.png"
    assert cv2.imwrite(str(path), np.zeros((240, 320, 3), np.uint8))

    class Detector:
        def detect_from_image(self, _image):
            return [np.array([100, 50, 200, 180, 0.99])]

    def unused():
        raise AssertionError("S3FD and mmpose are for real faces")

    monkeypatch.setattr(face_detectors, "AnimeFaceDetector", Detector)
    monkeypatch.setattr(preprocessing, "_face_detector", unused)
    monkeypatch.setattr(preprocessing, "_pose_runtime", unused)
    coordinates, _ = preprocessing.get_landmark_and_bbox([str(path)], 5, "anime")
    assert coordinates == [(100, 55, 200, 180)]


@pytest.mark.parametrize("score, found", [(0.9, 1), (0.2, 0)])
def test_the_anime_detector_maps_its_best_box_back_to_the_frame(monkeypatch, score, found):
    import onnxruntime
    from nova_render.face_detectors import AnimeFaceDetector

    class Session:
        def __init__(self, *_args, **_kwargs):
            pass

        def get_inputs(self):
            return [type("Input", (), {"name": "images"})]

        def run(self, _outputs, feeds):
            assert feeds["images"].shape == (1, 3, 640, 640)
            # cx, cy, w, h, score of two candidates, in 640 px input space.
            return [np.array([[[10, 320], [10, 160], [4, 100], [4, 80], [0.1, score]]], np.float32)]

    monkeypatch.setattr(onnxruntime, "InferenceSession", Session)
    faces = AnimeFaceDetector().detect_from_image(np.zeros((640, 1280, 3), np.uint8))
    assert len(faces) == found
    if found:
        assert faces[0][:4].tolist() == [540, 240, 740, 400]


def test_anime_boxes_are_smoothed_and_frames_without_a_face_stay_marked(tmp_path, monkeypatch):
    from nova_render import face_detectors
    from nova_render.musetalk.utils import preprocessing

    paths = []
    for index in range(40):
        paths.append(str(tmp_path / f"{index:08d}.png"))
        assert cv2.imwrite(paths[-1], np.zeros((240, 320, 3), np.uint8))
    calls = iter(range(40))

    class Detector:
        def detect_from_image(self, _image):
            index = next(calls)
            if index == 7:
                return []
            return [np.array([100, 30 if index == 20 else 50, 200, 180, 0.99])]

    monkeypatch.setattr(face_detectors, "AnimeFaceDetector", Detector)
    coordinates, _ = preprocessing.get_landmark_and_bbox(paths, 0, "anime")
    assert coordinates.pop(7) == preprocessing.coord_placeholder
    assert set(coordinates) == {(100, 50, 200, 180)}


def test_smoothing_follows_a_steady_head_movement():
    from nova_render.face_detectors import smooth_boxes

    moving = [(100 + i, 50, 200 + i, 180) for i in range(100)]
    assert smooth_boxes(moving)[20:80] == moving[20:80]
