# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""設定 API：語音辨識、語音活動偵測、語音合成聲音與聲線模型。"""
from __future__ import annotations

import asyncio
from nova_core.server.runtime_settings import (
    preview_profile_voice,
    SettingsError,
    apply_stt_settings,
    apply_vad_settings,
    vad_snapshot,
    speech_snapshot,
    stt_snapshot,
)
from nova_core.server.deferred_settings import defer_when_connected
from nova_core.server.state import state
from nova_contracts.tts import TtsError, VoiceRef
from nova_core.utils.logging import logger
from nova_core.server.routes.settings.shared import _json, _active_session_count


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
    return _json({"code": 0, "data": await asyncio.to_thread(speech_snapshot, state.config, tts=state.tts)})


@defer_when_connected("語音辨識", stt_snapshot)
async def set_stt_settings(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            lambda: apply_stt_settings(
                state.config, params, session_count=_active_session_count(),
                stt=state.stt,
            ),
        )
        return _json({"code": 0, "msg": "ok", "data": result})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception as exc:
        logger.exception("切換 STT 失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def preview_voice(request):
    """Synthesize a short sentence with a profile's unsaved voice for the profile editor."""
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        body = await request.json()
    except Exception:
        body = None
    tts = body.get("tts") if isinstance(body, dict) else None
    if not isinstance(tts, dict):
        return _json({"code": -1, "msg": "請提供要試聽的聲音設定"}, status=400)
    try:
        # Synthesizing takes seconds.
        audio = await asyncio.to_thread(preview_profile_voice, state.config, tts, tts=state.tts)
        return _json({"code": 0, "msg": "ok", "data": {"audio": audio}})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception:
        logger.exception("設定檔聲音試聽失敗")
        return _json({"code": -1, "msg": "聲音試聽失敗"}, status=500)


def _voice_in_use(voice_id: str) -> bool:
    if state.config is not None and getattr(state.config.tts, "ref_file", "") == voice_id:
        return True
    roles = getattr(state, "roles", None)
    if roles is None:
        return False
    libraries = [getattr(roles, "library", None) or {}]
    try:
        libraries.append(roles.store.load())
    except Exception:
        logger.warning("讀取角色設定失敗，無法確認聲線模型是否仍被引用")
        return True
    return any(profile.get("tts", {}).get("ref_file") == voice_id
               for library in libraries for profile in library.get("profiles", []))


def _archive_unused_voice_model(voice_id: str) -> None:
    if _voice_in_use(voice_id):
        raise TtsError("這個聲線模型正在使用中，請先讓使用它的角色改用其他聲音", status=409)
    state.tts.delete_voice_model(VoiceRef(voice_id=voice_id))


async def delete_tts_voice_model(request):
    """Move an unused voice model to the recycle bin under ``models/tts/.deleted``."""
    voice_id = request.match_info.get("voice_id", "")
    try:
        await asyncio.to_thread(_archive_unused_voice_model, voice_id)
        return _json({"code": 0, "msg": "ok", "data": {"id": voice_id}})
    except TtsError as exc:
        return _json({"code": -1, "msg": exc.message}, status=exc.status)
