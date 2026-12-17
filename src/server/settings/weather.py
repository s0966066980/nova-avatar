# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Central Weather Administration (CWA) runtime settings helpers."""
from __future__ import annotations

from typing import Any, Dict

from src.config.schema import WeatherConfig
from src.weather import COUNTIES, SOURCE, SOURCE_URL, canonical_county, weather_service


def weather_summary(config) -> Dict[str, Any]:
    """Return the compact weather configuration included in current_snapshot."""
    weather_cfg = getattr(config, "weather", None)
    return {
        "enabled": bool(getattr(weather_cfg, "enabled", True)) if weather_cfg is not None else True,
        "county": str(getattr(weather_cfg, "county", "") or ""),
        "town": str(getattr(weather_cfg, "town", "") or ""),
    }


def weather_snapshot(config, *, weather_service_obj: Any = None) -> Dict[str, Any]:
    """Return the full weather settings payload for the console API."""
    svc = weather_service_obj if weather_service_obj is not None else weather_service
    return {
        **weather_summary(config),
        "configured": bool(svc.configured),
        "counties": list(COUNTIES),
        "source": SOURCE,
        "source_url": SOURCE_URL,
    }


def validate_weather_settings(payload: object, current: WeatherConfig) -> WeatherConfig:
    """Validate and normalize CWA default county, town, and enabled flag."""
    if not isinstance(payload, dict):
        raise ValueError("天氣設定內容必須是物件")
    enabled = payload.get("enabled", current.enabled)
    if not isinstance(enabled, bool):
        raise ValueError("啟用狀態必須是布林值")
    raw_county = payload.get("county", current.county)
    if not isinstance(raw_county, str):
        raise ValueError("預設縣市必須是字串")
    county = raw_county.strip().replace("台", "臺")
    if county:
        county = canonical_county(county) or county
        if county not in COUNTIES:
            raise ValueError("預設縣市必須是臺灣 22 個縣市之一或留空")
    raw_town = payload.get("town", current.town)
    if not isinstance(raw_town, str):
        raise ValueError("預設鄉鎮市區必須是字串")
    town = raw_town.strip().replace("台", "臺")
    if len(town) > 40:
        raise ValueError("預設鄉鎮市區不可超過 40 字")
    if not county:
        town = ""
    return WeatherConfig(enabled=enabled, county=county, town=town)
