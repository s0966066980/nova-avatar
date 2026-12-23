# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""MuseTalk UNet weights an administrator can choose besides the original ones.

Each set is one folder, ``models/musetalk/weights/<id>/``, holding ``unet.pth``,
``musetalk.json`` and an optional ``info.json`` (``label``, ``description``).
The original weights stay in ``musetalkV15`` and have the empty id.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from nova_core.utils.avatar_ids import is_safe_avatar_id
from nova_core.utils.logging import logger
from nova_core.utils.paths import get_models_dir

ORIGINAL = {"id": "", "label": "MuseTalk 1.5（原始）", "description": "隨 Nova Avatar 安裝的官方權重"}
# What the renderer feeds the UNet; any other shape cannot work here.
INTERFACE = {"in_channels": 8, "out_channels": 4, "cross_attention_dim": 384}


def weights_root() -> Path:
    return get_models_dir() / "musetalk" / "weights"


def weights_files(weights_id: str) -> tuple[Path, Path]:
    """The UNet file and its configuration, or ``ValueError`` when unusable."""
    if not is_safe_avatar_id(weights_id):
        raise ValueError("無效的 MuseTalk 權重 ID")
    folder = weights_root() / weights_id
    unet, config = folder / "unet.pth", folder / "musetalk.json"
    if not unet.is_file() or not config.is_file():
        raise ValueError(f"MuseTalk 權重 {weights_id} 不完整或已移除")
    try:
        values = json.loads(config.read_text(encoding="utf-8"))
        matches = all(values.get(name) == value for name, value in INTERFACE.items())
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError(f"MuseTalk 權重 {weights_id} 的設定檔無法讀取") from exc
    if not matches:
        raise ValueError(f"MuseTalk 權重 {weights_id} 的輸入或輸出與 MuseTalk 不同")
    return unet, config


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
