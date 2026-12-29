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


def test_unused_vendored_musetalk_files_and_helpers_are_removed():
    root = Path(__file__).resolve().parents[1]
    musetalk = root / "src/avatars/musetalk"

    for rel in (
        "whisper/whisper",
        "utils/training_utils.py",
        "models/syncnet.py",
        "utils/audio_processor.py",
    ):
        assert not (musetalk / rel).exists(), f"Unused vendored MuseTalk path still exists: {rel}"

    audio2feature_src = (musetalk / "whisper/audio2feature.py").read_text(encoding="utf-8")
    assert "from .whisper import load_model" not in audio2feature_src
    assert 'sys.path.append("..")' not in audio2feature_src
    assert "self.model = load_model" not in audio2feature_src
    assert "MuseTalk copyright (c) 2024 Tencent Music Entertainment Group" in audio2feature_src
    assert "Modified by HongXian0903" in audio2feature_src

    from src.avatars.musetalk.whisper import audio2feature
    from src.avatars.musetalk.utils import utils

    assert not hasattr(audio2feature.Audio2Feature, "get_sliced_feature_sparse")
    for kept in ("load_sd_vae_model", "load_unet_model", "load_all_model"):
        assert callable(getattr(utils, kept))
    for removed in (
        "get_file_type",
        "get_video_fps",
        "datagen",
        "cast_training_params",
        "rand_log_normal",
        "get_mouth_region",
        "get_image_pred",
        "process_audio_features",
        "save_checkpoint",
        "save_models",
        "delete_additional_ckpt",
        "seed_everything",
        "process_and_save_images",
    ):
        assert not hasattr(utils, removed), f"Unused training/legacy helper still present: {removed}"
