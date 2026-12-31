# Derived from Kedreamix/Linly-Talker-Stream.
# Copyright [Linly-talker-stream@kedreamix].
# Licensed under the Apache License, Version 2.0.
#
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE for details.
# Originally based on LiveTalking (C) 2024 LiveTalking@lipku https://github.com/lipku/LiveTalking (Apache-2.0).

"""Build the web application and serve it until the process is told to stop."""
from __future__ import annotations

import asyncio
import os
import signal
import ssl
import threading
from pathlib import Path
from typing import Any

from aiohttp import web

from nova_core.profiles.coordinator import initialize_roles
from nova_core.server.access import access_guard, install_access
from nova_core.server.routes import register_routes
from nova_core.server.state import state
from nova_core.utils.logging import logger
from nova_core.utils.paths import WEB_DIR

# Upper bound for an orderly stop after SIGTERM/SIGINT. Closing WebRTC peers
# lets the per-session render, inference and TTS threads see their quit events;
# if anything still holds the process after this, it exits anyway.
SHUTDOWN_DEADLINE_SECONDS = 15.0
# How long aiohttp waits for open HTTP connections while cleaning up.
HTTP_SHUTDOWN_TIMEOUT_SECONDS = 5.0
# A 100 MB background or video upload plus its multipart headers.
MAX_REQUEST_BYTES = 101 * 1024 ** 2
# The Vite build (`npm run build`). Only this directory is public; the web/
# source tree (configs, logs, prototypes) is never served.
FRONTEND_DIST = WEB_DIR / "dist"
_EMBEDDING_STARTUP_TASK = web.AppKey("embedding_startup_task", asyncio.Task)

# Settings that the applied role profiles own, so their old routes must not write them.
_PROFILE_LLM_PATHS = frozenset({"/api/llm/model", "/api/llm/rules", "/api/llm/behavior"})
_COMPOSITION_PATHS = _PROFILE_LLM_PATHS | {"/api/avatar", "/api/avatar/quality"}


class FrontendNotBuilt(RuntimeError):
    """``web/dist`` has no console page: the frontend was never built."""


def require_frontend(frontend_dir: Path | None = None) -> Path:
    """The built frontend directory, or ``FrontendNotBuilt`` with a build hint."""
    root = Path(frontend_dir) if frontend_dir is not None else FRONTEND_DIST
    if not (root / "index.html").is_file():
        raise FrontendNotBuilt(
            f"找不到前端建置 {root / 'index.html'}；請先執行 `cd web && npm run build`"
            "（scripts/start-all.sh 與 scripts/start-frontend.sh 會自動建置）"
        )
    return root


# --------------------------------------------------------------- application


def _profile_conflict(method: str, path: str) -> str | None:
    """Why this settings write belongs to the role profiles now, or ``None``."""
    roles = state.roles
    if roles is None or method not in {"POST", "PUT"}:
        return None
    if getattr(roles, "profiles_applied", False):
        if path == "/api/avatar" and method == "POST":
            return "請在主數位人設定檔選擇引擎和人物素材，再套用組合"
        if path in _PROFILE_LLM_PATHS:
            return "請至數位人設定檔修改模型、規則與知識範圍並套用"
    if roles.enabled and path in _COMPOSITION_PATHS:
        return "角色組合啟用中，請至數位人設定檔修改並套用"
    return None


@web.middleware
async def profile_settings_guard(request: web.Request, handler: Any) -> web.StreamResponse:
    conflict = _profile_conflict(request.method, request.path)
    if conflict is not None:
        return web.json_response({"code": -1, "msg": conflict}, status=409)
    return await handler(request)


async def _prepare_roles(app: web.Application) -> None:
    if state.config is not None and state.config_path:
        from nova_core.server.deferred_settings import apply_pending

        await apply_pending()
        await initialize_roles(state)


async def _start_embedding_server(app: web.Application) -> None:
    """Start the knowledge base's embedding model in the background; the server does not wait."""
    ensure = getattr(state.llm, "ensure_embedding_server", None)
    if not callable(ensure):
        return

    async def start() -> None:
        try:
            await asyncio.to_thread(ensure)
        except Exception as exc:
            logger.warning("背景啟動嵌入服務失敗（不影響核心啟動）：%s", exc)

    app[_EMBEDDING_STARTUP_TASK] = asyncio.create_task(start(), name="ensure-embedding-server")


async def on_shutdown(app: web.Application) -> None:
    """End every session, then release what the layers hold."""
    state.shutting_down = True
    embedding = app.get(_EMBEDDING_STARTUP_TASK)
    if embedding is not None:
        embedding.cancel()
        await asyncio.gather(embedding, return_exceptions=True)
    if state.roles is not None:
        await state.roles.close()
    await asyncio.gather(*(peer.close() for peer in state.pcs), return_exceptions=True)
    state.pcs.clear()
    # The peers' "closed" callbacks may not get a turn before the loop stops.
    for session in list(state.voice_sessions.values()):
        try:
            await session.close()
        except Exception:
            logger.exception("關閉語音工作階段失敗")
    # Turns have ended; release the connections the layers reused across them.
    if state.llm is not None:
        await state.llm.close_connections()
    if state.tts_runtime is not None:
        await asyncio.to_thread(state.tts_runtime.close)
    _stop_local_llm()
    if state.avatar_service is not None:
        state.avatar_service.close()


def create_app(*, frontend_dir: Path | None = None) -> web.Application:
    """The API with the built console (``/``) and stage (``/stage.html``) beside it.

    ``frontend_dir`` overrides the built frontend directory (``web/dist``).
    """
    frontend = require_frontend(frontend_dir)
    state.shutting_down = False
    # access_guard runs first: it rejects foreign Host names and cross-origin
    # writes. There is no CORS, because both pages come from this server.
    app = web.Application(client_max_size=MAX_REQUEST_BYTES, middlewares=[access_guard, profile_settings_guard])
    install_access(app, getattr(getattr(state.config, "app", None), "allowed_hosts", ()))
    app.on_startup.extend((_prepare_roles, _start_embedding_server))
    app.on_shutdown.append(on_shutdown)
    register_routes(app)

    async def console(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(frontend / "index.html")

    app.router.add_get("/", console)
    app.router.add_static("/", path=frontend)
    return app


# ------------------------------------------------------------------- serving


def _tls_context(app_config: Any) -> ssl.SSLContext | None:
    """The server certificate, or ``None`` to serve plain HTTP."""
    certificate, key = getattr(app_config, "ssl_cert", None), getattr(app_config, "ssl_key", None)
    if not (getattr(app_config, "ssl", False) or (certificate and key)):
        return None
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(certificate, key)
    return context


def run_server(app: web.Application, config: Any) -> None:
    """Serve ``app`` until SIGTERM or SIGINT (blocking)."""
    host, port = getattr(config.app, "listenhost", "127.0.0.1"), config.app.listenport
    tls = _tls_context(config.app)
    config.app.protocol = "https" if tls else "http"
    if tls is None:
        logger.info("HTTP 模式：瀏覽器錄音僅支援 localhost；遠端使用請在設定中啟用 ssl: true")
    state.server_ready = True
    if not getattr(state, "reply_prewarm_ready", True):
        logger.warning("回覆預熱未完成；健康檢查未就緒，暫不接受對話")

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    runner = web.AppRunner(app, shutdown_timeout=HTTP_SHUTDOWN_TIMEOUT_SECONDS)
    loop.run_until_complete(runner.setup())
    loop.run_until_complete(web.TCPSite(runner, host, port, ssl_context=tls).start())
    logger.info("Nova Avatar 已啟動，可以接受連線: %s://%s:%s", config.app.protocol, host, port)
    received = _install_stop_signals(loop)
    try:
        loop.run_forever()
    finally:
        _shutdown_loop(loop, runner)
    if received:
        raise SystemExit(128 + received[0])


def _stop_local_llm() -> None:
    """Stop the llama-server the LLM service owns; an external one is left alone."""
    if state.llm is not None:
        state.llm.stop_local_server()


def _force_exit(code: int) -> None:
    """Exit now, but never leave owned model servers holding the GPU.

    os._exit skips atexit, so the owned servers are stopped here explicitly.
    """
    logger.error("強制結束程序 exit=%s", code)
    try:
        _stop_local_llm()
        if state.tts_runtime is not None:
            state.tts_runtime.close(force=True)
    finally:
        os._exit(code)


def _install_stop_signals(loop: asyncio.AbstractEventLoop) -> list[int]:
    """Turn SIGTERM/SIGINT into an orderly stop; the signal is noted in the returned list.

    Signals that arrive while stopping are ignored: one Ctrl+C reaches the
    backend more than once (terminal, uv, start-all.sh cleanup), and treating a
    repeat as "force now" cut the orderly stop short. The deadline still bounds
    how long a stuck stop can take.
    """
    received: list[int] = []

    def request_stop(signum: int) -> None:
        if received:
            logger.info("關閉進行中，忽略訊號 %s", signum)
            return
        received.append(signum)
        logger.info("收到關閉訊號 %s，正在關閉連線與服務", signum)
        deadline = threading.Timer(SHUTDOWN_DEADLINE_SECONDS, _force_exit, args=(128 + signum,))
        deadline.daemon = True
        deadline.start()
        loop.stop()

    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, request_stop, signum)
    return received


def _shutdown_loop(loop: asyncio.AbstractEventLoop, runner: web.AppRunner) -> None:
    """Run aiohttp's shutdown hooks, settle leftover tasks, then close the loop."""
    try:
        loop.run_until_complete(runner.cleanup())
    except Exception:
        logger.exception("伺服器關閉清理失敗")
    leftover = asyncio.all_tasks(loop)
    for task in leftover:
        task.cancel()
    loop.run_until_complete(asyncio.gather(*leftover, return_exceptions=True))
    _stop_local_llm()
    loop.close()
