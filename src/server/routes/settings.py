# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""執行時設定 API：Ollama 模型、數字人引擎與角色。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import uuid4

from aiohttp import web

from src.avatars.builder import uploads_dir
from src.avatars.catalog import (
    archive_avatar, delete_archived_avatar, list_archived_avatars,
    resolve_preview_path, restore_avatar,
)
from src.avatars.face_detectors import S3FD
from src.avatars.weights import (
    discard_staging,
    install_weights,
    list_archived_weights,
    purge_weights,
    restore_weights,
    staging_dir,
)
from src.server.deferred_settings import (
    defer_when_connected,
    pending_payload,
    snapshot as pending_snapshot,
)
from src.server.import_jobs import (
    VIDEO_EXTS,
    _cleanup_upload_path,
    get_job,
    import_in_progress,
    start_import_job,
)
from src.llm.greeting_generator import (
    GreetingGenerationError,
    generate_recommended_prompts,
    generate_stage_welcome,
    visible_length,
)
from src.server.runtime_settings import (
    apply_video_settings,
    SettingsError,
    apply_avatar,
    apply_llm_model,
    apply_llm_behavior,
    apply_mouth_quality,
    apply_musetalk_weights,
    apply_stt_settings,
    apply_tts_settings,
    apply_vad_settings,
    apply_stage_settings,
    apply_stage_background,
    current_snapshot,
    delete_musetalk_weights,
    fetch_llm_catalog,
    musetalk_weights_snapshot,
    quality_from_model,
    vad_snapshot,
    speech_snapshot,
    stage_snapshot,
    apply_reply_rules,
    reply_rules_snapshot,
    validate_recommended_prompts_preview_payload,
    validate_welcome_preview_payload,
)
from src.server.settings.avatar import MUSETALK_WEIGHTS_PENDING_LABEL
from src.server.state import state
from src.server.request_origin import has_local_display, is_loopback_request
from src.config.locale import LOCALE_SPECS, SUPPORTED_LOCALES
from src.tts import google_auth
from src.tts.engines.google import list_google_voices
from src.scene.service import (
    MAX_BACKGROUND_BYTES,
    SceneError,
    add_background,
    archive_background,
    backgrounds_root,
    list_archived_backgrounds,
    list_backgrounds,
    preview_path as background_preview_path,
    render_avatar_preview,
    restore_background,
    scene_service,
)
from src.utils.logging import logger


def _json(payload: dict, status: int = 200) -> web.Response:
    return web.Response(
        status=status,
        content_type="application/json",
        text=json.dumps(payload, ensure_ascii=False),
    )


MAX_IMPORT_VIDEO_BYTES = 2 * 1024**3


def _active_session_count() -> int:
    return len(state.avatar_streams)


def _open_local_path_dialog(kind: str) -> str:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return filedialog.askdirectory() if kind == "directory" else filedialog.askopenfilename(
            filetypes=[("Audio files", "*.wav *.mp3 *.flac *.m4a *.ogg"), ("All files", "*")]
        )
    finally:
        root.destroy()


async def get_settings(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    data = current_snapshot(state.config)
    data["session_count"] = _active_session_count()
    data["switching"] = bool(getattr(state, "switching", False))
    data["ready"] = bool(state.server_ready)
    data["model_ready"] = bool(getattr(state, "model_ready", False))
    data["pending_settings"] = pending_snapshot()
    return _json({"code": 0, "data": data})


async def get_llm_rules(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    return _json({"code": 0, "data": reply_rules_snapshot(state.config)})


async def set_llm_rules(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        result = apply_reply_rules(
            state.config,
            params.get("rules"),
            params.get("expected_revision"),
        )
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("更新 LLM 回覆規則失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def list_llm_models(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    preset = request.rel_url.query.get("preset", "")
    base_url = request.rel_url.query.get("base_url", "")
    result = await fetch_llm_catalog(state.config, cloud_preset=preset, cloud_base_url=base_url)
    return _json({"code": 0, "data": result})


async def set_llm_behavior(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        result = apply_llm_behavior(state.config, params.get("assistant_profile"),
                                    params.get("rules"), params.get("expected_revision"))
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("儲存 Prompt 與規則失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


@defer_when_connected("對話模型", lambda config: current_snapshot(config)["llm"])
async def set_llm_model(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        if "reply_mode" in params:
            # An older console still sends it; streaming is the only mode now.
            logger.info("忽略已不再使用的 reply_mode：串流是唯一的回覆模式")
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            lambda: apply_llm_model(
                state.config,
                params.get("model", ""),
                params.get("provider", ""),
                params.get("system_prompt"),
                params.get("response_max_chars"),
                params.get("board_max_items"),
                params.get("assistant_profile"),
                params.get("semantic_wait_seconds"),
                base_url=params.get("base_url"),
                cloud_preset=params.get("cloud_preset"),
            ),
        )
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("切換 LLM 模型失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def get_vad_settings(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    return _json({"code": 0, "data": vad_snapshot(state.config)})


@defer_when_connected("收音設定", vad_snapshot)
async def set_vad_settings(request):
    """更新 Silero VAD 端點引數。"""
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        loop = asyncio.get_event_loop()
        # 切 silero 會載入模型，別卡住事件迴圈
        result = await loop.run_in_executor(
            None, lambda: apply_vad_settings(state.config, params)
        )
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("切換 VAD 設定失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def get_speech_settings(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    data = dict(speech_snapshot(state.config))
    data["local_path_picker_available"] = is_loopback_request(request) and has_local_display()
    return _json({"code": 0, "data": data})


async def get_stage_settings(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    return _json({"code": 0, "data": stage_snapshot(state.config)})


async def set_stage_settings(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        result = apply_stage_settings(state.config, params)
        if not result['composer_enabled']:
            for session in list(state.voice_sessions.values()):
                if session._presenter == 'stage':
                    session.attachments.clear(drafts_only=True)
                    session._composer_editing = False
                    session._emit('composer_disabled')
                    session._refresh_gate()
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("更新舞台設定失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def preview_stage_welcome(request):
    """Preview scripted or AI-generated stage welcome text without mutating state.config."""
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
    except Exception:
        return _json({"code": -1, "msg": "預覽請求須為合法 JSON"}, status=400)
    try:
        draft = validate_welcome_preview_payload(params, state.config.stage)
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)

    if draft["welcome_mode"] == "scripts":
        text = draft["welcome_text"]
        length = visible_length(text)
        return _json({
            "code": 0,
            "data": {
                "text": text,
                "length": length,
                "in_range": draft["welcome_min_chars"] <= length <= draft["welcome_max_chars"],
                "mode": "scripts",
            },
        })
    try:
        result = await generate_stage_welcome(
            state.config,
            prompt=draft["welcome_prompt"],
            min_chars=draft["welcome_min_chars"],
            max_chars=draft["welcome_max_chars"],
            locale=draft["locale"],
        )
        return _json({"code": 0, "data": {**result, "mode": "ai"}})
    except GreetingGenerationError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=502)
    except Exception:
        logger.exception("預覽舞台歡迎詞失敗")
        return _json({"code": -1, "msg": "AI 歡迎詞生成失敗，請稍後重試"}, status=500)


async def preview_stage_recommended_prompts(request):
    """Preview scripted or AI-generated recommended visitor prompts without mutating state.config."""
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
    except Exception:
        return _json({"code": -1, "msg": "預覽請求須為合法 JSON"}, status=400)
    try:
        draft = validate_recommended_prompts_preview_payload(params, state.config.stage)
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)

    if draft["recommended_prompts_mode"] == "scripts":
        items = draft["recommended_prompts"]
        return _json({
            "code": 0,
            "data": {
                "items": items,
                "count": len(items),
                "mode": "scripts",
                "used_kb": False,
                "kb_names": [],
            },
        })
    try:
        result = await generate_recommended_prompts(
            state.config,
            prompt=draft["recommended_prompts_prompt"],
            count=draft["recommended_prompts_count"],
            max_chars=draft["recommended_prompts_max_chars"],
            use_kb=draft["recommended_prompts_use_kb"],
            locale=draft["locale"],
        )
        return _json({"code": 0, "data": {**result, "mode": "ai"}})
    except GreetingGenerationError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=502)
    except Exception:
        logger.exception("預覽訪客推薦提問失敗")
        return _json({"code": -1, "msg": "AI 推薦提問生成失敗，請稍後重試"}, status=500)


async def get_backgrounds(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    return _json({"code": 0, "data": {
        "items": list_backgrounds(),
        **scene_service.snapshot(),
    }})


async def upload_background(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    root = backgrounds_root()
    root.mkdir(parents=True, exist_ok=True)
    temporary = root / f".upload-{uuid4().hex}"
    try:
        reader = await request.multipart()
        part = await reader.next()
        if part is None or part.name != "background" or not part.filename:
            return _json({"code": -1, "msg": "請選擇背景圖片、GIF 或影片"}, status=400)
        original_name = part.filename
        size = 0
        with temporary.open("wb") as handle:
            while True:
                chunk = await part.read_chunk(size=1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BACKGROUND_BYTES:
                    return _json({"code": -1, "msg": "背景檔案不可超過 100 MB"}, status=413)
                await asyncio.to_thread(handle.write, chunk)
        result = await asyncio.to_thread(add_background, temporary, original_name)
        return _json({"code": 0, "msg": "ok", "data": result})
    except SceneError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    except Exception as exc:
        logger.exception("上傳舞台背景失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)
    finally:
        temporary.unlink(missing_ok=True)


async def select_background(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        if not isinstance(params, dict):
            raise SettingsError("背景設定格式不正確", status=400)
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            apply_stage_background,
            state.config,
            params.get("background_id", ""),
        )
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("切換舞台背景失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def background_preview(request):
    try:
        return web.FileResponse(background_preview_path(request.match_info["background_id"]))
    except SceneError:
        raise web.HTTPNotFound()


async def delete_background(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    background_id = request.match_info.get("background_id", "")
    if background_id in {
        scene_service.snapshot()["background_id"],
        str(getattr(state.config.stage, "background_id", "") or ""),
    }:
        return _json({"code": -1, "msg": "正在使用的背景無法刪除，請先切換背景"}, status=409)
    try:
        archived = archive_background(background_id)
        return _json({"code": 0, "msg": "ok", "data": {
            "background_id": background_id, "archived_as": archived.name,
        }})
    except SceneError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=404)
    except Exception as exc:
        logger.exception("刪除舞台背景失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def archived_backgrounds(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    return _json({"code": 0, "data": {"items": list_archived_backgrounds()}})


async def restore_archived_background(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        background_id = restore_background(request.match_info.get("archive_name", ""))
        return _json({"code": 0, "msg": "ok", "data": {"background_id": background_id}})
    except SceneError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=409)
    except Exception as exc:
        logger.exception("復原舞台背景失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


@defer_when_connected("語音辨識", speech_snapshot)
async def set_stt_settings(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            lambda: apply_stt_settings(
                state.config, params, session_count=_active_session_count()
            ),
        )
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("切換 STT 失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def set_tts_settings(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            lambda: apply_tts_settings(
                state.config, params, session_count=_active_session_count()
            ),
        )
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("切換 TTS 失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def refresh_google_tts_voices(request):
    del request
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        loop = asyncio.get_running_loop()
        voices = await loop.run_in_executor(None, lambda: list_google_voices(refresh=True))
        data = {
            spec.code.lower().replace("-", "_"): voices[spec.code]
            for spec in LOCALE_SPECS
        }
        data.update(
            {
                "voices": {locale: voices[locale] for locale in SUPPORTED_LOCALES},
                "source": voices["source"],
                "cached": voices["cached"],
                "credentials": google_auth.credentials_status(),
            }
        )
        return _json({"code": 0, "msg": "ok", "data": data})
    except Exception as exc:
        logger.exception("刷新 Google Cloud TTS 聲線清單失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def pick_speech_path(request):
    """Open a native local chooser; browser file inputs cannot reveal paths."""
    if not is_loopback_request(request):
        return _json(
            {
                "code": -1,
                "reason": "remote_client",
                "msg": "遠端瀏覽器無法開啟伺服器本機檔案視窗，請直接輸入伺服器上的檔案或資料夾路徑。",
            },
            status=403,
        )
    if not has_local_display():
        return _json(
            {
                "code": -1,
                "reason": "headless",
                "msg": "目前伺服器為無螢幕（headless）環境，無法開啟檔案選擇器，請直接輸入伺服器上的檔案或資料夾路徑。",
            },
            status=400,
        )
    try:
        kind = (await request.json()).get("kind", "file")
        path = await asyncio.to_thread(_open_local_path_dialog, kind)
        return _json({"code": 0, "msg": "ok", "data": {"path": path}})
    except Exception as exc:
        return _json({"code": -1, "msg": f"無法開啟本機檔案選擇器：{exc}"}, status=500)


@defer_when_connected("數位人引擎", lambda config: current_snapshot(config)["avatar"])
async def set_avatar(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        result = await asyncio.to_thread(
            apply_avatar,
            state.config,
            params.get("type", ""),
            params.get("avatar_id", ""),
            session_count=_active_session_count(),
        )
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("切換數字人失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


@defer_when_connected(MUSETALK_WEIGHTS_PENDING_LABEL, musetalk_weights_snapshot)
async def set_musetalk_weights(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        result = await asyncio.to_thread(
            apply_musetalk_weights,
            state.config,
            params.get("weights"),
            session_count=_active_session_count(),
        )
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception:
        logger.exception("切換 MuseTalk 權重失敗")
        return _json({"code": -1, "msg": "切換 MuseTalk 權重失敗，請查看伺服器日誌"}, status=500)


async def get_musetalk_weights(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    data = await asyncio.to_thread(musetalk_weights_snapshot, state.config)
    return _json({"code": 0, "data": data})


MAX_UNET_BYTES = 8 * 1024**3


async def upload_musetalk_weights(request):
    """Add a set of UNet weights; the large ``unet`` part is streamed to disk."""
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    staging = None
    try:
        fields = {"name": "", "description": ""}
        limits = {"config": ("musetalk.json", 1024**2), "unet": ("unet.pth", MAX_UNET_BYTES)}
        reader = await request.multipart()
        staging = await asyncio.to_thread(staging_dir)
        while part := await reader.next():
            if part.name in fields:
                value = bytearray()
                while chunk := await part.read_chunk(4096):
                    value.extend(chunk)
                    if len(value) > 4096:
                        return _json({"code": -1, "msg": "名稱或說明過長"}, status=413)
                fields[part.name] = value.decode("utf-8", "replace").strip()
            elif part.name in limits:
                filename, limit = limits[part.name]
                size = 0
                with (staging / filename).open("wb") as handle:
                    while chunk := await part.read_chunk(1024**2):
                        size += len(chunk)
                        if size > limit:
                            return _json({"code": -1, "msg": f"{filename} 超過大小限制"}, status=413)
                        await asyncio.to_thread(handle.write, chunk)
        await asyncio.to_thread(
            install_weights, staging, fields["name"], fields["description"][:300]
        )
        data = await asyncio.to_thread(musetalk_weights_snapshot, state.config)
        return _json({"code": 0, "msg": "ok", "data": data})
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    except Exception:
        logger.exception("新增 MuseTalk 權重失敗")
        return _json({"code": -1, "msg": "新增 MuseTalk 權重失敗，請查看伺服器日誌"}, status=500)
    finally:
        # A published upload has been renamed away, so this finds nothing.
        if staging is not None:
            await asyncio.to_thread(discard_staging, staging)


async def remove_musetalk_weights(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        data = await asyncio.to_thread(
            delete_musetalk_weights,
            state.config,
            request.match_info.get("weights_id", ""),
            pending_id=pending_payload(MUSETALK_WEIGHTS_PENDING_LABEL).get("weights", ""),
        )
        return _json({"code": 0, "msg": "ok", "data": data})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message}, status=exc.status)
    except Exception:
        logger.exception("刪除 MuseTalk 權重失敗")
        return _json({"code": -1, "msg": "刪除 MuseTalk 權重失敗，請查看伺服器日誌"}, status=500)


async def archived_musetalk_weights(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    items = await asyncio.to_thread(list_archived_weights)
    return _json({"code": 0, "data": {"items": items}})


async def _change_weights_bin(request, change):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        await asyncio.to_thread(change, request.match_info.get("archive_name", ""))
        data = await asyncio.to_thread(musetalk_weights_snapshot, state.config)
        return _json({"code": 0, "msg": "ok", "data": data})
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=409)
    except Exception:
        logger.exception("MuseTalk 權重回收桶操作失敗")
        return _json({"code": -1, "msg": "回收桶操作失敗，請查看伺服器日誌"}, status=500)


async def restore_archived_musetalk_weights(request):
    return await _change_weights_bin(request, restore_weights)


async def purge_archived_musetalk_weights(request):
    return await _change_weights_bin(request, purge_weights)


async def set_video_output(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        result = apply_video_settings(state.config, await request.json())
        result["requires_reconnect"] = bool(_active_session_count())
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message}, status=exc.status)
    except Exception as exc:
        logger.exception("更新數字人輸出解析度失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def set_mouth_quality(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        result = apply_mouth_quality(state.config, params or {})
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("套用嘴型畫質失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def avatar_preview(request):
    avatar_id = request.match_info.get("avatar_id", "")
    preview = resolve_preview_path(avatar_id)
    if preview is None or not preview.is_file():
        return _json({"code": -1, "msg": "預覽圖不存在"}, status=404)
    return web.FileResponse(preview)


async def avatar_scene_preview(request):
    avatar_id = request.match_info.get("avatar_id", "")
    try:
        loop = asyncio.get_running_loop()
        image = await loop.run_in_executor(None, render_avatar_preview, avatar_id)
        return web.Response(body=image, content_type="image/jpeg", headers={"Cache-Control": "no-store"})
    except SceneError:
        raise web.HTTPNotFound()


async def delete_avatar(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    avatar_id = request.match_info.get("avatar_id", "")
    if avatar_id == state.config.model.avatar_id:
        return _json({"code": -1, "msg": "正在使用的數字人無法刪除，請先切換角色"}, status=409)
    if _active_session_count():
        return _json({"code": -1, "msg": "請先結束連線再刪除數字人"}, status=409)
    if import_in_progress():
        return _json({"code": -1, "msg": "數字人正在製作，請稍後再刪除"}, status=409)
    try:
        archived = archive_avatar(avatar_id)
        return _json({"code": 0, "msg": "ok", "data": {
            "avatar_id": avatar_id, "archived_as": archived.name,
        }})
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=404)
    except Exception as exc:
        logger.exception("刪除數字人失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def archived_avatars(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    return _json({"code": 0, "data": {"items": list_archived_avatars()}})


async def restore_archived_avatar(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    if import_in_progress():
        return _json({"code": -1, "msg": "數字人正在製作，請稍後再復原"}, status=409)
    try:
        avatar_id = restore_avatar(request.match_info.get("archive_name", ""))
        return _json({"code": 0, "msg": "ok", "data": {"avatar_id": avatar_id}})
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=409)
    except Exception as exc:
        logger.exception("復原數字人失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def delete_archived_avatar_permanently(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        avatar_id = delete_archived_avatar(request.match_info.get("archive_name", ""))
        return _json({"code": 0, "msg": "ok", "data": {"avatar_id": avatar_id}})
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=404)
    except Exception as exc:
        logger.exception("永久刪除封存數字人失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def import_avatar(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    video_path = None
    job_started = False
    try:
        reader = await request.multipart()
        engine = ""
        avatar_id = ""
        overwrite = False
        green_screen = False
        face_detector = S3FD
        quality = None
        original_name = "upload.mp4"

        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "type":
                engine = (await part.text()).strip()
            elif part.name == "avatar_id":
                avatar_id = (await part.text()).strip()
            elif part.name == "overwrite":
                overwrite = (await part.text()).strip().lower() in {"1", "true", "yes"}
            elif part.name == "green_screen":
                green_screen = (await part.text()).strip().lower() in {"1", "true", "yes"}
            elif part.name == "face_detector":
                face_detector = (await part.text()).strip() or S3FD
            elif part.name == "quality":
                raw = (await part.text()).strip()
                if not raw:
                    continue
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError:
                    return _json({"code": -1, "msg": "嘴型參數格式不正確"}, status=400)
                if not isinstance(parsed, dict):
                    return _json({"code": -1, "msg": "嘴型參數必須是物件"}, status=400)
                quality = parsed
            elif part.name == "video":
                original_name = part.filename or original_name
                suffix = Path(original_name).suffix.lower() or ".mp4"
                if suffix not in VIDEO_EXTS:
                    return _json({"code": -1, "msg": "請上傳 mp4 / mov / webm / avi 影片"}, status=400)
                if video_path is not None:
                    await asyncio.to_thread(_cleanup_upload_path, video_path, root=uploads_dir())
                    video_path = None
                dest_dir = uploads_dir() / uuid4_name()
                dest_dir.mkdir(parents=True, exist_ok=True)
                video_path = dest_dir / f"source{suffix}"
                size = 0
                with video_path.open("wb") as handle:
                    while True:
                        chunk = await part.read_chunk(1024 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > MAX_IMPORT_VIDEO_BYTES:
                            return _json(
                                {"code": -1, "msg": "匯入影片超過大小限制（最大 2 GB）"},
                                status=413,
                            )
                        await asyncio.to_thread(handle.write, chunk)

        if video_path is None or not video_path.is_file() or video_path.stat().st_size == 0:
            return _json({"code": -1, "msg": "請選擇要匯入的影片"}, status=400)

        if quality is not None:
            quality = apply_mouth_quality(state.config, quality)
        else:
            quality = quality_from_model(state.config.model)

        job = start_import_job(
            engine=engine,
            video_path=video_path,
            original_name=original_name,
            avatar_id=avatar_id,
            overwrite=overwrite,
            session_count=_active_session_count(),
            quality=quality,
            green_screen=green_screen,
            face_detector=face_detector,
        )
        job_started = True
        return _json({"code": 0, "msg": "ok", "data": job.to_dict()})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("匯入數字人失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)
    finally:
        if not job_started:
            await asyncio.to_thread(_cleanup_upload_path, video_path, root=uploads_dir())


async def import_avatar_status(request):
    job_id = request.match_info.get("job_id", "")
    job = get_job(job_id)
    if job is None:
        return _json({"code": -1, "msg": "找不到製作任務"}, status=404)
    return _json({"code": 0, "data": job.to_dict()})


def uuid4_name() -> str:
    import uuid

    return uuid.uuid4().hex[:12]
