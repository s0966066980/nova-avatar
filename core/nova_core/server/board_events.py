# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Translate board payloads from the LLM worker into client board events."""
from __future__ import annotations

from typing import Callable, Optional


def dispatch_board_event(
    payload: dict,
    current_turn_id: Optional[str],
    emit: Callable[..., None],
) -> None:
    """Translate a board payload into the ordered board events a client expects."""
    turn_id = payload.get("turn_id") or current_turn_id
    board_id = str(payload.get("board_id") or turn_id or "")
    if "items" in payload:
        items = payload.get("items") or []
        board_obj = {
            "title": str(payload.get("title") or ""),
            "summary": payload.get("summary"),
            "items": items,
        }
        emit(
            "assistant_board",
            turn_id=turn_id,
            board_id=board_id,
            board=board_obj,
        )
        if payload.get("incremental"):
            emit("board_end", turn_id=turn_id, board_id=board_id)
            return
        emit(
            "board_begin",
            turn_id=turn_id,
            board_id=board_id,
            title=board_obj["title"],
        )
        for idx, item in enumerate(items):
            emit(
                "board_item",
                turn_id=turn_id,
                board_id=board_id,
                index=idx,
                title=str(item.get("title") or ""),
                body=str(item.get("content") or item.get("body") or ""),
            )
        emit("board_end", turn_id=turn_id, board_id=board_id)
        return

    kind = str(payload.get("kind") or "")
    if kind == "begin":
        emit(
            "board_begin",
            turn_id=turn_id,
            board_id=board_id,
            title=str(payload.get("title") or ""),
        )
        return
    if kind == "item":
        emit(
            "board_item",
            turn_id=turn_id,
            board_id=board_id,
            index=int(payload.get("index") or 0),
            title=str(payload.get("title") or ""),
            body=str(payload.get("body") or ""),
        )
        return
    if kind == "end":
        emit("board_end", turn_id=turn_id, board_id=board_id)
