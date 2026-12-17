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
