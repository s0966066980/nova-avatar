# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest


def test_list_face_detectors_reports_availability_and_download_command(tmp_path, monkeypatch):
    from src.avatars import face_detectors

    monkeypatch.setattr(face_detectors, "get_models_dir", lambda: tmp_path)

    detectors = face_detectors.list_face_detectors()
    assert [item["id"] for item in detectors] == ["s3fd", "anime"]
    assert detectors[0]["available"] is True
    assert detectors[0]["reason"] == ""
    assert detectors[1]["available"] is False
    assert "bash scripts/ops/download_musetalk_weights.sh --anime-face" in detectors[1]["reason"]

    model_file = tmp_path / "musetalk" / "anime-face" / "face_detect_v1.4_s" / "model.onnx"
    model_file.parent.mkdir(parents=True)
    model_file.write_bytes(b"fake-onnx")
    assert face_detectors.anime_model_path() == model_file

    detectors = face_detectors.list_face_detectors()
    assert detectors[1]["available"] is True
    assert detectors[1]["reason"] == ""


def test_smooth_boxes_removes_jitter_and_preserves_shape_and_types():
    from src.avatars.face_detectors import smooth_boxes

    jittery = [(100, 30 if i == 20 else 50, 200, 180) for i in range(40)]
    smoothed = smooth_boxes(jittery)
    assert len(smoothed) == len(jittery)
    assert all(isinstance(box, tuple) and len(box) == 4 for box in smoothed)
    assert all(type(coord) is int for box in smoothed for coord in box)
    assert set(smoothed) == {(100, 50, 200, 180)}

    moving = [(100 + i, 50, 200 + i, 180) for i in range(100)]
    assert smooth_boxes(moving)[20:80] == moving[20:80]


@pytest.mark.parametrize("score, found", [(0.9, 1), (0.2, 0)])
def test_anime_face_detector_letterboxes_filters_and_unscales_best_box(monkeypatch, score, found):
    import onnxruntime
    from src.avatars.face_detectors import AnimeFaceDetector

    captured = {}

    class FakeSession:
        def __init__(self, model_path, options, providers):
            captured["model_path"] = model_path
            captured["providers"] = providers

        def get_inputs(self):
            return [type("Input", (), {"name": "images"})()]

        def run(self, _outputs, feeds):
            batch = feeds["images"]
            assert batch.shape == (1, 3, 640, 640)
            assert batch.dtype == np.float32
            # Top half contains resized white frame (255/255 = 1.0); bottom half is 114 letterbox padding.
            assert np.allclose(batch[0, :, :320, :], 1.0)
            assert np.allclose(batch[0, :, 320:, :], 114 / 255)
            # cx, cy, w, h, score for two candidates in 640px input space.
            return [np.array([[[10, 320], [10, 160], [4, 100], [4, 80], [0.1, score]]], np.float32)]

    monkeypatch.setattr(onnxruntime, "InferenceSession", FakeSession)
    image = np.full((640, 1280, 3), 255, np.uint8)
    faces = AnimeFaceDetector().detect_from_image(image)
    assert captured["providers"] == ["CPUExecutionProvider"]
    assert captured["model_path"].endswith("musetalk/anime-face/face_detect_v1.4_s/model.onnx")
    assert len(faces) == found
    if found:
        assert faces[0][:4].tolist() == [540, 240, 740, 400]
        assert faces[0][4] == pytest.approx(score)


def test_preprocessing_anime_uses_zero_margins_skips_pose_runtime_and_smooths(tmp_path, monkeypatch):
    from src.avatars import face_detectors
    from src.avatars.musetalk.utils import preprocessing

    paths = []
    for index in range(40):
        path = tmp_path / f"{index:08d}.png"
        assert cv2.imwrite(str(path), np.zeros((240, 320, 3), np.uint8))
        paths.append(str(path))
    calls = iter(range(40))

    class Detector:
        def detect_from_image(self, _image):
            index = next(calls)
            if index == 7:
                return []
            return [np.array([100, 30 if index == 20 else 50, 200, 180, 0.99])]

    def unused():
        raise AssertionError("S3FD and mmpose must not be used for anime face detection")

    monkeypatch.setattr(face_detectors, "AnimeFaceDetector", Detector)
    monkeypatch.setattr(preprocessing, "_face_detector", unused)
    monkeypatch.setattr(preprocessing, "_pose_runtime", unused)

    coordinates, frames, _, _ = preprocessing._process_frames(paths, 5, face_detector="anime")
    assert len(frames) == 40
    assert coordinates.pop(7) == preprocessing.coord_placeholder
    assert set(coordinates) == {(100, 55, 200, 180)}

    calls = iter(range(1))
    coords_single, _ = preprocessing.get_landmark_and_bbox([paths[0]], 5, "anime")
    assert coords_single == [(100, 55, 200, 180)]


def test_build_character_validates_and_records_face_detector(tmp_path, monkeypatch):
    import json
    import torch
    from src.avatars import builder, face_detectors

    models_dir = tmp_path / "models"
    avatars_dir = tmp_path / "avatars"
    avatars_dir.mkdir()
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-video")

    monkeypatch.setattr(face_detectors, "get_models_dir", lambda: models_dir)
    monkeypatch.setattr(builder, "avatars_root", lambda: avatars_dir)

    with pytest.raises(builder.BuildError, match="不支援的臉部偵測器"):
        builder.build_character("musetalk", video, "demo_unknown", face_detector="unknown")

    with pytest.raises(builder.BuildError, match="--anime-face"):
        builder.build_character("musetalk", video, "demo_missing", face_detector="anime")

    model_file = models_dir / "musetalk" / "anime-face" / "face_detect_v1.4_s" / "model.onnx"
    model_file.parent.mkdir(parents=True)
    model_file.write_bytes(b"fake-onnx")

    frame = np.full((256, 256, 3), 120, np.uint8)
    seen = {}

    class StubVAE:
        def get_latents_for_unet(self, _crop):
            return torch.zeros((1, 8, 32, 32), dtype=torch.float16)

    class StubFaceParsing:
        def __init__(self, **_kwargs):
            pass

    def fake_extract(_video_path, dest_dir, **_kwargs):
        dest_dir.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(dest_dir / "00000000.png"), frame)
        return 1

    def fake_landmark(img_paths, bbox_shift, face_detector="s3fd"):
        seen["face_detector"] = face_detector
        return [(0, 0, 200, 200)], [frame]

    with (
        patch.object(builder, "extract_frames", side_effect=fake_extract),
        patch.object(builder, "_musetalk_vae", return_value=StubVAE()),
        patch(
            "src.avatars.musetalk.utils.preprocessing.get_landmark_and_bbox",
            side_effect=fake_landmark,
        ),
        patch("src.avatars.musetalk.utils.face_parsing.FaceParsing", StubFaceParsing),
        patch(
            "src.avatars.musetalk.utils.blending.get_image_prepare_material",
            return_value=(np.zeros((256, 256), np.uint8), (0, 0, 200, 200)),
        ),
    ):
        result = builder.build_character("musetalk", video, "demo_anime", face_detector="anime")

    assert result["avatar_id"] == "demo_anime"
    assert seen["face_detector"] == "anime"
    info = json.loads((avatars_dir / "demo_anime" / "avator_info.json").read_text(encoding="utf-8"))
    assert info["face_detector"] == "anime"


def test_start_import_job_validates_face_detector_before_spawning_thread(tmp_path, monkeypatch):
    import threading
    from src.avatars import face_detectors
    from src.server import import_jobs
    from src.server.runtime_settings import SettingsError

    models_dir = tmp_path / "models"
    monkeypatch.setattr(face_detectors, "get_models_dir", lambda: models_dir)

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-video")

    thread_started = []
    real_thread = threading.Thread

    class GuardThread(real_thread):
        def start(self):
            thread_started.append(True)
            super().start()

    monkeypatch.setattr(import_jobs.threading, "Thread", GuardThread)

    with pytest.raises(SettingsError) as exc_unknown:
        import_jobs.start_import_job(
            engine="musetalk",
            video_path=video,
            original_name="clip.mp4",
            face_detector="unknown",
        )
    assert exc_unknown.value.status == 400
    assert thread_started == []

    with pytest.raises(SettingsError) as exc_missing:
        import_jobs.start_import_job(
            engine="musetalk",
            video_path=video,
            original_name="clip.mp4",
            face_detector="anime",
        )
    assert exc_missing.value.status == 400
    assert "--anime-face" in exc_missing.value.message
    assert thread_started == []

    model_file = models_dir / "musetalk" / "anime-face" / "face_detect_v1.4_s" / "model.onnx"
    model_file.parent.mkdir(parents=True)
    model_file.write_bytes(b"fake-onnx")

    seen = {}
    done = threading.Event()

    def fake_build(*_args, **kwargs):
        seen["face_detector"] = kwargs.get("face_detector")
        done.set()
        return {"type": "musetalk", "avatar_id": "ok", "frames": 1}

    monkeypatch.setattr(import_jobs, "build_character", fake_build)
    monkeypatch.setattr(import_jobs, "uploads_dir", lambda: tmp_path / "uploads")

    job = import_jobs.start_import_job(
        engine="musetalk",
        video_path=video,
        original_name="clip.mp4",
        avatar_id="demo_job_anime",
        face_detector="anime",
    )
    assert done.wait(timeout=5)
    for _ in range(50):
        if not import_jobs.import_in_progress():
            break
        threading.Event().wait(0.01)
    assert job.avatar_id == "demo_job_anime"
    assert seen["face_detector"] == "anime"
    assert len(thread_started) == 1


def test_download_script_anime_face_check_and_isolation(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts" / "ops" / "download_musetalk_weights.sh"
    env = {**os.environ, "NOVA_AVATAR_MODELS_DIR": str(tmp_path)}

    # Missing model fails --anime-face --check and does not create unrelated weight dirs.
    missing = subprocess.run(
        ["bash", str(script), "--anime-face", "--check"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert missing.returncode != 0
    assert "face_detect_v1.4_s/model.onnx" in (missing.stdout + missing.stderr)
    assert not (tmp_path / "sd-vae").exists()
    assert not (tmp_path / "musetalk" / "whisper").exists()

    # Wrong SHA-256 fails --anime-face --check.
    model_file = tmp_path / "musetalk" / "anime-face" / "face_detect_v1.4_s" / "model.onnx"
    model_file.parent.mkdir(parents=True)
    model_file.write_bytes(b"corrupted-model")
    mismatch = subprocess.run(
        ["bash", str(script), "--anime-face", "--check"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert mismatch.returncode != 0
    assert "sha256" in (mismatch.stdout + mismatch.stderr).lower()

    # Pinned source metadata and default opt-out isolation.
    text = script.read_text(encoding="utf-8")
    assert "deepghs/anime_face_detection" in text
    assert "784dc4c0bb692351ddcdbe6131a050b17d3025d5" in text
    assert "403b5bc93b6ff789b7d183418df4a1364049bac00c24acd927604a7ff6891483" in text

    # Default jobs list must never download anime_face_detection.
    default_block = text.split("jobs = [", 1)[1].split("]", 1)[0]
    assert "anime_face_detection" not in default_block
    assert "face_detect_v1.4_s" not in default_block


def test_download_script_anime_face_only_fetches_pinned_revision_and_verifies_hash(tmp_path):
    import json
    import sys

    script = Path(__file__).resolve().parents[1] / "scripts" / "ops" / "download_musetalk_weights.sh"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    calls_json = tmp_path / "calls.json"
    stub_py = tmp_path / "stub_uv.py"
    stub_py.write_text(
        f"""import json, sys, types
from pathlib import Path

args = sys.argv[1:]
if args[:2] == ["run", "python"]:
    args = args[2:]
if args and args[0] == "-":
    args = args[1:]
code = sys.stdin.read()
calls = []
fake_hub = types.ModuleType("huggingface_hub")

def snapshot_download(**kwargs):
    calls.append(kwargs)
    if kwargs.get("repo_id") == "deepghs/anime_face_detection":
        target = Path(kwargs["local_dir"]) / "face_detect_v1.4_s" / "model.onnx"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fake-anime-onnx")

fake_hub.snapshot_download = snapshot_download
sys.modules["huggingface_hub"] = fake_hub
sys.argv = ["-"] + args
exec(compile(code, "<download>", "exec"), {{"__name__": "__main__"}})
Path({str(calls_json)!r}).write_text(json.dumps(calls), encoding="utf-8")
""",
        encoding="utf-8",
    )
    fake_uv = fake_bin / "uv"
    fake_uv.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" "{stub_py}" "$@"\n', encoding="utf-8")
    fake_uv.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "NOVA_AVATAR_MODELS_DIR": str(tmp_path / "models"),
    }

    # --anime-face downloads only pinned anime model, then fails exact SHA-256 verification.
    res = subprocess.run(
        ["bash", str(script), "--anime-face"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "sha256" in (res.stdout + res.stderr).lower()
    calls = json.loads(calls_json.read_text(encoding="utf-8"))
    assert calls == [
        {
            "repo_id": "deepghs/anime_face_detection",
            "revision": "784dc4c0bb692351ddcdbe6131a050b17d3025d5",
            "local_dir": str(tmp_path / "models" / "musetalk" / "anime-face"),
            "allow_patterns": ["face_detect_v1.4_s/model.onnx"],
        }
    ]
    assert not (tmp_path / "models" / "sd-vae").exists()
    assert not (tmp_path / "models" / "musetalk" / "whisper").exists()






