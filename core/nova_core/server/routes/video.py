# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""Record a session's avatar and download the finished file."""
# Renderer and avatar-service typos must fail type-checking here.
# pyright: reportAttributeAccessIssue=error
from __future__ import annotations

import asyncio
from pathlib import Path

from aiohttp import web

from nova_core.server.state import state
from nova_core.utils.logging import logger


def _refusal(message: str, status: int) -> web.Response:
    return web.json_response({"code": -1, "msg": message}, status=status)


async def record(request: web.Request) -> web.Response:
    """Start or finish recording: ``{"sessionid", "type": "start_record" | "end_record"}``."""
    try:
        params = await request.json()
        sessionid, action = params.get("sessionid", 0), params["type"]
        logger.info("[錄製] %s sessionid=%s", action, sessionid)
        if sessionid not in state.avatar_streams:
            return _refusal(f"sessionid {sessionid} not found", 404)
        avatar = state.avatar_streams[sessionid]
        if avatar is None:
            return _refusal("avatar stream not initialized", 500)
        if action == "start_record":
            await asyncio.to_thread(avatar.renderer.start_recording)
            return web.json_response({"code": 0, "msg": "ok"})
        if action != "end_record":
            return _refusal("未知的錄影操作。", 400)
        output = await avatar.renderer.stop_recording()
        if not output:
            return _refusal("錄影已停止，但未能儲存影片。", 500)
        return web.json_response({"code": 0, "msg": "ok", "filename": Path(output).name, "filepath": output})
    except Exception as exc:
        logger.exception("[錄製] 請求失敗")
        return _refusal(str(exc), 500)


async def download_record(request: web.Request) -> web.StreamResponse:
    """A finished recording, by file name only: no path may leave the records folder."""
    try:
        filename = request.match_info.get("filename", "")
        if not filename:
            return web.Response(text="檔名不能為空", status=400)
        if ".." in filename or "/" in filename or "\\" in filename:
            return web.Response(text="非法檔名", status=400)
        path = state.avatar_service.records_dir() / filename
        if not await asyncio.to_thread(path.is_file):
            logger.warning("[下載] 檔案不存在: %s", path)
            return web.Response(text="檔案不存在", status=404)
        return web.FileResponse(path, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    except Exception as exc:
        logger.exception("[下載] 請求失敗")
        return web.Response(text=f"下載失敗: {exc}", status=500)
