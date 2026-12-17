# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Console API for Central Weather Administration (CWA) weather tool settings and testing."""
from __future__ import annotations

import asyncio
import json

from aiohttp import web

from src.config.overrides import persist_runtime_overrides
from src.config.schema import WeatherConfig
from src.server.settings.weather import (
    validate_weather_settings,
    weather_snapshot as _weather_snapshot,
)
from src.server.state import state
from src.weather import (
    WeatherQuery,
    resolve_weather_plan,
    weather_reply,
    weather_service,
)


def _json(data: dict, status: int = 200) -> web.Response:
    return web.Response(
        status=status,
        content_type="application/json",
        text=json.dumps(data, ensure_ascii=False),
    )


def weather_snapshot(config) -> dict:
    return _weather_snapshot(config, weather_service_obj=weather_service)


async def get_weather_settings(request) -> web.Response:
    return _json({"code": 0, "data": weather_snapshot(state.config)})


async def put_weather_settings(request) -> web.Response:
    try:
        payload = await request.json()
        current = getattr(state.config, "weather", None) or WeatherConfig()
        next_weather = validate_weather_settings(payload, current)
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    previous = getattr(state.config, "weather", None)
    state.config.weather = next_weather
    try:
        persist_runtime_overrides(state.config)
    except Exception as exc:
        state.config.weather = previous
        return _json({"code": -1, "msg": f"儲存天氣設定失敗：{exc}"}, status=500)
    return _json({"code": 0, "data": weather_snapshot(state.config)})


async def test_weather_query(request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("測試內容必須是物件")
        question = str(payload.get("question") or "").strip()
        if not question or len(question) > 500:
            raise ValueError("測試問題須為 1 至 500 字")
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)

    plan = await asyncio.to_thread(
        resolve_weather_plan,
        state.config,
        question,
        [],
        {},
    )
    if plan.get("route") == "specialist":
        result = await weather_service.query(
            WeatherQuery(
                county=str(plan.get("county") or ""),
                town=str(plan.get("town") or ""),
                kind=str(plan.get("kind") or "forecast"),
                start_date=str(plan.get("start_date") or ""),
                end_date=str(plan.get("end_date") or ""),
            )
        )
        speech_summary, board_summary = weather_reply(result)
        return _json({
            "code": 0,
            "data": {
                "route": "specialist",
                "plan": plan,
                "result": result,
                "summary": speech_summary,
                "board": board_summary,
            },
        })
    if plan.get("route") == "clarify":
        return _json({
            "code": 0,
            "data": {
                "route": "clarify",
                "plan": plan,
                "result": None,
                "summary": str(plan.get("clarification") or ""),
            },
        })
    return _json({
        "code": 0,
        "data": {
            "route": str(plan.get("route") or "answer"),
            "plan": plan,
            "result": None,
            "summary": "此問題未觸發天氣查詢工具（或已停用即時氣象查詢）。",
        },
    })
