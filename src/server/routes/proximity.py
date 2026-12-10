# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Console API for opt-in YOLO person-proximity auto-greeting settings."""
from __future__ import annotations

import asyncio
import json

from aiohttp import web

from src.config.overrides import persist_runtime_overrides
from src.config.schema import ProximityConfig
from src.server.settings.proximity import (
    proximity_snapshot,
    validate_proximity_settings,
)
from src.server.state import state
from src.vision.proximity import proximity_service


def _json(data: dict, status: int = 200) -> web.Response:
    return web.Response(
        status=status,
        content_type="application/json",
        text=json.dumps(data, ensure_ascii=False),
    )


async def get_proximity_settings(_request) -> web.Response:
    return _json({"code": 0, "data": proximity_snapshot(state.config, service=proximity_service)})


async def put_proximity_settings(request) -> web.Response:
    try:
        payload = await request.json()
        current = getattr(state.config, "proximity", None) or ProximityConfig()
        next_prox = validate_proximity_settings(payload, current)
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)

    previous = getattr(state.config, "proximity", None)
    state.config.proximity = next_prox
    try:
        persist_runtime_overrides(state.config)
    except Exception as exc:
        state.config.proximity = previous
        return _json({"code": -1, "msg": f"儲存人物靠近設定失敗：{exc}"}, status=500)

    proximity_service.apply_config(state.config, loop=asyncio.get_running_loop())
    return _json({"code": 0, "data": proximity_snapshot(state.config, service=proximity_service)})


async def get_proximity_preview(_request) -> web.Response:
    jpeg = proximity_service.read_preview_jpeg()
    if jpeg is None:
        return _json({"code": -1, "msg": "尚無人物偵測畫面"}, status=404)
    return web.Response(
        status=200,
        body=jpeg,
        content_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )
