# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""Talk to a session by text, interrupt it, or make it forget the conversation."""
from __future__ import annotations

import asyncio
from functools import wraps
from typing import Any, Awaitable, Callable

from aiohttp import web

from nova_contracts.llm import SessionRef
from nova_core.server.state import state
from nova_core.utils.logging import logger

MAX_REQUEST_ID_LENGTH = 64


def _dialogue_route(handler: Callable[[dict], Awaitable[dict]]):
    """Give ``handler`` the JSON body and answer ``{"code": 0, ...}``.

    The pages read a refusal from ``code`` and ``msg``, so an unexpected error is
    still an HTTP 200; handlers raise ``HTTPException`` for the statuses they mean.
    """
    @wraps(handler)
    async def respond(request: web.Request) -> web.Response:
        try:
            return web.json_response({"code": 0, **await handler(await request.json())})
        except web.HTTPException:
            raise
        except Exception as exc:
            logger.exception("%s failed", handler.__name__)
            return web.json_response({"code": -1, "msg": str(exc)})
    return respond


def _require_event_sink(voice: Any) -> None:
    if not getattr(voice, "event_sink_ready", True):
        raise web.HTTPConflict(text="回覆事件通道尚未就緒，請稍後再試")


async def _speak(voice: Any, params: dict) -> dict:
    """Say a text as given. It is a turn too, so that it cannot end the one being answered."""
    if voice is None:
        raise web.HTTPConflict(text="回覆事件通道尚未就緒，請稍後再試")
    _require_event_sink(voice)
    return await voice.start_text_turn(params["text"], interrupt=bool(params.get("interrupt")), _speak_only=True)


async def _selected_attachments(voice: Any, params: dict) -> dict:
    """The validated ``attachments`` argument of the turn, when the session keeps any."""
    store = getattr(voice, "attachments", None)
    selection = params.get("attachments", store.selection if store else [])
    try:
        if store:
            store.validate_selection(selection)
        elif selection:
            raise ValueError("missing_attachment")
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    if selection:
        from nova_core.server.attachments import vision_ready

        if not await asyncio.to_thread(vision_ready, voice.config):
            raise web.HTTPConflict(text="vision_unavailable")
    return {"attachments": selection} if store else {}


async def _ask(voice: Any, params: dict) -> dict:
    """Start a visitor turn from typed text."""
    if voice is None:
        raise web.HTTPConflict(text="語音工作階段尚未連線")
    _require_event_sink(voice)
    if getattr(voice, "_presenter", "console") == "stage" and not getattr(
            state.config.stage, "composer_enabled", False):
        raise web.HTTPConflict(text="composer_disabled")
    options = await _selected_attachments(voice, params)
    request_id = params.get("request_id")
    if request_id is not None:
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= MAX_REQUEST_ID_LENGTH:
            raise web.HTTPBadRequest(text="invalid_request")
        options["request_id"] = request_id
    return await voice.start_text_turn(params.get("text", ""), interrupt=bool(params.get("interrupt")), **options)


@_dialogue_route
async def human(params: dict) -> dict:
    """``{"type": "chat"}`` asks a question; ``{"type": "echo"}`` speaks the text itself."""
    sessionid = params.get("sessionid", 0)
    avatar, voice = state.avatar_streams.get(sessionid), state.voice_sessions.get(sessionid)
    if params["type"] == "echo":
        if avatar is None:
            raise KeyError(sessionid)
        started = await _speak(voice, params)
    elif params["type"] == "chat":
        started = await _ask(voice if avatar is not None else None, params)
    else:
        raise web.HTTPBadRequest(text="不支援的訊息類型")
    return {"msg": "accepted", **started}


@_dialogue_route
async def interrupt_talk(params: dict) -> dict:
    """Stop the reply being spoken, or only the text request named by ``request_id``."""
    sessionid = params.get("sessionid", 0)
    voice = state.voice_sessions.get(sessionid)
    if voice is None:
        state.avatar_streams[sessionid].flush_talk()
    elif state.roles is not None and not state.roles.input_allowed(voice):
        raise ValueError("目前角色正在轉場，請稍候")
    elif params.get("request_id"):
        await voice.cancel_text_request(params["request_id"])
    else:
        await voice.interrupt()
    return {"msg": "ok"}


@_dialogue_route
async def clear_history(params: dict) -> dict:
    """Forget the conversation; the microphone stays as the visitor left it."""
    sessionid = params.get("sessionid", 0)
    voice = state.voice_sessions.get(sessionid)
    if voice is not None:
        listening = voice._capture_requested, voice._manual_pause
        try:
            await voice.interrupt()
            voice.reset_conversation(return_to_main=False)
        finally:
            voice._capture_requested, voice._manual_pause = listening
            voice._refresh_gate()
    elif state.llm is not None:
        state.llm.clear_history(SessionRef(session_id=sessionid))
    return {"msg": "對話歷史已清空"}
