# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""Whether the backend, its avatar and its models are ready."""
from __future__ import annotations

from typing import Any

from aiohttp import web

from nova_core.server.state import state


def _setting(section: str, name: str, default: Any = None) -> Any:
    return getattr(getattr(state.config, section, None), name, default)


def _llm_full_gpu() -> dict[str, bool]:
    """One boolean for the console warning; layer counts and VRAM holders stay in the log."""
    if _setting("llm", "provider") != "llamacpp" or state.llm is None:
        return {}
    offload = state.llm.local_server_offload()
    return {"llm_full_gpu": offload.full} if offload.known else {}


async def health_check(request: web.Request) -> web.Response:
    """What the frontend polls until the backend can take a conversation."""
    payload: dict[str, Any] = {
        "code": 0,
        "ready": state.server_ready,
        "model_ready": bool(state.model_ready),
        **_llm_full_gpu(),
        "avatar": {"type": _setting("model", "type"), "avatar_id": _setting("model", "avatar_id")},
        "vad": {"enabled": bool(_setting("vad", "enabled", False)), "type": _setting("vad", "type")},
    }
    if state.prewarm_status:
        payload["prewarm"] = state.prewarm_status
    return web.json_response(payload)
