# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import json
from zipfile import ZipFile

import cv2
import numpy as np
import pytest
import torch

from nova_core.utils import paths
from nova_render.catalog import list_avatar_characters
from nova_render.training_package import export_avatar, import_avatar

pytestmark = pytest.mark.avatar


def test_import_rejects_unsafe_paths_and_preserves_catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    package = tmp_path / "unsafe.zip"
    with ZipFile(package, "w") as contents:
        contents.writestr("../other", b"data")
    with pytest.raises(ValueError):
        import_avatar(package)
    assert not (tmp_path / "other").exists()
    assert not list_avatar_characters()


def test_portable_avatar_roundtrip_and_collision(tmp_path, monkeypatch):
    model = pytest.importorskip("feathertalk.model")
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    source = tmp_path / "avatars/angela"
    (source / "full_body_img").mkdir(parents=True)
    (source / "landmarks").mkdir()
    meta = {
        "avatar_id": "angela",
        "engine": "feathertalk",
        "green_screen": True,
        "idle_motion": True,
    }
    (source / "avator_info.json").write_text(json.dumps(meta))
    for n in range(2):
        cv2.imwrite(
            str(source / f"full_body_img/{n}.jpg"),
            np.zeros((80, 80, 3), dtype=np.uint8),
        )
        np.savetxt(source / f"landmarks/{n}.lms", np.arange(220).reshape(110, 2) % 70)
    net = model.create_model("feathertalk")
    torch.save(
        {"model": net.state_dict(), "model_config": model.visual_model_config(net)},
        source / "last.pth",
    )
    package = tmp_path / "avatar.zip"
    export_avatar("angela", package)
    with pytest.raises(ValueError):
        import_avatar(package)
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "second")
    assert import_avatar(package) == "angela"
    result = list_avatar_characters()
    assert len(result) == 1 and result[0]["green_screen"]
    model.load_visual_model(str(tmp_path / "second/avatars/angela/last.pth"), "cpu")
