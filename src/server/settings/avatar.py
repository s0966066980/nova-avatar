# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Avatar character catalog, video output, and MuseTalk quality settings."""
from __future__ import annotations

import gc
from copy import deepcopy
from typing import Any, Dict

from src.avatars.catalog import (
    ENGINE_META,
    avatars_root,
    find_preview_image,
    is_safe_avatar_id,
    list_avatar_characters,
    list_engines,
)
from src.avatars.mouth_quality import QualityError, apply_quality_to_model, quality_from_model
from src.avatars.video_output import output_dimensions
from src.avatars.weights import (
    delete_weights,
    list_archived_weights,
    list_weights,
    weights_files,
)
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

MUSETALK_WEIGHTS_PENDING_LABEL = "MuseTalk 權重"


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
    if not engine_info["available"]:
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


def musetalk_weights_snapshot(config, *, pending_id: str | None = None) -> Dict[str, Any]:
    """Return active, pending, available, and archived MuseTalk UNet weights."""
    if pending_id is None:
        from src.server.deferred_settings import pending_payload

        pending_id = str(pending_payload(MUSETALK_WEIGHTS_PENDING_LABEL).get("weights", "") or "")
    return {
        "active": str(getattr(getattr(config.model, "musetalk", None), "weights", "") or ""),
        "pending": pending_id,
        "items": list_weights(),
        "archived": list_archived_weights(),
    }


def apply_musetalk_weights(config, weights_id: Any, *, session_count: int) -> Dict[str, Any]:
    """Switch every MuseTalk avatar to another set of UNet weights."""
    if not isinstance(weights_id, str):
        raise SettingsError("找不到這組 MuseTalk 權重")
    if weights_id != "":
        try:
            weights_files(weights_id)
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc

    from src.server.state import state

    in_use = config.model.type == "musetalk"
    if weights_id == config.model.musetalk.weights and (not in_use or state.model_ready):
        return musetalk_weights_snapshot(config)
    if session_count > 0:
        raise SettingsError(
            "請先斷開當前連線，再切換 MuseTalk 權重",
            status=409,
            extra={"sessions": session_count, "need_disconnect": True},
        )
    lock = resolve_dep("_SWITCH_LOCK", _SWITCH_LOCK)
    if not lock.acquire(blocking=False):
        raise SettingsError("正在切換數字人，請稍候", status=409)
    try:
        if in_use:
            resolve_dep("_reload_avatar", _reload_avatar)(
                config, "musetalk", config.model.avatar_id, weights_id=weights_id
            )
        else:
            # Another engine is loaded; the choice takes effect with MuseTalk.
            previous = config.model.musetalk.weights
            config.model.musetalk.weights = weights_id
            try:
                persist_overrides(config)
            except Exception:
                config.model.musetalk.weights = previous
                raise
    finally:
        lock.release()
    return musetalk_weights_snapshot(config)


def delete_musetalk_weights(config, weights_id: str, *, pending_id: str) -> Dict[str, Any]:
    """Move an unused custom set of UNet weights to the recycle bin."""
    lock = resolve_dep("_SWITCH_LOCK", _SWITCH_LOCK)
    if not lock.acquire(blocking=False):
        raise SettingsError("正在切換數字人，請稍候", status=409)
    try:
        active = str(getattr(getattr(config.model, "musetalk", None), "weights", "") or "")
        if weights_id == "" or weights_id in (active, pending_id):
            raise SettingsError("原始、使用中或等待套用的權重不能刪除，請先改用其他權重", status=409)
        try:
            delete_weights(weights_id)
        except ValueError as exc:
            raise SettingsError(str(exc), status=404) from exc
    finally:
        lock.release()
    return musetalk_weights_snapshot(config)


def apply_mouth_quality(config, params: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and persist mouth paste-back / character-build quality settings."""
    previous = quality_from_model(config.model)
    try:
        quality = apply_quality_to_model(config.model, params or {})
    except QualityError as exc:
        raise SettingsError(str(exc)) from exc
    try:
        persist_overrides(config)
    except Exception:
        apply_quality_to_model(config.model, previous)
        raise
    return quality


def _reload_avatar(
    config, engine: str, avatar_id: str, *, weights_id: str | None = None
) -> Dict[str, Any]:
    from src.avatars.factory import load_avatar_data, prepare_avatar_model
    from src.scene.service import scene_service
    from src.server.state import state

    previous = f"{config.model.type}/{config.model.avatar_id}"
    pending = deepcopy(config)
    pending.model.type = engine
    pending.model.avatar_id = avatar_id
    type_changed = (
        config.model.type != engine
        or state.model is None
    )
    load_model = type_changed or weights_id is not None
    if weights_id is not None:
        pending.model.musetalk.weights = weights_id
    old_settings = deepcopy(config.model)
    scene_changed = False

    def rollback() -> None:
        config.model = old_settings
        if scene_changed:
            scene_service.select(getattr(config.stage, "background_id", ""))

    state.switching = True
    try:
        if load_model:
            new_model, new_avatar = prepare_avatar_model(pending)
        else:
            new_model, new_avatar = state.model, load_avatar_data(pending)

        scene_service.select(getattr(pending.stage, "background_id", ""))
        scene_changed = True
        config.model.type = engine
        config.model.avatar_id = avatar_id
        if weights_id is not None:
            config.model.musetalk.weights = weights_id
        persist_overrides(config)

        old_model, old_avatar = state.model, state.avatar
        state.model, state.avatar = new_model, new_avatar
        state.model_ready = new_avatar is not None and new_model is not None

        if load_model and old_model is not new_model:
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
        rollback()
        raise
    except Exception as exc:
        rollback()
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
