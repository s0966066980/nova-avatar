# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Modified by HongXian0903, 2026. See LICENSE and NOTICE.

"""Avatar 工廠類"""
from typing import Any
from copy import deepcopy
from .base import BaseAvatar
from ..utils.paths import resolve_cache_path


def create_avatar(config: Any, model: Any, avatar: Any, sessionid: int) -> BaseAvatar:
    """
    根據配置建立對應的 Avatar 例項
    
    Args:
        config: 配置物件
        model: 載入的模型
        avatar: avatar 資料(幀列表、座標等)
        sessionid: 會話 ID
    
    Returns:
        BaseAvatar: Avatar 例項
    """
    model_type = config.model.type
    # 每個 session 使用獨立 config，避免併發會話互相汙染（sessionid / customopt 等）
    session_config = deepcopy(config)
    session_config.sessionid = sessionid
    from .presentation import mode
    if mode(config) == "prerecorded":
        from .prerecorded import PrerecordedAvatar
        return PrerecordedAvatar(session_config)
    
    # 延遲匯入，避免啟動時載入全部模型依賴
    if model_type == 'musetalk':
        from .musetalk.avatar import MuseTalkAvatar
        return MuseTalkAvatar(session_config, model, avatar)
    else:
        raise ValueError(f"Unknown model type: {model_type}")


def prepare_avatar_model(config: Any):
    """
    預載入 Avatar 模型
    
    Args:
        config: 配置物件
    
    Returns:
        tuple: (model, avatar) 模型和 avatar 資料
    """
    from .presentation import mode, require_ready
    if mode(config) == "prerecorded":
        return None, require_ready(config)
    model_type = config.model.type
    
    if model_type == 'musetalk':
        from .musetalk.avatar import load_model, load_avatar, warm_up
        engine_path = resolve_cache_path(getattr(config.model.musetalk, "vae_engine_path", ""))
        options = {
            "vae_engine_path": engine_path,
            "tiny_vae_path": resolve_cache_path(getattr(config.model.musetalk, "tiny_vae_path", "")),
            "unet_engine_path": resolve_cache_path(getattr(config.model.musetalk, "unet_engine_path", "")),
        }
        options = {name: value for name, value in options.items() if value}
        model = load_model(**options) if options else load_model()
        avatar = load_avatar(config.model.avatar_id)
        warm_up(config.model.batch_size, model)
        return model, avatar
    else:
        raise ValueError(f"Unknown model type: {model_type}")


def load_avatar_data(config: Any):
    """只過載角色素材，不重新載入引擎權重。"""
    from .presentation import mode, require_ready
    if mode(config) == "prerecorded":
        return require_ready(config)
    model_type = config.model.type
    avatar_id = config.model.avatar_id

    if model_type == "musetalk":
        from .musetalk.avatar import load_avatar
        return load_avatar(avatar_id)
    raise ValueError(f"Unknown model type: {model_type}")
