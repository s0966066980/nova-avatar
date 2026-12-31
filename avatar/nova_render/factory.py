# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""The avatar engines a configuration may name, and how each loads and renders.

An engine's modules import torch and its models, so they are loaded only when
that engine is used.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from nova_render.base import BaseAvatar
from nova_render.catalog import FAKE_ENGINE


class _MuseTalk:
    @staticmethod
    def load_model(config: Any) -> Any:
        from nova_render.musetalk.avatar import load_model

        settings = config.model.musetalk
        options = {name: path for name in ("unet_engine_path", "vae_engine_path")
                   if (path := getattr(settings, name, ""))}
        if weights_id := getattr(settings, "weights", ""):
            from nova_render.weights import weights_files

            # The TensorRT UNet engine contains the original weights.
            options.pop("unet_engine_path", None)
            options["unet_files"] = weights_files(weights_id)
        return load_model(**options)

    @staticmethod
    def load_assets(avatar_id: str) -> Any:
        from nova_render.musetalk.avatar import load_avatar

        return load_avatar(avatar_id)

    @staticmethod
    def warm_up(config: Any, model: Any) -> None:
        from nova_render.musetalk.avatar import warm_up

        warm_up(config.model.batch_size, model)

    @staticmethod
    def renderer(config: Any, model: Any, assets: Any) -> BaseAvatar:
        from nova_render.musetalk.avatar import MuseTalkAvatar

        return MuseTalkAvatar(config, model, assets)


class _Fake:
    @staticmethod
    def load_model(config: Any) -> Any:
        from nova_render.fake import load_model

        return load_model()

    @staticmethod
    def load_assets(avatar_id: str) -> Any:
        from nova_render.fake import load_avatar

        return load_avatar(avatar_id)

    @staticmethod
    def warm_up(config: Any, model: Any) -> None:
        """Nothing to warm."""

    @staticmethod
    def renderer(config: Any, model: Any, assets: Any) -> BaseAvatar:
        from nova_render.fake import FakeAvatarRenderer

        return FakeAvatarRenderer(config, model, assets)


_ENGINES: dict[str, Any] = {"musetalk": _MuseTalk, FAKE_ENGINE: _Fake}


def _engine(config: Any) -> Any:
    try:
        return _ENGINES[config.model.type]
    except KeyError:
        raise ValueError(f"Unknown model type: {config.model.type}") from None


def prepare_avatar_model(config: Any) -> tuple[Any, Any]:
    """Load the configured engine and avatar, and warm the engine unless prewarm is off."""
    engine = _engine(config)
    model = engine.load_model(config)
    assets = engine.load_assets(config.model.avatar_id)
    if getattr(getattr(config, "app", None), "prewarm", True):
        engine.warm_up(config, model)
    return model, assets


def load_avatar_data(config: Any) -> Any:
    """Load the configured avatar for an engine that is already loaded."""
    return _engine(config).load_assets(config.model.avatar_id)


def create_avatar(config: Any, model: Any, assets: Any, sessionid: int) -> BaseAvatar:
    """One session's renderer, with a configuration of its own."""
    engine = _engine(config)
    config = deepcopy(config)
    config.sessionid = sessionid
    return engine.renderer(config, model, assets)
