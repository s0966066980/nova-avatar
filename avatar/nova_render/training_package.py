# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Portable, versioned FeatherTalk deployment bundles."""

from __future__ import annotations

import hashlib
import json
import re
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile

import numpy as np
from PIL import Image

from nova_core.utils.avatar_ids import is_safe_avatar_id
from nova_render.catalog import avatars_root, detect_avatar_type

_MAX_BYTES = 2 * 1024**3
_LIMITS = {
    "avator_info.json": 65536,
    "manifest.json": 4 * 1024**2,
    "last.pth": 256 * 1024**2,
    "preview.mp4": 256 * 1024**2,
}


def _limit(name: str) -> int:
    if re.fullmatch(r"full_body_img/[0-9]{1,5}\.jpg", name):
        return 16 * 1024**2
    if re.fullmatch(r"landmarks/[0-9]{1,5}\.lms", name):
        return 65536
    return _LIMITS.get(name, 0)


def _metadata(info: dict, avatar_id: str) -> dict:
    if (
        not isinstance(info, dict)
        or not is_safe_avatar_id(avatar_id)
        or len(avatar_id) > 180
    ):
        raise ValueError("角色描述無效")
    return {
        "avatar_id": avatar_id,
        "engine": "feathertalk",
        "idle_motion": info.get("idle_motion") is True,
        "green_screen": info.get("green_screen") is True,
    }


def _deployment_weights(source: Path, target: Path) -> None:
    # Reject legacy archives and TorchScript before deserializing. Rebuild
    # with the installed model so no untrusted archive reaches inference.
    import torch
    from feathertalk.model import create_model, visual_model_config

    with ZipFile(source) as weights:
        if any(
            item.compress_type != ZIP_STORED
            or not re.fullmatch(
                r"[A-Za-z0-9_-]+/(data\.pkl|data/[0-9]+|byteorder|version|\.data/serialization_id|\.format_version|\.storage_alignment)",
                item.filename,
            )
            for item in weights.infolist()
        ):
            raise ValueError("角色權重格式不支援")
    checkpoint = torch.load(source, map_location="cpu", weights_only=True)
    config = checkpoint["model_config"]
    architecture = config["model_type"]
    if architecture not in ("feathertalk", "mobileone"):
        raise ValueError("角色權重架構不支援")
    model = create_model(architecture)
    if config != visual_model_config(model):
        raise ValueError("角色權重與本機模型版本不相容")
    model.load_state_dict(checkpoint["model"], strict=True)
    torch.save(
        {"model": model.state_dict(), "model_config": visual_model_config(model)},
        target,
    )


def export_avatar(avatar_id: str, destination: Path) -> None:
    if not is_safe_avatar_id(avatar_id):
        raise ValueError("無效的角色識別碼")
    root = avatars_root() / avatar_id
    if root.is_symlink() or detect_avatar_type(root) != "feathertalk":
        raise ValueError("請選擇 FeatherTalk 人物素材")
    if any(file.is_symlink() for file in root.rglob("*")):
        raise ValueError("人物素材包含連結")
    info = root / "avator_info.json"
    meta = _metadata(json.loads(info.read_text()) if info.exists() else {}, avatar_id)
    count = len(list((root / "full_body_img").glob("*.jpg")))
    if not 2 <= count <= 20000:
        raise ValueError("人物素材影格數無效")
    with TemporaryDirectory(dir=destination.parent) as tmp:
        staging = Path(tmp)
        try:
            _deployment_weights(root / "last.pth", staging / "last.pth")
        except Exception as exc:
            raise ValueError("請檢查 FeatherTalk 安裝及角色權重") from exc
        (staging / "avator_info.json").write_text(json.dumps(meta))
        files = [staging / "last.pth", staging / "avator_info.json"]
        if (root / "preview.mp4").is_file():
            files.append(root / "preview.mp4")
        for index in range(count):
            files.extend(
                [root / f"full_body_img/{index}.jpg", root / f"landmarks/{index}.lms"]
            )
        checksums = {}
        bundle = staging / "avatar.zip"
        with ZipFile(bundle, "w") as archive:
            for path in files:
                name = str(
                    path.relative_to(staging if path.parent == staging else root)
                )
                if not 0 < path.stat().st_size <= _limit(name):
                    raise ValueError("角色包檔案大小不符限制")
                if bundle.stat().st_size + path.stat().st_size > _MAX_BYTES:
                    raise ValueError("角色包超過 2 GiB")
                data = path.read_bytes()
                archive.writestr(name, data)
                checksums[name] = hashlib.sha256(data).hexdigest()
            archive.writestr(
                "manifest.json", json.dumps({"version": 1, "sha256": checksums})
            )
        if bundle.stat().st_size > _MAX_BYTES:
            raise ValueError("角色包超過 2 GiB")
        bundle.replace(destination)


def _unpack(archive: ZipFile, staging: Path) -> dict:
    names = set(archive.namelist())
    if len(names) != len(archive.infolist()) or len(names) > 40004:
        raise ValueError("角色包項目重複或過多")
    total = 0
    for item in archive.infolist():
        total += item.file_size
        if (
            not 0 < item.file_size <= _limit(item.filename)
            or total > _MAX_BYTES
            or stat.S_ISLNK(item.external_attr >> 16)
        ):
            raise ValueError("角色包包含未允許的項目")
    manifest = json.loads(archive.read("manifest.json"))
    if manifest["version"] != 1 or set(manifest["sha256"]) != names - {"manifest.json"}:
        raise ValueError("角色包清單或版本不符")
    count = sum(name.endswith(".jpg") for name in names)
    if not 2 <= count <= 20000 or count != sum(name.endswith(".lms") for name in names):
        raise ValueError("角色影格與關鍵點不符")
    for name, digest in manifest["sha256"].items():
        data = archive.read(name)
        if digest != hashlib.sha256(data).hexdigest():
            raise ValueError("角色包檔案校驗失敗")
        path = staging / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    size = None
    for index in range(count):
        with Image.open(staging / f"full_body_img/{index}.jpg", formats=["JPEG"]) as image:
            if image.width * image.height > 16_777_216 or (size and image.size != size):
                raise ValueError("角色影格尺寸過大或不一致")
            size = image.size
            image.load()
        points = np.loadtxt(staging / f"landmarks/{index}.lms")
        if points.shape != (110, 2) or not np.isfinite(points).all():
            raise ValueError("角色影格或關鍵點無效")
    info = json.loads((staging / "avator_info.json").read_text())
    return _metadata(info, info["avatar_id"])


def import_avatar(path: Path) -> str:
    root = avatars_root()
    root.mkdir(parents=True, exist_ok=True)
    if path.stat().st_size > _MAX_BYTES:
        raise ValueError("角色包超過 2 GiB")
    with TemporaryDirectory(dir=root, prefix=".import-") as temp:
        staging = Path(temp) / "role"
        staging.mkdir()
        try:
            with ZipFile(path) as archive:
                meta = _unpack(archive, staging)
            avatar_id = meta["avatar_id"]
            destination = root / avatar_id
            if destination.exists() or destination.is_symlink():
                raise ValueError("同名角色已存在")
            _deployment_weights(staging / "last.pth", staging / "last.pth")
            (staging / "avator_info.json").write_text(json.dumps(meta))
            staging.rename(destination)
            return avatar_id
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("角色包損壞或與本機 FeatherTalk 不相容") from exc
