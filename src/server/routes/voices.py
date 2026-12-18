# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Console-protected API routes for custom reference voice WAV assets."""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
from pathlib import Path
from typing import Any

from aiohttp import web

from src.server.request_origin import is_loopback_request
from src.server.session_guard import extract_client_id, extract_client_role
from src.server.state import state
from src.tts.engines import bluemagpie as bluemagpie_engine
from src.tts.voice_store import (
    MAX_UPLOAD_BYTES,
    VoiceStoreError,
    delete_voice,
    get_voice,
    list_voices,
    resolve_reference_wav,
    save_voice,
)
from src.utils.logging import logger

_MAX_AUDIO_B64_CHARS = ((MAX_UPLOAD_BYTES + 2) // 3) * 4 + 64
_CONSOLE_ONLY_MSG = "僅控制台可管理自訂聲線"


def _json(payload: dict[str, Any], status: int = 200) -> web.Response:
    return web.Response(
        status=status,
        content_type="application/json",
        text=json.dumps(payload, ensure_ascii=False),
    )


def _is_stage_client_id(client_id: str) -> bool:
    if not client_id:
        return False
    if client_id in state.console_client_ids():
        return False
    for sid, owner in state.session_clients.items():
        if owner == client_id and state.session_role(sid) == "stage":
            return True
    return False


def _guard_console_access(request: web.Request, payload: Any = None) -> web.Response | None:
    role = extract_client_role(request, payload)
    if role and role != "console":
        return _json({"code": -1, "msg": _CONSOLE_ONLY_MSG}, status=403)
    client_id = extract_client_id(request, payload)
    if _is_stage_client_id(client_id):
        return _json({"code": -1, "msg": _CONSOLE_ONLY_MSG}, status=403)
    if role != "console" and not is_loopback_request(request):
        return _json({"code": -1, "msg": _CONSOLE_ONLY_MSG}, status=403)
    return None


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _decode_audio_b64(raw_value: Any) -> bytes:
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise VoiceStoreError("請提供有效的 Base64 WAV 音訊資料", status=400)
    raw = raw_value.strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1].strip()
    if len(raw) > _MAX_AUDIO_B64_CHARS:
        raise VoiceStoreError("參考音訊大小不可超過 20 MB", status=413)
    try:
        decoded = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise VoiceStoreError("參考音訊 Base64 編碼不正確", status=400) from exc
    if len(decoded) > MAX_UPLOAD_BYTES:
        raise VoiceStoreError("參考音訊大小不可超過 20 MB", status=413)
    return decoded


async def _parse_multipart_upload(request: web.Request) -> dict[str, Any]:
    reader = await request.multipart()
    fields: dict[str, str] = {}
    audio_bytes: bytes | None = None
    filename: str | None = None

    while True:
        part = await reader.next()
        if part is None:
            break
        name = part.name or ""
        if name in {"file", "audio", "wav"} or part.filename:
            filename = part.filename
            buf = bytearray()
            while True:
                chunk = await part.read_chunk(size=1024 * 1024)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_UPLOAD_BYTES:
                    raise VoiceStoreError("參考音訊大小不可超過 20 MB", status=413)
            audio_bytes = bytes(buf)
        else:
            raw_text = await part.text()
            fields[name] = raw_text

    if (forbidden := _guard_console_access(request, fields)) is not None:
        raise _ForbiddenPayloadError(forbidden)

    if audio_bytes is None:
        raise VoiceStoreError("請選擇要上傳的參考 WAV 檔案", status=400)

    voice_id = fields.get("voice_id", "")
    if "voice_id" not in fields and filename:
        voice_id = Path(filename).stem
    return {
        "voice_id": voice_id,
        "label": fields.get("label"),
        "original_filename": filename,
        "overwrite": _parse_bool(fields.get("overwrite")),
        "audio_bytes": audio_bytes,
    }


async def _parse_json_upload(request: web.Request) -> dict[str, Any]:
    try:
        params = await request.json()
    except Exception as exc:
        raise VoiceStoreError("請求 JSON 格式不正確", status=400) from exc
    if not isinstance(params, dict):
        raise VoiceStoreError("請求內容須為 JSON 物件", status=400)

    if (forbidden := _guard_console_access(request, params)) is not None:
        raise _ForbiddenPayloadError(forbidden)

    raw_b64 = params.get("audio_b64") or params.get("wav_b64") or params.get("audio_base64")
    audio_bytes = _decode_audio_b64(raw_b64)
    return {
        "voice_id": params.get("voice_id", ""),
        "label": params.get("label"),
        "original_filename": params.get("filename") or params.get("original_filename"),
        "overwrite": _parse_bool(params.get("overwrite")),
        "audio_bytes": audio_bytes,
    }


class _ForbiddenPayloadError(Exception):
    def __init__(self, response: web.Response) -> None:
        self.response = response


async def list_custom_voices(request: web.Request) -> web.Response:
    """List available normalized custom reference voices."""
    if (forbidden := _guard_console_access(request)) is not None:
        return forbidden
    try:
        loop = asyncio.get_running_loop()
        voices = await loop.run_in_executor(None, list_voices)
        return _json({"code": 0, "data": {"voices": voices}})
    except VoiceStoreError as exc:
        return _json({"code": -1, "msg": exc.message}, status=exc.status)
    except Exception as exc:
        logger.exception("讀取自訂參考聲線清單失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def upload_custom_voice(request: web.Request) -> web.Response:
    """Upload and normalize a custom reference WAV asset (console-only)."""
    if (forbidden := _guard_console_access(request)) is not None:
        return forbidden
    try:
        content_type = (request.content_type or "").lower()
        if content_type.startswith("multipart/"):
            parsed = await _parse_multipart_upload(request)
        else:
            parsed = await _parse_json_upload(request)

        loop = asyncio.get_running_loop()
        saved = await loop.run_in_executor(
            None,
            lambda: save_voice(
                parsed["voice_id"],
                parsed["audio_bytes"],
                label=parsed["label"],
                original_filename=parsed["original_filename"],
                overwrite=parsed["overwrite"],
            ),
        )
        centroid_ready = bool(saved.get("has_centroid", False))
        if bluemagpie_engine.resolve_bluemagpie_python() is not None:
            try:
                await loop.run_in_executor(
                    None,
                    bluemagpie_engine.extract_custom_voice_centroid,
                    saved["voice_id"],
                )
                saved = await loop.run_in_executor(None, get_voice, saved["voice_id"])
                centroid_ready = bool(saved.get("has_centroid", False))
            except Exception as exc:
                logger.warning(
                    "自動抽取自訂參考聲線 %s 語者向量失敗（將於首次合成時再抽取）: %s",
                    saved["voice_id"],
                    exc,
                )
                centroid_ready = False
        saved = {**saved, "centroid_ready": centroid_ready}
        return _json({"code": 0, "msg": "ok", "data": saved})
    except _ForbiddenPayloadError as exc:
        return exc.response
    except VoiceStoreError as exc:
        return _json({"code": -1, "msg": exc.message}, status=exc.status)
    except Exception as exc:
        logger.exception("上傳自訂參考聲線失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def delete_custom_voice(request: web.Request) -> web.Response:
    """Delete a custom reference voice and its cached centroid (console-only)."""
    if (forbidden := _guard_console_access(request)) is not None:
        return forbidden
    voice_id = request.match_info.get("voice_id", "")
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, delete_voice, voice_id)
        return _json({"code": 0, "msg": "ok", "data": result})
    except VoiceStoreError as exc:
        return _json({"code": -1, "msg": exc.message}, status=exc.status)
    except Exception as exc:
        logger.exception("刪除自訂參考聲線失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)


async def get_custom_voice_audio(request: web.Request) -> web.StreamResponse:
    """Stream a custom reference voice WAV for console admin preview."""
    if (forbidden := _guard_console_access(request)) is not None:
        return forbidden
    voice_id = request.match_info.get("voice_id", "")
    try:
        loop = asyncio.get_running_loop()
        wav_path = await loop.run_in_executor(None, resolve_reference_wav, voice_id)
        return web.FileResponse(
            wav_path,
            headers={"Content-Type": "audio/wav", "Cache-Control": "no-store"},
        )
    except VoiceStoreError as exc:
        return _json({"code": -1, "msg": exc.message}, status=exc.status)
    except Exception as exc:
        logger.exception("讀取自訂參考聲線音訊失敗")
        return _json({"code": -1, "msg": str(exc)}, status=500)
