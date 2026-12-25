# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Publish a completed training job as an independent catalog entry."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from nova_core.utils.avatar_ids import is_safe_avatar_id
from nova_render.catalog import avatars_root, avatar_uses_green_screen, detect_avatar_type


def publish(folder: Path, options: dict) -> str:
    """Keep existing versions intact and make retries resolve to the same ID."""
    name = options["name"]
    source_id = options["avatar_id"]
    if not is_safe_avatar_id(name) or not is_safe_avatar_id(source_id):
        raise ValueError("無效的角色識別碼")
    root = avatars_root()
    root.mkdir(parents=True, exist_ok=True)
    checkpoint = folder / "checkpoints/last.pth"
    digest = hashlib.sha256()
    with checkpoint.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    key = f"{folder.name}:{options['epochs']}:{digest.hexdigest()}"
    version = 0
    for asset in root.glob(f"{name}_v*"):
        suffix = asset.name.removeprefix(f"{name}_v")
        if not suffix.isdecimal() or asset.is_symlink():
            continue
        version = max(version, int(suffix))
        metadata = asset / "avator_info.json"
        if metadata.is_file() and not metadata.is_symlink():
            try:
                info = json.loads(metadata.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(info, dict) and info.get("training_key") == key:
                return asset.name

    idle = folder / "idle"
    images = list((idle / "full_body_img").glob("*.jpg"))
    if len(images) < 2:
        raise ValueError("缺少待機素材")
    avatar_id = f"{name}_v{version + 1}"
    info = {
        "avatar_id": avatar_id,
        "engine": "feathertalk",
        # The source may be deleted by now; the job keeps the flag from its submission.
        "green_screen": (avatar_uses_green_screen(source_id)
                         if detect_avatar_type(root / source_id) else options.get("green_screen") is True),
        "idle_motion": True,
        "source_avatar_id": source_id,
        "training_key": key,
        "architecture": options.get("architecture", "feathertalk"),
        "epochs": options["epochs"],
    }
    # A hidden sibling prevents partial assets from appearing in the catalog.
    with TemporaryDirectory(dir=root, prefix=".publish-") as temp:
        staging = Path(temp) / avatar_id
        staging.mkdir()
        shutil.copyfile(checkpoint, staging / "last.pth")
        for directory, suffix in (("full_body_img", "jpg"), ("landmarks", "lms")):
            (staging / directory).mkdir()
            for index in range(len(images)):
                relative = Path(directory) / f"{index}.{suffix}"
                shutil.copyfile(idle / relative, staging / relative)
        preview = folder / "feather.mp4"
        if not preview.is_file():
            preview = folder / "idle.mp4"
        shutil.copyfile(preview, staging / "preview.mp4")
        (staging / "avator_info.json").write_text(json.dumps(info), encoding="utf-8")
        staging.rename(root / avatar_id)
    return avatar_id
