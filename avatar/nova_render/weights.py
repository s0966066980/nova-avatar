# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""MuseTalk UNet weights an administrator can choose besides the original ones.

Each set is one folder, ``models/musetalk/weights/<id>/``, holding ``unet.pth``,
``musetalk.json`` and an optional ``info.json`` (``label``, ``description``).
The original weights stay in ``musetalkV15`` and have the empty id.
"""
from __future__ import annotations

import inspect
import json
import re
import shutil
from importlib.metadata import version
from pathlib import Path
from typing import Any
from uuid import uuid4

from nova_core.utils.avatar_ids import is_safe_avatar_id
from nova_core.utils.files import TRASH_DIR, move_to_trash
from nova_core.utils.logging import logger
from nova_core.utils.paths import get_models_dir

ORIGINAL = {"id": "", "label": "MuseTalk 1.5（原始）", "description": "隨 Nova Avatar 安裝的官方權重"}
# What the renderer feeds the UNet; any other shape cannot work here.
INTERFACE = {"in_channels": 8, "out_channels": 4, "cross_attention_dim": 384}
# Older versions can run code from a crafted file even with weights_only=True
# (CVE-2025-32434, CVE-2026-24747), and the console has no login.
UPLOAD_MIN_TORCH = (2, 10)


def weights_root() -> Path:
    return get_models_dir() / "musetalk" / "weights"


def uploads_allowed() -> bool:
    """Whether the installed PyTorch is safe for weights sent over the network."""
    major, minor = version("torch").split(".")[:2]
    return (int(major), int(minor)) >= UPLOAD_MIN_TORCH


def staging_dir() -> Path:
    """A new folder for an upload; its leading dot keeps it out of the list."""
    if not uploads_allowed():
        raise ValueError("目前的 PyTorch 版本有安全漏洞，已停用網頁上傳。請在主機上將可信來源的檔案放進 models/musetalk/weights/。")
    folder = weights_root() / f".upload-{uuid4().hex[:12]}"
    folder.mkdir(parents=True)
    return folder


def discard_staging(folder: Path) -> None:
    shutil.rmtree(folder, ignore_errors=True)


def install_weights(staging: Path, weights_id: str, description: str = "") -> None:
    """Publish an uploaded ``unet.pth`` and ``musetalk.json``; never replaces a set."""
    if not is_safe_avatar_id(weights_id):
        raise ValueError("權重名稱只能使用英文、數字、.、- 和 _，且須以英文或數字開頭")
    target = weights_root() / weights_id
    if target.exists():
        raise ValueError(f"MuseTalk 權重 {weights_id} 已存在")
    unet, config = staging / "unet.pth", staging / "musetalk.json"
    if not unet.is_file() or not unet.stat().st_size or not config.is_file():
        raise ValueError("請選擇 unet.pth 與 musetalk.json")
    _check_config(config, weights_id)
    if description:
        (staging / "info.json").write_text(
            json.dumps({"description": description}, ensure_ascii=False), encoding="utf-8")
    staging.rename(target)


def delete_weights(weights_id: str) -> None:
    """Move a set into the recycle bin; the original weights have no id to name."""
    folder = weights_root() / weights_id
    if not is_safe_avatar_id(weights_id) or not folder.is_dir():
        raise ValueError("找不到這組 MuseTalk 權重")
    move_to_trash(folder, weights_root() / TRASH_DIR, name=f"{weights_id}-{uuid4().hex[:12]}")


def list_archived_weights() -> list[dict[str, str]]:
    root = weights_root() / TRASH_DIR
    items = []
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        match = re.fullmatch(r"(.+)-[0-9a-f]{12}", folder.name)
        if match and is_safe_avatar_id(match[1]) and folder.is_dir() and not folder.is_symlink():
            items.append({"archive_name": folder.name, "id": match[1]})
    return items


def _archived(archive_name: str) -> tuple[Path, str]:
    """A recycle-bin entry and its id; only listed names ever become paths."""
    for item in list_archived_weights():
        if item["archive_name"] == archive_name:
            return weights_root() / TRASH_DIR / archive_name, item["id"]
    raise ValueError("回收桶中找不到這組 MuseTalk 權重")


def restore_weights(archive_name: str) -> None:
    source, weights_id = _archived(archive_name)
    target = weights_root() / weights_id
    if target.exists():
        raise ValueError(f"MuseTalk 權重 {weights_id} 已存在，無法復原")
    source.rename(target)


def purge_weights(archive_name: str) -> None:
    """Permanently erase one recycle-bin entry."""
    shutil.rmtree(_archived(archive_name)[0])


def weights_files(weights_id: str) -> tuple[Path, Path]:
    """The UNet file and its configuration, or ``ValueError`` when unusable."""
    if not is_safe_avatar_id(weights_id):
        raise ValueError("無效的 MuseTalk 權重 ID")
    folder = weights_root() / weights_id
    unet, config = folder / "unet.pth", folder / "musetalk.json"
    if not unet.is_file() or not config.is_file():
        raise ValueError(f"MuseTalk 權重 {weights_id} 不完整或已移除")
    _check_config(config, weights_id)
    return unet, config


def _fits(value: Any, limit: Any) -> bool:
    """Whether ``value`` equals ``limit`` or only makes the model smaller."""
    if isinstance(limit, (list, tuple)):
        return isinstance(value, list) and len(value) == len(limit) and all(map(_fits, value, limit))
    return value == limit or (type(value) is int and type(limit) is int and 1 <= value <= limit)


def _within_original(values: dict[str, Any]) -> bool:
    """The file builds the model, so no setting may make it larger than MuseTalk's."""
    from diffusers import UNet2DConditionModel

    # The original configuration is diffusers' defaults apart from these.
    limits = {name: parameter.default for name, parameter in
              inspect.signature(UNet2DConditionModel.__init__).parameters.items()}
    limits.update(INTERFACE, sample_size=64)
    # One depth may also be given per block.
    if isinstance(values.get("layers_per_block"), list):
        limits["layers_per_block"] = [limits["layers_per_block"]] * len(limits["block_out_channels"])
    return all(name.startswith("_") or (name in limits and _fits(value, limits[name]))
               for name, value in values.items())


def _check_config(config: Path, weights_id: str) -> None:
    try:
        values = json.loads(config.read_text(encoding="utf-8"))
        matches = all(values.get(name) == value for name, value in INTERFACE.items())
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError(f"MuseTalk 權重 {weights_id} 的設定檔無法讀取") from exc
    if not matches:
        raise ValueError(f"MuseTalk 權重 {weights_id} 的輸入或輸出與 MuseTalk 不同")
    if not _within_original(values):
        raise ValueError(f"MuseTalk 權重 {weights_id} 的模型架構超出 MuseTalk")


def list_weights() -> list[dict[str, Any]]:
    items = [dict(ORIGINAL)]
    root = weights_root()
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if not folder.is_dir() or not is_safe_avatar_id(folder.name):
            continue
        try:
            weights_files(folder.name)
        except ValueError as exc:
            logger.warning("%s", exc)
            continue
        try:
            info = json.loads((folder / "info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = {}
        info = info if isinstance(info, dict) else {}
        items.append({
            "id": folder.name,
            "label": str(info.get("label") or folder.name)[:80],
            "description": str(info.get("description") or "")[:300],
        })
    return items
