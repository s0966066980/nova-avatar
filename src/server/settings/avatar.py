# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Avatar character catalog, presentation mode, video output, and MuseTalk quality settings."""
from __future__ import annotations

import gc
from copy import deepcopy
from typing import Any, Dict

from src.avatars.catalog import (
    ENGINE_META,
    apply_engine_paths,
    avatars_root,
    find_preview_image,
    is_safe_avatar_id,
    list_avatar_characters,
    list_engines,
)
from src.avatars.mouth_quality import QualityError, apply_quality_to_model, quality_from_model
from src.avatars.presentation import mode as presentation_mode
from src.avatars.video_output import output_dimensions
from src.server.settings.common import (
    _SWITCH_LOCK,
    SettingsError,
    persist_overrides,
    register_dep,
    resolve_dep,
)
from src.utils.logging import logger

register_dep("avatars_root", avatars_root)
register_dep("list_avatar_characters", list_avatar_characters)
register_dep("list_engines", list_engines)


def video_output_snapshot(config) -> Dict[str, Any]:
    """Describe the next connection's output using the source image dimensions."""
    max_height = int(getattr(getattr(config, "video", None), "max_height", 0))
    source_width = source_height = output_width = output_height = None
    avatar_id = getattr(config.model, "avatar_id", "")
    if is_safe_avatar_id(avatar_id):
        root = resolve_dep("avatars_root", avatars_root)()
        preview = find_preview_image(root / avatar_id)
        if preview is not None:
            from PIL import Image

            try:
                with Image.open(preview) as image:
                    source_width, source_height = image.size
                output_width, output_height = output_dimensions(source_width, source_height, max_height)
            except (OSError, ValueError):
                pass
    return {
        "max_height": max_height,
        "height_options": [450, 540, 720, 960, 1280, 1920, 0],
        "source_width": source_width,
        "source_height": source_height,
        "output_width": output_width,
        "output_height": output_height,
    }


def apply_video_settings(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """Persist output size for new sessions; existing recorders keep their size."""
    if not isinstance(params, dict) or "max_height" not in params:
        raise SettingsError("請指定數字人輸出解析度 max_height")
    height = params["max_height"]
    if isinstance(height, bool) or not isinstance(height, int) or (height != 0 and not 2 <= height <= 2160):
        raise SettingsError("輸出高度必須為 0（原始尺寸），或 2–2160 的整數")
    previous = config.video.max_height
    config.video.max_height = height
    try:
        persist_overrides(config)
    except Exception:
        config.video.max_height = previous
        raise
    return video_output_snapshot(config)


def apply_avatar(config, engine: str, avatar_id: str, *, session_count: int) -> Dict[str, Any]:
    """Validate and switch the active avatar character and engine."""
    engine = (engine or "").strip().lower()
    avatar_id = (avatar_id or "").strip()

    if engine not in ENGINE_META:
        raise SettingsError(f"不支援的數字人引擎: {engine}")
    if not is_safe_avatar_id(avatar_id):
        raise SettingsError("無效的角色 ID")

    characters = resolve_dep("list_avatar_characters", list_avatar_characters)()
    engines = {item["id"]: item for item in resolve_dep("list_engines", list_engines)(characters)}
    engine_info = engines[engine]
    if not engine_info["available"] and presentation_mode(config, avatar_id) != "prerecorded":
        raise SettingsError(engine_info["message"] or f"{engine} 當前不可用")

    match = next((item for item in characters if item["id"] == avatar_id), None)
    if match is None:
        raise SettingsError(f"找不到角色: {avatar_id}")
    if match["type"] != engine:
        raise SettingsError(f"角色 {avatar_id} 屬於 {match['type']}，與所選引擎不一致")

    from src.server.state import state as server_state

    already_selected = config.model.type == engine and config.model.avatar_id == avatar_id
    if already_selected and getattr(server_state, "model_ready", False):
        return {
            "type": engine,
            "avatar_id": avatar_id,
            "reloaded": False,
            "type_changed": False,
        }

    if session_count > 0:
        raise SettingsError(
            "請先斷開當前連線，再切換數字人",
            status=409,
            extra={"sessions": session_count, "need_disconnect": True},
        )

    lock = resolve_dep("_SWITCH_LOCK", _SWITCH_LOCK)
    if not lock.acquire(blocking=False):
        raise SettingsError("正在切換數字人，請稍候", status=409)

    try:
        return resolve_dep("_reload_avatar", _reload_avatar)(config, engine, avatar_id)
    finally:
        lock.release()


def apply_mouth_quality(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and persist mouth paste-back / character-build quality settings."""
    try:
        quality = apply_quality_to_model(config.model, params or {})
    except QualityError as exc:
        raise SettingsError(str(exc)) from exc
    persist_overrides(config)
    return quality


def _reload_avatar(config, engine: str, avatar_id: str) -> Dict[str, Any]:
    from src.avatars.factory import load_avatar_data, prepare_avatar_model
    from src.scene.service import scene_service
    from src.server.state import state

    previous = f"{config.model.type}/{config.model.avatar_id}"
    pending = deepcopy(config)
    apply_engine_paths(pending, engine, avatar_id)
    pending.model.type = engine
    pending.model.avatar_id = avatar_id
    type_changed = (
        config.model.type != engine
        or state.model is None
        or presentation_mode(pending) == "prerecorded"
    )
    old_settings = deepcopy(config.model)
    old_preview_only = scene_service._preview_only
    scene_changed = False

    state.switching = True
    try:
        if type_changed:
            new_model, new_avatar = prepare_avatar_model(pending)
        else:
            new_model, new_avatar = state.model, load_avatar_data(pending)

        scene_options = {"preview_only": True} if presentation_mode(pending) == "prerecorded" else {}
        scene_service.select(getattr(pending.stage, "background_id", ""), **scene_options)
        scene_changed = True
        apply_engine_paths(config, engine, avatar_id)
        config.model.type = engine
        config.model.avatar_id = avatar_id
        persist_overrides(config)

        old_model, old_avatar = state.model, state.avatar
        state.model, state.avatar = new_model, new_avatar
        state.model_ready = new_avatar is not None and (
            presentation_mode(pending) == "prerecorded" or new_model is not None
        )

        if type_changed and old_model is not new_model:
            del old_model, old_avatar
            resolve_dep("_release_gpu_resources", _release_gpu_resources)(clear_state=False)

        logger.info(f"數字人已切換: {previous} -> {engine}/{avatar_id}")
        return {
            "type": engine,
            "avatar_id": avatar_id,
            "reloaded": True,
            "type_changed": type_changed,
        }
    except SettingsError:
        config.model = old_settings
        if scene_changed:
            scene_service.select(getattr(config.stage, "background_id", ""), preview_only=old_preview_only)
        raise
    except Exception as exc:
        config.model = old_settings
        if scene_changed:
            scene_service.select(getattr(config.stage, "background_id", ""), preview_only=old_preview_only)
        logger.exception("切換數字人失敗")
        raise SettingsError(f"切換數字人失敗: {exc}", status=500) from exc
    finally:
        state.switching = False


def _release_gpu_resources(*, clear_state: bool = True) -> None:
    from src.server.state import state

    if clear_state:
        state.model = None
        state.avatar = None
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


register_dep("_reload_avatar", _reload_avatar)
register_dep("_release_gpu_resources", _release_gpu_resources)
