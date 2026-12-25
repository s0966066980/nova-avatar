# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import json

import pytest

from nova_core.utils import paths
from nova_render.catalog import list_avatar_characters
from nova_render.training_assets import publish

pytestmark = pytest.mark.avatar


def test_publication_is_idempotent_and_continuation_adds_a_new_version(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    avatars = tmp_path / "avatars"
    source = avatars / "musetalk_angela"
    source.mkdir(parents=True)
    (source / "avator_info.json").write_text('{"green_screen": true}')
    run = tmp_path / "before"
    for name in ("checkpoints", "idle/full_body_img", "idle/landmarks"):
        (run / name).mkdir(parents=True)
    for index in range(2):
        (run / f"idle/full_body_img/{index}.jpg").write_bytes(b"image")
        (run / f"idle/landmarks/{index}.lms").write_bytes(b"points")
    (run / "feather.mp4").write_bytes(b"preview")
    options = {"name": "angela", "avatar_id": source.name, "epochs": 60}
    (run / "checkpoints/last.pth").write_bytes(b"version 1")
    first = publish(run, options)
    assert publish(run, options) == first
    assert (avatars / first / "preview.mp4").read_bytes() == b"preview"
    assert json.loads((avatars / first / "avator_info.json").read_text())["idle_motion"]
    (run / "checkpoints/last.pth").write_bytes(b"version 2")
    second = publish(run, dict(options, epochs=100))
    assert first != second
    assert (avatars / first / "last.pth").read_bytes() == b"version 1"
    roles = [role for role in list_avatar_characters() if role["type"] == "feathertalk"]
    assert len(roles) == 2
    assert all(r["green_screen"] and r["has_preview"] for r in roles)
    # Continued training after the source avatar was deleted keeps its backdrop.
    (source / "avator_info.json").unlink()
    source.rmdir()
    third = publish(run, dict(options, epochs=120, green_screen=True))
    assert json.loads((avatars / third / "avator_info.json").read_text())["green_screen"]
