# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""設定 API：語音辨識、語音活動偵測、語音合成聲音。"""
from __future__ import annotations

import asyncio
from nova_core.server.runtime_settings import (
    preview_profile_voice,
    SettingsError,
    apply_pronunciations,
    apply_stt_settings,
    apply_vad_settings,
    vad_snapshot,
    speech_snapshot,
    stt_snapshot,
)
from nova_core.server.deferred_settings import defer_when_connected
from nova_core.server.state import state
from nova_core.utils.logging import logger
from nova_core.server.routes.settings.shared import _json, _active_session_count
from nova_contracts.locales import LOCALES
from nova_tts import config_section as tts_section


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


async def set_pronunciations(request):
    """Save the pronunciation rules; they need no disconnect, unlike the engines."""
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        params = await request.json()
    except Exception:
        params = None
    try:
        data = await asyncio.to_thread(apply_pronunciations, state.config, params, tts=state.tts)
        return _json({"code": 0, "msg": "ok", "data": data})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message}, status=exc.status)
    except Exception:
        logger.exception("儲存發音替換失敗")
        return _json({"code": -1, "msg": "發音替換儲存失敗"}, status=500)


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
        audio = await asyncio.to_thread(
            preview_profile_voice, state.config, tts, tts=state.tts, word=body.get("word"),
        )
        return _json({"code": 0, "msg": "ok", "data": {"audio": audio}})
    except SettingsError as exc:
        return _json({"code": -1, "msg": exc.message, **exc.extra}, status=exc.status)
    except Exception:
        logger.exception("設定檔聲音試聽失敗")
        return _json({"code": -1, "msg": "聲音試聽失敗"}, status=500)


async def refresh_google_tts_voices(request):
    del request
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        voices, cred = await asyncio.to_thread(
            lambda: (
                tts_section.list_google_voices(refresh=True),
                tts_section.google_credentials_status(),
            )
        )
        return _json(
            {
                "code": 0,
                "msg": "ok",
                "data": {
                    "voices": {
                        **{locale: voices[locale] for locale in LOCALES},
                        "source": voices["source"],
                        "cached": voices["cached"],
                    },
                    "credentials": cred,
                },
            }
        )
    except Exception as exc:
        logger.exception("刷新 Google Cloud TTS 聲線清單失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)
