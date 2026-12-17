# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""掃描本地數字人素材，判斷引擎型別與預覽圖。"""
from __future__ import annotations

from importlib.util import find_spec

import json
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from nova_core.utils.avatar_ids import is_safe_avatar_id
from nova_core.utils.paths import get_data_dir, get_models_dir
from nova_core.utils.files import move_to_trash

ENGINE_META: Dict[str, Dict[str, str]] = {
    "musetalk": {
        "label": "MuseTalk (Supported / Commercial)",
        "description": "MIT code；高質量唇形同步，模型與依賴需另行核對授權",
    },
    "feathertalk": {
        "label": "FeatherTalk",
        "description": "使用角色專屬權重即時驅動唇形，需要預處理影格與關鍵點",
    },
}

ENGINE_ORDER = list(ENGINE_META.keys())
IMPORTABLE_ENGINES = ("musetalk",)
# The fixed-frame test engine: selected with ``model.type: fake`` in the
# config, so it is neither in ENGINE_META (the console's engine list) nor
# backed by any weights or avatar files.
FAKE_ENGINE = "fake"
# The existing project trial asset has a verified uniform green backdrop. Keep
# its files untouched; newly imported assets declare this in avator_info.json.
CURRENT_GREEN_SCREEN_AVATAR_ID = "musetalk_avatar"


def avatars_root() -> Path:
    return get_data_dir() / "avatars"


def stays_inside(root: Path, *paths: Path) -> bool:
    """True when every path resolves to a location under ``root`` (symlinks followed)."""
    base = root.resolve()
    return all(path.resolve().is_relative_to(base) for path in paths)


def detect_avatar_type(avatar_dir: Path) -> Optional[str]:
    """根據目錄內容判斷數字人引擎，無法判斷時回退到目錄名字首。"""
    if not avatar_dir.is_dir():
        return None

    if (avatar_dir / "latents.pt").exists() and (avatar_dir / "mask").is_dir():
        return "musetalk"

    if (
        not avatar_dir.is_symlink()
        and (avatar_dir / "last.pth").is_file()
        and (avatar_dir / "full_body_img" / "0.jpg").is_file()
        and (avatar_dir / "landmarks" / "0.lms").is_file()
        and stays_inside(
            avatar_dir,
            avatar_dir / "last.pth",
            avatar_dir / "full_body_img",
            avatar_dir / "landmarks",
        )
    ):
        return "feathertalk"

    if avatar_dir.name.lower().startswith("musetalk"):
        return "musetalk"
    return None


def find_preview_image(avatar_dir: Path) -> Optional[Path]:
    """優先用 full_imgs 第一幀，其次任意常見圖片。"""
    candidates: List[Path] = []
    full_imgs = avatar_dir / "full_imgs"
    if full_imgs.is_dir():
        candidates.extend(full_imgs.glob("*.[Pp][Nn][Gg]"))
        candidates.extend(full_imgs.glob("*.[Jj][Pp][Gg]"))
        candidates.extend(full_imgs.glob("*.[Jj][Pp][Ee][Gg]"))
    if not candidates and (avatar_dir / "full_body_img" / "0.jpg").is_file():
        return avatar_dir / "full_body_img" / "0.jpg"
    if not candidates:
        for pattern in ("*.png", "*.jpg", "*.jpeg", "full_imgs/*.png"):
            candidates.extend(avatar_dir.glob(pattern))
    if not candidates:
        return None

    def sort_key(path: Path):
        stem = path.stem
        return (0, int(stem)) if stem.isdigit() else (1, stem)

    return sorted(candidates, key=sort_key)[0]


def _read_avatar_info(avatar_dir: Path) -> Dict[str, Any]:
    info_path = avatar_dir / "avator_info.json"
    if not info_path.exists():
        return {}
    try:
        return json.loads(info_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def avatar_uses_green_screen(avatar_id: str) -> bool:
    """Only explicitly marked assets are keyed against stage backgrounds.

    The flag belongs to the asset, so any engine's avatar may carry it; only
    the legacy trial asset gets a default, and only as a MuseTalk avatar.
    """
    if not is_safe_avatar_id(avatar_id):
        return False
    avatar_dir = avatars_root() / avatar_id
    engine = detect_avatar_type(avatar_dir)
    if avatar_dir.is_symlink() or engine is None:
        return False
    info = _read_avatar_info(avatar_dir)
    default = engine == "musetalk" and avatar_id == CURRENT_GREEN_SCREEN_AVATAR_ID
    return info.get("green_screen", default) is True


def archive_avatar(avatar_id: str) -> Path:
    """Remove an inactive avatar from the catalog while keeping a restorable copy."""
    if not is_safe_avatar_id(avatar_id):
        raise ValueError("無效的角色 ID")
    source = avatars_root() / avatar_id
    if source.is_symlink() or not source.is_dir() or detect_avatar_type(source) is None:
        raise ValueError("找不到數字人")
    return move_to_trash(source, avatars_root() / ".deleted", name=f"{avatar_id}-{uuid.uuid4().hex[:12]}")


def list_archived_avatars() -> List[Dict[str, str]]:
    archive_root = avatars_root() / ".deleted"
    if not archive_root.is_dir():
        return []
    items = []
    for child in sorted(archive_root.iterdir(), key=lambda path: path.name):
        avatar_id, separator, suffix = child.name.rpartition("-")
        if (separator and is_safe_avatar_id(avatar_id) and len(suffix) == 12
                and all(character in "0123456789abcdef" for character in suffix)
                and child.is_dir() and not child.is_symlink()):
            items.append({"archive_name": child.name, "avatar_id": avatar_id})
    return items


def restore_avatar(archive_name: str) -> str:
    archived = next(
        (item for item in list_archived_avatars() if item["archive_name"] == archive_name),
        None,
    )
    if archived is None:
        raise ValueError("找不到封存的數字人")
    avatar_id = archived["avatar_id"]
    destination = avatars_root() / avatar_id
    if destination.exists() or destination.is_symlink():
        raise ValueError("同名數字人已存在，無法復原")
    shutil.move(str(avatars_root() / ".deleted" / archive_name), str(destination))
    return avatar_id


def delete_archived_avatar(archive_name: str) -> str:
    """Permanently remove one validated avatar directory from the local recycle bin."""
    archived = next(
        (item for item in list_archived_avatars() if item["archive_name"] == archive_name),
        None,
    )
    if archived is None:
        raise ValueError("找不到封存的數字人")
    source = avatars_root() / ".deleted" / archive_name
    if source.is_symlink() or not source.is_dir():
        raise ValueError("找不到封存的數字人")
    shutil.rmtree(source)
    return archived["avatar_id"]


def list_avatar_characters() -> List[Dict[str, Any]]:
    root = avatars_root()
    if not root.is_dir():
        return []

    characters: List[Dict[str, Any]] = []
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        engine = detect_avatar_type(child)
        if not engine:
            continue
        info = _read_avatar_info(child)
        preview = find_preview_image(child)
        characters.append(
            {
                "id": child.name,
                "type": engine,
                "label": info.get("avatar_id") or child.name,
                "green_screen": avatar_uses_green_screen(child.name),
                "has_preview": preview is not None,
                "preview_url": f"/api/avatars/{child.name}/preview" if preview else None,
            }
        )
    return characters


def engine_ready(engine: str, characters: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """判斷某引擎是否具備權重 + 至少一套角色素材。"""
    characters = characters if characters is not None else list_avatar_characters()
    has_character = any(item["type"] == engine for item in characters)
    weights_ok, reason = _engine_weights_ready(engine)
    available = has_character and weights_ok
    can_import = engine in IMPORTABLE_ENGINES and (
        weights_ok if engine == "musetalk" else True
    )
    if not has_character and not weights_ok:
        message = "尚未安裝模型權重與角色素材"
    elif not has_character:
        message = (
            "尚未安裝角色的 last.pth、影格與關鍵點"
            if engine == "feathertalk"
            else "尚未準備角色素材，可從設定匯入影片製作"
        )
    elif not weights_ok:
        message = reason
    else:
        message = ""
    return {
        "id": engine,
        "label": ENGINE_META[engine]["label"],
        "description": ENGINE_META[engine]["description"],
        "available": available,
        "can_import": can_import,
        "has_character": has_character,
        "has_weights": weights_ok,
        "message": message,
    }


def list_engines(characters: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    characters = characters if characters is not None else list_avatar_characters()
    return [engine_ready(engine, characters) for engine in ENGINE_ORDER]


def avatar_bootable(engine: str, avatar_id: str) -> tuple[bool, str]:
    """啟動或套用前檢查該引擎+角色是否具備權重與素材。"""
    engine = (engine or "").strip().lower()
    avatar_id = (avatar_id or "").strip()
    if engine == FAKE_ENGINE:
        return True, ""
    if engine not in ENGINE_META:
        return False, f"不支援的數字人引擎: {engine or '(未選擇)'}"
    if not avatar_id:
        return False, "尚未選擇數字人角色"
    weights_ok, reason = _engine_weights_ready(engine)
    if not weights_ok:
        return False, reason
    match = next((item for item in list_avatar_characters() if item["id"] == avatar_id), None)
    if match is None:
        return False, f"找不到角色 {avatar_id}"
    if match["type"] != engine:
        return False, f"角色 {avatar_id} 屬於 {match['type']}，與引擎 {engine} 不一致"
    return True, ""


def _engine_weights_ready(engine: str) -> tuple[bool, str]:
    models = get_models_dir()
    if engine == "musetalk":
        unet = models / "musetalk" / "musetalkV15" / "unet.pth"
        if unet.exists():
            return True, ""
        return False, "缺少 MuseTalk 權重 (models/musetalk)"
    if engine == "feathertalk":
        if find_spec("feathertalk") is None:
            return False, "尚未在 Nova Avatar 的 Python 環境安裝 FeatherTalk"
        if (models / "feathertalk" / "feather_hubert.pth").is_file():
            return True, ""
        return False, "缺少 FeatherHuBERT 權重 (models/feathertalk/feather_hubert.pth)"
    return False, "未知引擎"


def resolve_preview_path(avatar_id: str) -> Optional[Path]:
    if not is_safe_avatar_id(avatar_id):
        return None
    avatar_dir = (avatars_root() / avatar_id).resolve()
    root = avatars_root().resolve()
    if root not in avatar_dir.parents and avatar_dir != root:
        return None
    if not avatar_dir.is_dir():
        return None
    return find_preview_image(avatar_dir)
