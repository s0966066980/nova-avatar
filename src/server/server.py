# Derived from Kedreamix/Linly-Talker-Stream.
# Copyright [Linly-talker-stream@kedreamix].
# Licensed under the Apache License, Version 2.0.
#
# Modified by HongXian0903, 2026.
# See LICENSE and NOTICE for details.
# Based on LiveTalking (C) 2024 LiveTalking@lipku https://github.com/lipku/LiveTalking (Apache-2.0).

"""伺服器啟動和配置"""
import asyncio
import gzip
import mimetypes
import signal
from pathlib import Path
from aiohttp import web
import aiohttp_cors

from src.utils.logging import logger
from src.utils.paths import get_project_root
from src.server.state import state
from src.server import routes
from src.llm.llamacpp import shutdown_llama_server
from src.knowledge.service import close_knowledge_service
from src.scene.service import scene_service
from src.weather import routing_clients


def _resolve_frontend_dir() -> Path:
    """解析前端靜態資源目錄，優先使用已建置的 web/dist。"""
    web_dir = get_project_root() / "web"
    dist_dir = web_dir / "dist"
    return dist_dir if (dist_dir / "index.html").is_file() else web_dir


async def on_shutdown(app):
    """伺服器關閉時的清理操作"""
    state.server_ready = False
    from src.server.routes.webrtc import close_sessions
    from src.tts.engines.edge import shutdown_edge_tts
    from src.tts.engines.magpie import shutdown_magpietts

    async def _close_edge_tts():
        await asyncio.to_thread(shutdown_edge_tts)

    async def _close_magpietts():
        await asyncio.to_thread(shutdown_magpietts)

    for label, step in (
        ("WebRTC 會話", close_sessions),
        ("Edge TTS 連線池", _close_edge_tts),
        ("MagpieTTS Worker", _close_magpietts),
    ):
        try:
            await step()
        except Exception:
            logger.exception("關閉 %s 時發生錯誤", label)

    for label, sync_step in (
        ("llama-server", shutdown_llama_server),
        ("知識庫與嵌入服務", close_knowledge_service),
        ("舞台背景服務", scene_service.close),
        ("氣象路徑查詢客戶端", routing_clients.close),
    ):
        try:
            sync_step()
        except Exception:
            logger.exception("關閉 %s 時發生錯誤", label)


_COMPRESSIBLE_CONTENT_TYPES = frozenset({
    "application/json",
    "application/javascript",
    "text/javascript",
    "text/css",
    "text/html",
    "text/plain",
    "image/svg+xml",
})
_COMPRESSIBLE_EXTENSIONS = frozenset({".js", ".mjs", ".css", ".html", ".svg", ".json"})


@web.middleware
async def _gzip_middleware(request: web.Request, handler):
    response = await handler(request)
    if (
        type(response) is web.Response
        and "gzip" in request.headers.get("Accept-Encoding", "").lower()
        and "Content-Encoding" not in response.headers
        and response.content_type in _COMPRESSIBLE_CONTENT_TYPES
    ):
        body = response.body
        if body is not None and len(body) >= 1024:
            response.enable_compression(web.ContentCoding.gzip)
    return response


def _build_asset_handler(assets_dir: Path):
    root = assets_dir.resolve()
    gzip_cache: dict[str, tuple[int, int, bytes, str]] = {}

    async def serve_asset(request: web.Request) -> web.StreamResponse:
        rel_name = request.match_info.get("filename", "")
        if not rel_name or ".." in Path(rel_name).parts:
            raise web.HTTPNotFound()
        target = (root / rel_name).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise web.HTTPNotFound()

        content_type, _ = mimetypes.guess_type(target.name)
        if target.suffix.lower() in {".js", ".mjs"}:
            content_type = "application/javascript"
        elif target.suffix.lower() == ".css":
            content_type = "text/css"
        elif not content_type:
            content_type = "application/octet-stream"

        headers = {
            "Cache-Control": "public, max-age=31536000, immutable",
        }
        accept_encoding = request.headers.get("Accept-Encoding", "").lower()
        if (
            target.suffix.lower() in _COMPRESSIBLE_EXTENSIONS
            and "gzip" in accept_encoding
        ):
            stat_result = target.stat()
            if stat_result.st_size >= 1024:
                stamp = (int(stat_result.st_mtime_ns), int(stat_result.st_size))
                cached = gzip_cache.get(rel_name)
                if cached is None or (cached[0], cached[1]) != stamp:
                    compressed = gzip.compress(target.read_bytes(), compresslevel=6)
                    cached = (stamp[0], stamp[1], compressed, content_type)
                    gzip_cache[rel_name] = cached
                return web.Response(
                    body=cached[2],
                    content_type=cached[3],
                    headers={
                        **headers,
                        "Content-Encoding": "gzip",
                        "Vary": "Accept-Encoding",
                    },
                )

        return web.FileResponse(target, headers=headers)

    return serve_asset


def _allowed_cors_origins() -> dict[str, aiohttp_cors.ResourceOptions]:
    """Build explicit loopback/local-dev CORS origins without wildcard+credentials."""
    ports = {3000}
    backend_port = 8010
    cfg = state.config
    app_cfg = getattr(cfg, "app", None) if cfg is not None else None
    if app_cfg is not None:
        listenport = getattr(app_cfg, "listenport", None)
        if isinstance(listenport, int) and not isinstance(listenport, bool) and listenport > 0:
            backend_port = listenport
        web_cfg = getattr(app_cfg, "web", None)
        web_port = web_cfg.get("port") if isinstance(web_cfg, dict) else getattr(web_cfg, "port", None)
        if isinstance(web_port, int) and not isinstance(web_port, bool) and web_port > 0:
            ports.add(web_port)
    ports.add(backend_port)
    opts = aiohttp_cors.ResourceOptions(
        allow_credentials=True,
        expose_headers="*",
        allow_headers="*",
    )
    return {
        f"{scheme}://{host}:{port}": opts
        for port in sorted(ports)
        for scheme in ("http", "https")
        for host in ("localhost", "127.0.0.1")
    }


def create_app():
    """建立並配置 aiohttp 應用"""
    # 單獨設定較大的請求體上限，方便上傳音影片
    # Leave space for multipart headers around the 100 MB background asset.
    app = web.Application(
        client_max_size=1024**2*513,
        middlewares=[_gzip_middleware],
    )
    from src.server.routes.attachments import register as register_attachments
    register_attachments(app)

    async def _apply_deferred_settings(_app):
        if state.config is not None:
            from src.server.deferred_settings import apply_pending

            await apply_pending()

    async def _start_proximity(_app):
        if state.config is not None:
            from src.vision.proximity import proximity_service

            proximity_service.apply_config(state.config, loop=asyncio.get_running_loop())

    async def _stop_proximity(_app):
        from src.vision.proximity import proximity_service

        proximity_service.stop()

    app.on_startup.append(_apply_deferred_settings)
    app.on_startup.append(_start_proximity)
    app.on_shutdown.append(on_shutdown)
    app.on_shutdown.append(_stop_proximity)
    
    # 路由集中註冊，避免分散難維護
    app.router.add_post("/offer", routes.offer)
    from src.server.routes.webrtc import release_session
    app.router.add_post("/api/sessions/release", release_session)
    app.router.add_post("/human", routes.human)
    app.router.add_post("/record", routes.record)
    app.router.add_post("/interrupt_talk", routes.interrupt_talk)
    app.router.add_post("/clear_history", routes.clear_history)
    app.router.add_get("/health", routes.health_check)
    app.router.add_get("/download/{filename}", routes.download_record)
    app.router.add_get("/api/settings", routes.get_settings)
    from src.server.conversations import list_conversations, save_defaults, update_conversation, clear_conversation
    app.router.add_post(r'/api/conversations/{sessionid:\d+}/clear', clear_conversation)
    app.router.add_get('/api/conversations', list_conversations)
    app.router.add_post('/api/conversations/defaults', save_defaults)
    app.router.add_post('/api/conversations/{sessionid:\\d+}', update_conversation)
    app.router.add_get("/api/knowledge/status", routes.knowledge_status)
    app.router.add_get("/api/knowledge/settings", routes.get_knowledge_settings)
    app.router.add_put("/api/knowledge/settings", routes.put_knowledge_settings)
    app.router.add_get("/api/knowledge/datasets", routes.list_knowledge_datasets)
    app.router.add_post("/api/knowledge/datasets", routes.create_knowledge_dataset)
    app.router.add_patch("/api/knowledge/datasets/{dataset_id}", routes.update_knowledge_dataset)
    app.router.add_delete("/api/knowledge/datasets/{dataset_id}", routes.delete_knowledge_dataset)
    app.router.add_post("/api/knowledge/datasets/{dataset_id}/reindex", routes.reindex_knowledge_dataset)
    app.router.add_post("/api/knowledge/reindex-all", routes.reindex_all_knowledge_datasets)
    app.router.add_get("/api/knowledge/datasets/{dataset_id}/documents", routes.list_knowledge_documents)
    app.router.add_post("/api/knowledge/datasets/{dataset_id}/documents", routes.upload_knowledge_document)
    app.router.add_post("/api/knowledge/datasets/{dataset_id}/notes", routes.create_knowledge_note)
    app.router.add_get(
        "/api/knowledge/datasets/{dataset_id}/documents/{document_id}/content",
        routes.get_knowledge_document_content,
    )
    app.router.add_put(
        "/api/knowledge/datasets/{dataset_id}/documents/{document_id}",
        routes.update_knowledge_document,
    )
    app.router.add_get(
        "/api/knowledge/datasets/{dataset_id}/documents/{document_id}/chunks",
        routes.get_knowledge_document_chunks,
    )
    app.router.add_delete(
        "/api/knowledge/datasets/{dataset_id}/documents/{document_id}",
        routes.delete_knowledge_document,
    )
    app.router.add_post("/api/knowledge/test", routes.test_knowledge_retrieval)
    app.router.add_get("/api/knowledge/models", routes.list_knowledge_models)
    app.router.add_post("/api/knowledge/models/download", routes.download_knowledge_model)
    app.router.add_post("/api/knowledge/models/activate", routes.activate_knowledge_model)
    app.router.add_delete("/api/knowledge/models/{model_id}", routes.delete_knowledge_model)
    app.router.add_get("/api/weather/settings", routes.get_weather_settings)
    app.router.add_put("/api/weather/settings", routes.put_weather_settings)
    app.router.add_post("/api/weather/test", routes.test_weather_query)
    app.router.add_get("/api/proximity", routes.get_proximity_settings)
    app.router.add_put("/api/proximity", routes.put_proximity_settings)
    app.router.add_get("/api/proximity/preview.jpg", routes.get_proximity_preview)
    app.router.add_get("/api/llm/models", routes.list_llm_models)
    app.router.add_post("/api/llm/model", routes.set_llm_model)
    app.router.add_put("/api/llm/behavior", routes.set_llm_behavior)
    app.router.add_get("/api/llm/rules", routes.get_llm_rules)
    app.router.add_put("/api/llm/rules", routes.set_llm_rules)
    app.router.add_post("/api/avatar", routes.set_avatar)
    app.router.add_get("/api/avatar/musetalk/weights", routes.get_musetalk_weights)
    app.router.add_post("/api/avatar/musetalk/weights", routes.set_musetalk_weights)
    app.router.add_post("/api/avatar/musetalk/weights/upload", routes.upload_musetalk_weights)
    app.router.add_get("/api/avatar/musetalk/weights/deleted", routes.archived_musetalk_weights)
    app.router.add_post(
        "/api/avatar/musetalk/weights/deleted/{archive_name}/restore",
        routes.restore_archived_musetalk_weights,
    )
    app.router.add_delete(
        "/api/avatar/musetalk/weights/deleted/{archive_name}",
        routes.purge_archived_musetalk_weights,
    )
    app.router.add_delete("/api/avatar/musetalk/weights/{weights_id}", routes.remove_musetalk_weights)
    app.router.add_post("/api/avatar/quality", routes.set_mouth_quality)
    app.router.add_post("/api/avatar/output", routes.set_video_output)
    app.router.add_get("/api/vad", routes.get_vad_settings)
    app.router.add_post("/api/vad", routes.set_vad_settings)
    app.router.add_get("/api/speech", routes.get_speech_settings)
    app.router.add_post("/api/speech/stt", routes.set_stt_settings)
    app.router.add_post("/api/speech/tts", routes.set_tts_settings)
    app.router.add_post("/api/tts/google/voices/refresh", routes.refresh_google_tts_voices)
    app.router.add_post("/api/speech/path-picker", routes.pick_speech_path)
    app.router.add_get("/api/stage", routes.get_stage_settings)
    app.router.add_post("/api/stage", routes.set_stage_settings)
    from src.server.routes.settings import (
        preview_stage_recommended_prompts,
        preview_stage_welcome,
    )
    app.router.add_post("/api/stage/welcome/preview", preview_stage_welcome)
    app.router.add_post("/api/stage/recommended-prompts/preview", preview_stage_recommended_prompts)
    app.router.add_get("/api/backgrounds", routes.get_backgrounds)
    app.router.add_post("/api/backgrounds", routes.upload_background)
    app.router.add_post("/api/background", routes.select_background)
    app.router.add_get("/api/backgrounds/{background_id}/preview", routes.background_preview)
    app.router.add_delete("/api/backgrounds/{background_id}", routes.delete_background)
    app.router.add_get("/api/backgrounds/deleted", routes.archived_backgrounds)
    app.router.add_post("/api/backgrounds/deleted/{archive_name}/restore", routes.restore_archived_background)
    app.router.add_delete("/api/avatars/{avatar_id}", routes.delete_avatar)
    app.router.add_get("/api/avatars/deleted", routes.archived_avatars)
    app.router.add_post("/api/avatars/deleted/{archive_name}/restore", routes.restore_archived_avatar)
    app.router.add_delete("/api/avatars/deleted/{archive_name}", routes.delete_archived_avatar_permanently)
    app.router.add_get("/api/avatars/{avatar_id}/preview", routes.avatar_preview)
    app.router.add_get("/api/avatars/{avatar_id}/scene-preview", routes.avatar_scene_preview)
    app.router.add_post("/api/avatars/import", routes.import_avatar)
    app.router.add_get("/api/avatars/import/{job_id}", routes.import_avatar_status)
    app.router.add_get("/api/voice-tests", routes.list_voice_tests)
    app.router.add_post("/api/voice-tests/run", routes.run_voice_test)
    app.router.add_delete("/api/voice-tests", routes.clear_voice_tests)
    # 前端靜態資源託管
    frontend = _resolve_frontend_dir()

    async def serve_index(_request):
        index_file = frontend / "index.html"
        if not index_file.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(index_file, headers={"Cache-Control": "no-cache"})

    app.router.add_get("/", serve_index)
    assets_dir = frontend / "assets"
    if frontend.name == "dist" and assets_dir.is_dir():
        app.router.add_get("/assets/{filename:.+}", _build_asset_handler(assets_dir))
    app.router.add_static("/", path=frontend)
    
    # 僅允許本地開發來源攜帶憑證存取，避免萬用字元反射任意外部 Origin
    cors = aiohttp_cors.setup(app, defaults=_allowed_cors_origins())
    
    for route in list(app.router.routes()):
        cors.add(route)
    
    return app


def run_server(app, config):
    """執行伺服器"""
    # 相容新舊配置欄位
    use_ssl = getattr(config.app, 'ssl', False)
    if not use_ssl:
        use_ssl = hasattr(config.app, 'ssl_cert') and config.app.ssl_cert and \
                  hasattr(config.app, 'ssl_key') and config.app.ssl_key
    
    protocol = 'https' if use_ssl else 'http'
    listen_host = getattr(config.app, 'listenhost', '0.0.0.0')
    listen_port = config.app.listenport
    
    # 啟動資訊集中列印，便於排查配置問題
    logger.info('┌─────────────────────────────────────────────┐')
    logger.info('│  🚀 Nova Avatar 後端服務啟動中...           │')
    logger.info('├─────────────────────────────────────────────┤')
    logger.info(f'│  協議: {protocol.upper():<37} │')
    logger.info(f'│  監聽地址: {listen_host:<30} │')
    logger.info(f'│  監聽埠: {listen_port:<30} │')
    
    if protocol == 'http':
        logger.info('│                                             │')
        logger.info('│  ⚠️  HTTP 模式：瀏覽器錄音僅支援 localhost  │')
        logger.info('│  💡 遠端訪問需要在配置中啟用 ssl: true     │')
    else:
        logger.info(f'│  證書檔案: {config.app.ssl_cert:<28} │')
    
    logger.info('└─────────────────────────────────────────────┘')
    
    config.app.protocol = protocol
    
    # 標記可用，供健康檢查使用
    state.server_ready = True
    if getattr(state, "reply_prewarm_ready", True):
        logger.info('✅ 服務已就緒，可以接受連線')
    else:
        logger.warning('回覆預熱未完成；健康檢查未就緒，暫不接受對話')
    
    def _run():
        # 獨立事件迴圈，避免與外部執行緒衝突
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        runner = web.AppRunner(app)
        cleaned_up = False
        registered_signals: list[signal.Signals] = []

        async def _cleanup_once() -> None:
            nonlocal cleaned_up
            if cleaned_up:
                return
            cleaned_up = True
            await runner.cleanup()

        def _clear_signal_handlers() -> None:
            for sig in registered_signals:
                try:
                    loop.remove_signal_handler(sig)
                except (NotImplementedError, RuntimeError, ValueError):
                    pass
            registered_signals.clear()

        async def _serve() -> None:
            stop_event = asyncio.Event()
            stopping = False

            def _request_shutdown(signum: int) -> None:
                nonlocal stopping
                if not stopping:
                    stopping = True
                    state.server_ready = False
                    logger.info("收到關閉訊號 %s，正在優雅關閉伺服器...", signum)
                stop_event.set()

            await runner.setup()
            if use_ssl:
                import ssl
                # 僅做服務端 TLS，不做客戶端校驗
                ssl_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
                ssl_context.load_cert_chain(config.app.ssl_cert, config.app.ssl_key)
                site = web.TCPSite(runner, listen_host, listen_port, ssl_context=ssl_context)
                logger.info(f'✅ HTTPS 服務已啟動: https://{listen_host}:{listen_port}')
            else:
                site = web.TCPSite(runner, listen_host, listen_port)
                logger.info(f'✅ HTTP 服務已啟動: http://{listen_host}:{listen_port}')

            await site.start()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, _request_shutdown, int(sig))
                    registered_signals.append(sig)
                except (NotImplementedError, RuntimeError):
                    pass

            try:
                await stop_event.wait()
            finally:
                _clear_signal_handlers()
                await _cleanup_once()

        try:
            loop.run_until_complete(_serve())
        except KeyboardInterrupt:
            logger.info("收到 KeyboardInterrupt，正在優雅關閉伺服器...")
        finally:
            _clear_signal_handlers()
            if not cleaned_up:
                loop.run_until_complete(_cleanup_once())
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            finally:
                loop.close()
                asyncio.set_event_loop(None)

    _run()
