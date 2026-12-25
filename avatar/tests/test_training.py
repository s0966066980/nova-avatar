# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import cv2
import numpy as np
import pytest

from nova_render.training import prepare

pytestmark = pytest.mark.avatar


def test_rejects_wrong_fps_before_launching_preprocessing(tmp_path):
    video = cv2.VideoWriter(
        str(tmp_path / "train.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 24, (32, 32)
    )
    for _ in range(3):
        video.write(np.zeros((32, 32, 3), dtype=np.uint8))
    video.release()
    with pytest.raises(ValueError, match="25 FPS"):
        prepare(tmp_path)
    assert not (tmp_path / "dataset").exists()


def test_train_recovers_last_valid_epoch_after_interrupted_save(tmp_path, monkeypatch):
    import sys
    import torch
    from nova_render.training import train

    # Emulate the external CLI and its checkpoint format without loading CUDA.
    root = tmp_path / "feathertalk"
    utilities = root / "data_utils"
    utilities.mkdir(parents=True)
    for name in (
        "process.py",
        "scrfd_2.5g_kps.onnx",
        "checkpoint_epoch_335.pth.tar",
        "mean_face.txt",
    ):
        (utilities / name).touch()
    (root / "__init__.py").touch()
    monkeypatch.delitem(sys.modules, "feathertalk", raising=False)
    monkeypatch.syspath_prepend(str(tmp_path))
    (root / "train.py").write_text("""
import sys
from pathlib import Path
from shutil import copyfile
def arg(name):
    return sys.argv[sys.argv.index(name) + 1]
if arg('--batchsize') == '8':
    raise RuntimeError('CUDA out of memory')
assert arg('--resume').endswith('last.pth')
assert arg('--model') == 'mobileone'
assert arg('--epochs') == '10'
print('Epoch 10/10: 100%|***| 8992/8998 [loss=0.200, full=0.01]')
print('Epoch 10/10: 100%|***| 8998/8998 [loss=0.325, full=0.01]')
copyfile('fixture.pth', Path(arg('--save_dir')) / '9.pth')
""")
    state = {
        "model": {"layer": torch.zeros(2)},
        "model_config": {"model_type": "mobileone", "reparameterized": False},
        "optimizer": {"param_groups": [{}]},
    }
    torch.save(dict(state, epoch=9), root / "fixture.pth")
    checkpoints = tmp_path / "checkpoints"
    checkpoints.mkdir()
    torch.save(dict(state, epoch=4), checkpoints / "4.pth")
    (checkpoints / "7.pth").write_bytes(b"PK")
    video = cv2.VideoWriter(
        str(tmp_path / "train.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 25, (32, 32)
    )
    for _ in range(3):
        video.write(np.zeros((32, 32, 3), dtype=np.uint8))
    video.release()
    dataset = tmp_path / "dataset"
    (dataset / "full_body_img").mkdir(parents=True)
    (dataset / "landmarks").mkdir()
    for index in range(3):
        (dataset / "full_body_img" / f"{index}.jpg").write_bytes(b"frame")
        (dataset / "landmarks" / f"{index}.lms").write_text("1 2\n" * 110)
    np.save(dataset / "aud_hu.npy", np.ones((3, 2, 1024)))
    events = []
    options = {"architecture": "mobileone", "epochs": 10, "batch_size": 8}
    result = train(tmp_path, options, lambda **event: events.append(event), lambda: "")
    assert result == "completed"
    assert events[0]["batch_size"] == 4
    assert {"epoch": 10, "loss": 0.325} in events
    assert events[-1] == {"checkpoint": 10}
    assert torch.load(checkpoints / "last.pth", weights_only=True)["epoch"] == 9


def test_frames_of_an_odd_sized_video_are_cropped_to_even_dimensions(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from nova_render import builder

    # OpenCV's writer rounds odd sizes itself, so the source video is a stand-in.
    frames = iter([(True, np.zeros((27, 33, 3), dtype=np.uint8)), (False, None)])
    monkeypatch.setattr(builder.cv2, "VideoCapture", lambda _path: SimpleNamespace(
        isOpened=lambda: True, read=lambda: next(frames), release=lambda: None))
    assert builder.extract_frames(tmp_path / "odd.mp4", tmp_path / "frames") == 1
    assert cv2.imread(str(tmp_path / "frames/00000000.png")).shape == (26, 32, 3)


def test_a_killed_backend_takes_its_training_process_along(tmp_path):
    import subprocess
    import sys
    import time
    from pathlib import Path

    backend = subprocess.Popen([sys.executable, "-c", (
        "import sys; from pathlib import Path; from nova_render.training import _run;"
        "root = Path(sys.argv[1]);"
        "_run(['-c', 'import os, pathlib, time;"
        "pathlib.Path(\"pid.tmp\").write_text(str(os.getpid()));"
        "os.rename(\"pid.tmp\", \"pid\"); time.sleep(60)'], root, root / 'log', lambda: '')"
    ), str(tmp_path)])
    try:
        deadline = time.monotonic() + 20
        while not (tmp_path / "pid").exists():
            assert time.monotonic() < deadline and backend.poll() is None
            time.sleep(0.05)
        child = Path("/proc") / (tmp_path / "pid").read_text()
        assert child.exists()
    finally:
        backend.kill()
        backend.wait()

    def running():
        try:
            return (child / "stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            return False

    deadline = time.monotonic() + 5
    while running():
        assert time.monotonic() < deadline, "the training process outlived the backend"
        time.sleep(0.05)


@pytest.mark.parametrize("detector, width", [("s3fd", 1), ("anime", 20)])
def test_preprocessing_finds_faces_with_the_chosen_detector(tmp_path, monkeypatch, detector, width):
    import sys
    from nova_render import training

    # Stand-in tools: every landmark is the width of the face box they were given.
    root = tmp_path / "feathertalk"
    (root / "data_utils").mkdir(parents=True)
    for name in ("__init__.py", "train.py", "data_utils/scrfd_2.5g_kps.onnx",
                 "data_utils/checkpoint_epoch_335.pth.tar", "data_utils/mean_face.txt"):
        (root / name).touch()
    (root / "data_utils/get_landmark.py").write_text("""
import numpy as np
class SCRFD:
    def __init__(self, *args, **kwargs): pass
    def detect(self, image):
        return np.array([[0, 0, 1, 1]]), [0], np.zeros((1, 5, 2))
class Landmark:
    def __init__(self): self.model = SCRFD('x.onnx', confThreshold=0.1)
    def detect(self, image):
        boxes, indices, _ = self.model.detect(image)
        return boxes[indices[0]]
""")
    (root / "data_utils/process.py").write_text("""
import cv2
from pathlib import Path
def extract_images(video):
    folder = Path(video).parent / 'full_body_img'
    folder.mkdir()
    capture = cv2.VideoCapture(video)
    for index in range(3):
        cv2.imwrite(str(folder / f'{index}.jpg'), capture.read()[1])
def get_landmark(video, target):
    from get_landmark import Landmark
    faces = Landmark()
    for index in range(3):
        width = faces.detect(cv2.imread(f'{Path(video).parent}/full_body_img/{index}.jpg'))[2]
        Path(target, f'{index}.lms').write_text(f'{width} 0\\n' * 110)
""")
    # The child imports this in place of onnxruntime and the optional model.
    (root / "data_utils/onnxruntime.py").write_text("""
import numpy as np
from types import SimpleNamespace
class SessionOptions: pass
class InferenceSession:
    def __init__(self, *args, **kwargs): pass
    def get_inputs(self): return [SimpleNamespace(name='x')]
    def run(self, _outputs, inputs):
        # A 200-pixel face on the 640 canvas is 20 pixels in the 64-pixel frame.
        return [np.array([[[320], [320], [200], [200], [0.9]]], dtype=np.float32)]
""")
    monkeypatch.delitem(sys.modules, "feathertalk", raising=False)
    monkeypatch.syspath_prepend(str(tmp_path))
    video = cv2.VideoWriter(
        str(tmp_path / "idle.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 25, (64, 64)
    )
    for _ in range(3):
        video.write(np.zeros((64, 64, 3), dtype=np.uint8))
    video.release()
    assert training.prepare_idle(tmp_path, face_detector=detector) == "completed"
    assert np.loadtxt(tmp_path / "idle/landmarks/2.lms")[0, 0] == width
