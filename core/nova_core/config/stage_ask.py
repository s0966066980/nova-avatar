# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""點圖提問：舞台麥克風兩旁的四張圖。Each picture stands for one question the visitor asks by tapping it."""
from __future__ import annotations

import re

ITEMS = 4
MAX_SETS = 12
MAX_NAME = 30
# A question longer than this is read as a paragraph, not as something a visitor says.
MAX_QUESTION = 60
_ICON = re.compile(r"[a-z0-9-]{1,40}")
_COLOR = re.compile(r"#[0-9a-f]{6}")


def default_ask_sets() -> list[dict]:
    def named(name, *items):
        return {"name": name, "items": [
            {"icon": icon, "color": color, "question": question} for icon, color, question in items]}

    return [
        named("福爾摩沙遊艇酒店",
              ("sailboat", "#2a56b0", "搭遊艇要怎麼安排？"), ("pool", "#168a93", "介紹一下泳池"),
              ("fork-knife", "#e58422", "飯店裡有哪些餐廳？"), ("car-front-fill", "#2f9e62", "這裡的停車和公車資訊？")),
        named("一般展場",
              ("cloud-sun-fill", "#3d8fe0", "今天天氣如何？"), ("restroom", "#2a56b0", "洗手間在哪裡？"),
              ("fork-knife", "#e58422", "附近有什麼吃的？"), ("person-raised-hand", "#2f9e62", "你是誰？")),
    ]


def _text(value, label: str, limit: int) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text or len(text) > limit or not text.isprintable():
        raise ValueError(f"{label}須為 1–{limit} 字的單行文字")
    return text


def _matching(value, pattern: re.Pattern, label: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"點圖提問的{label}不正確")
    return value


def validate_ask_sets(value) -> list[dict]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_SETS:
        raise ValueError(f"點圖提問須有 1–{MAX_SETS} 個版本")
    sets = []
    for entry in value:
        items = entry.get("items") if isinstance(entry, dict) else None
        if not isinstance(items, list) or len(items) != ITEMS or not all(isinstance(item, dict) for item in items):
            raise ValueError(f"點圖提問的每個版本須有 {ITEMS} 張圖")
        sets.append({"name": _text(entry.get("name"), "版本名稱", MAX_NAME), "items": [{
            "icon": _matching(item.get("icon"), _ICON, "圖示"),
            "color": _matching(item.get("color"), _COLOR, "顏色"),
            "question": _text(item.get("question"), "點圖提問的問句", MAX_QUESTION),
        } for item in items]})
    return sets


def validate_ask_set(value, sets: list[dict]) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < len(sets):
        raise ValueError("使用中的點圖提問版本不存在")
    return value


def active_questions(stage) -> tuple[str, ...]:
    """What the four pictures on the stage ask right now."""
    return tuple(item["question"] for item in stage.ask_sets[stage.ask_set]["items"])
