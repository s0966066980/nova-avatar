# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Modified by HongXian0903, 2026. See LICENSE and NOTICE.

"""Avatar 工廠類"""
from typing import Any
from copy import deepcopy
from .base import BaseAvatar
from .catalog import FAKE_ENGINE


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
    
    # 延遲匯入，避免啟動時載入全部模型依賴
    if model_type == 'musetalk':
        from .musetalk.avatar import MuseTalkAvatar
        return MuseTalkAvatar(session_config, model, avatar)
    elif model_type == "feathertalk":
        from .feathertalk import FeatherTalkRenderer
        return FeatherTalkRenderer(session_config, model, avatar)
    elif model_type == FAKE_ENGINE:
        from .fake import FakeAvatarRenderer
        return FakeAvatarRenderer(session_config, model, avatar)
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
    model_type = config.model.type
    
    if model_type == 'musetalk':
        from .musetalk.avatar import load_model, load_avatar, warm_up
        acceleration = {
            name: getattr(config.model.musetalk, name, "")
            for name in ("unet_engine_path", "vae_engine_path")
            if getattr(config.model.musetalk, name, "")
        }
        weights_id = getattr(config.model.musetalk, "weights", "")
        if weights_id:
            from .weights import weights_files
            # The TensorRT UNet engine contains the original weights.
            acceleration.pop("unet_engine_path", None)
            acceleration["unet_files"] = weights_files(weights_id)
        model = load_model(**acceleration)
        avatar = load_avatar(config.model.avatar_id)
        if getattr(getattr(config, "app", None), "prewarm", True):
            warm_up(config.model.batch_size, model)
        return model, avatar
    elif model_type == "feathertalk":
        from .feathertalk import load_avatar, load_model
        model = load_model()
        return model, load_avatar(config.model.avatar_id, model)
    elif model_type == FAKE_ENGINE:
        from .fake import load_avatar, load_model
        return load_model(), load_avatar(config.model.avatar_id)
    else:
        raise ValueError(f"Unknown model type: {model_type}")


def load_avatar_data(config: Any):
    """只過載角色素材，不重新載入引擎權重。"""
    model_type = config.model.type
    avatar_id = config.model.avatar_id

    if model_type == "musetalk":
        from .musetalk.avatar import load_avatar
        return load_avatar(avatar_id)
    if model_type == "feathertalk":
        from .feathertalk import load_avatar
        return load_avatar(avatar_id)
    if model_type == FAKE_ENGINE:
        from .fake import load_avatar
        return load_avatar(avatar_id)
    raise ValueError(f"Unknown model type: {model_type}")
