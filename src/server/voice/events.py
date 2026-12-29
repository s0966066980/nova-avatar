# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""DataChannel control dispatch, event serialization, board receipts, and idle reset helpers."""
from __future__ import annotations

import asyncio
import json
from typing import Optional

from src.llm.service import acknowledge_session_board_item, clear_session_history
from src.server.voice import register_dep, resolve_dep
from src.utils.logging import logger

MAX_TRACKED_TURN_IDS = 256


def remember_turn_id(
    bucket: dict[str, None], turn_id: str, limit: int = MAX_TRACKED_TURN_IDS
) -> None:
    """Record a finalized/emitted turn ID in FIFO order while keeping memory bounded."""
    bucket[turn_id] = None
    while len(bucket) > limit:
        bucket.pop(next(iter(bucket)))

register_dep("acknowledge_session_board_item", acknowledge_session_board_item)
register_dep("clear_session_history", clear_session_history)


def handle_control(session, raw_message: str) -> None:
    """Dispatch an incoming WebRTC DataChannel JSON control message."""
    try:
        message = json.loads(raw_message)
    except (TypeError, json.JSONDecodeError):
        return
    if not isinstance(message, dict):
        return
    kind = message.get("type")
    if kind == "conversation_settings":
        asyncio.create_task(session._apply_conversation_control(message.get("settings", {})))
        return
    if kind == "proximity_locale_select":
        asyncio.create_task(_handle_proximity_locale_select(session, message.get("locale")))
        return
    if kind == "capture":
        enabled = bool(message.get("enabled"))
        finalize = (
            not enabled
            and bool(message.get("finalize"))
            and session._segmenter is not None
            and session._gate_open
        )
        session._capture_requested = enabled
        session._talk_held = enabled and session._presenter == "console"
        session._manual_pause = not enabled
        if finalize:
            # Preserve the current segment until flush runs in the same
            # ordered worker as resampling/VAD.
            session._gate_open = False
            session._emit("state", state="paused")
            session._finalize_task = asyncio.create_task(session._finalize_capture())
            return
        if enabled and session._output_active:
            return
        session._refresh_gate()
    elif kind == "interrupt":
        asyncio.create_task(session.interrupt())
    elif kind == "board_displayed":
        _handle_board_displayed(session, message)


async def _handle_proximity_locale_select(session, raw_locale: object) -> None:
    """Switch stage locale and speak the second-stage localized welcome greeting."""
    from src.config.locale import normalize_locale
    from src.vision.proximity import resolve_proximity_greeting

    locale = normalize_locale(raw_locale)
    try:
        applied = await session._apply_conversation_control({"locale": locale}, skip_melo_warm=True)
    except Exception as exc:
        logger.warning("[Proximity] Locale switch failed (locale=%s): %s", locale, exc)
        return
    if not applied:
        logger.warning("[Proximity] Locale switch failed (locale=%s)", locale)
        return
    greeting = resolve_proximity_greeting(session.config, locale)
    if not greeting:
        return
    try:
        await session.start_read_aloud_turn(greeting, interrupt=True)
        logger.info("[Proximity] Spoken second-stage greeting (locale=%s)", locale)
    except Exception as exc:
        logger.warning("[Proximity] Skipped second-stage greeting: %s", exc)


def _handle_board_displayed(session, message: dict) -> None:
    turn_id = str(message.get("turn_id") or "")
    board_id = str(message.get("board_id") or "")
    presenter = str(message.get("presenter") or "")
    item_index = message.get("item_index")
    if presenter != session._presenter or not turn_id or board_id != turn_id:
        return
    if isinstance(item_index, bool):
        return
    try:
        item_index = int(item_index)
    except (TypeError, ValueError):
        return
    receipt_key = (turn_id, board_id, item_index, presenter)
    if receipt_key in session._board_display_receipts:
        return
    ack_fn = resolve_dep("acknowledge_session_board_item", acknowledge_session_board_item)
    if ack_fn(
        session.sessionid,
        turn_id=turn_id,
        board_id=board_id,
        item_index=item_index,
        presenter=presenter,
    ):
        session._board_display_receipts.add(receipt_key)


def emit(session, event_type: str, *, turn_id: Optional[str] = None, **payload) -> None:
    """Serialize and send one event over the active DataChannel sink."""
    if session._event_sink is None:
        return
    session._sequence += 1
    event = {
        "type": event_type,
        "seq": session._sequence,
        "turn_id": turn_id if turn_id is not None else session._turn_id,
        **payload,
    }
    try:
        session._event_sink(json.dumps(event, ensure_ascii=False))
    except Exception as exc:
        logger.warning(f"Voice event channel failed closed: {exc}")
        session._event_sink = None
        session._close_gate()


def emit_turn_metrics(
    session,
    terminal_reason: str,
    *,
    turn_id: Optional[str] = None,
) -> None:
    """Emit content-free turn metrics once per turn."""
    target_turn = turn_id or session._turn_id
    if (
        not target_turn
        or target_turn in session._metrics_emitted_turns
        or session._metrics is None
    ):
        return
    snapshot = session._metrics.snapshot()
    if snapshot.get("turn_id") != target_turn:
        return
    remember_turn_id(session._metrics_emitted_turns, target_turn)
    metric_payload = {
        "turn_id": target_turn,
        "terminal_reason": terminal_reason,
        "metrics": snapshot,
    }
    if callable(session._test_result_sink):
        try:
            session._test_result_sink(
                {
                    **metric_payload,
                    "assistant_response": session.played_assistant_text,
                }
            )
        except Exception:
            logger.exception("Persisting voice test result failed")
    session._emit("turn_metrics", **metric_payload)


def on_llm_chunk(session, text: str, eventpoint: dict) -> None:
    """Forward generated text to the event loop without blocking LLM work."""
    if session._closed:
        return
    turn_id = str(eventpoint.get("turn_id") or session._turn_id or "")
    raw_generation = eventpoint.get("generation")
    if not turn_id or raw_generation is None:
        return
    generation = int(raw_generation)
    if not session._is_current(turn_id, generation):
        return
    session._silent_output_frames = 0
    if not text:
        return
    sequence = int(eventpoint.get("llm_sequence", 0))
    loop = session._event_loop
    if loop is None or loop.is_closed():
        return

    def _emit_if_current() -> None:
        if session._is_current(turn_id, generation):
            session._emit(
                "assistant_response_delta",
                turn_id=turn_id,
                sequence=sequence,
                text_delta=text,
            )

    loop.call_soon_threadsafe(_emit_if_current)


def on_board_event(session, payload: dict) -> None:
    """Marshal a board event from the LLM worker thread onto the event loop."""
    if not isinstance(payload, dict):
        return
    payload_turn = payload.get("turn_id") or session._turn_id
    if not payload_turn:
        return
    turn_id = str(payload_turn)
    raw_gen = payload.get("generation")
    generation = int(raw_gen) if raw_gen is not None else session._generation
    if not session._is_current(turn_id, generation):
        return
    loop = session._event_loop
    if loop is not None and not loop.is_closed():
        def _dispatch_if_current() -> None:
            if session._is_current(turn_id, generation):
                dispatch_board_event(session, payload)

        loop.call_soon_threadsafe(_dispatch_if_current)
    else:
        dispatch_board_event(session, payload)


def on_mode_event(session, turn_id: str, mode) -> None:
    """Forward parser-confirmed mode from the worker thread safely."""
    target_turn = str(turn_id)
    generation = session._generation
    if not session._is_current(target_turn, generation):
        return
    value = getattr(mode, "value", str(mode))
    loop = session._event_loop
    if loop is not None and not loop.is_closed():
        def _emit_if_current() -> None:
            if session._is_current(target_turn, generation):
                session._emit(
                    "assistant_response_mode",
                    turn_id=turn_id,
                    mode=value,
                )

        loop.call_soon_threadsafe(_emit_if_current)
    else:
        session._emit("assistant_response_mode", turn_id=turn_id, mode=value)


def dispatch_board_event(session, payload: dict) -> None:
    """Emit structured answer-board events to the connected UI."""
    turn_id = payload.get("turn_id") or session._turn_id
    board_id = str(payload.get("board_id") or turn_id or "")
    if "items" in payload:
        items = payload.get("items") or []
        board_obj = {
            "title": str(payload.get("title") or ""),
            "summary": payload.get("summary"),
            "items": items,
        }
        session._emit("assistant_board", turn_id=turn_id, board_id=board_id, board=board_obj)
        if payload.get("incremental"):
            session._emit("board_end", turn_id=turn_id, board_id=board_id)
            return
        session._emit("board_begin", turn_id=turn_id, board_id=board_id, title=board_obj["title"])
        for idx, item in enumerate(items):
            session._emit(
                "board_item",
                turn_id=turn_id,
                board_id=board_id,
                index=idx,
                title=str(item.get("title") or ""),
                body=str(item.get("content") or item.get("body") or ""),
            )
        session._emit("board_end", turn_id=turn_id, board_id=board_id)
        return

    kind = str(payload.get("kind") or "")
    if kind == "begin":
        session._emit(
            "board_begin",
            turn_id=turn_id,
            board_id=board_id,
            title=str(payload.get("title") or ""),
        )
    elif kind == "item":
        session._emit(
            "board_item",
            turn_id=turn_id,
            board_id=board_id,
            index=int(payload.get("index") or 0),
            title=str(payload.get("title") or ""),
            body=str(payload.get("body") or ""),
        )
    elif kind == "end":
        session._emit("board_end", turn_id=turn_id, board_id=board_id)


def is_conversation_idle(session) -> bool:
    """Return True when no turn, capture flush, or settings switch is active."""
    return (
        not session._closed
        and not session._settings_switching
        and session._turn_id is None
        and session._turn_task is None
        and session._finalize_task is None
        and not session._output_active
        and not session._attachment_busy
    )


def idle_reset_delay(session) -> float:
    stage = getattr(session.config, "stage", None)
    try:
        return float(getattr(stage, "idle_reset_seconds", 10))
    except (TypeError, ValueError):
        return 10.0


def full_reset_delay() -> float:
    return 120.0


def cancel_idle_reset(session) -> None:
    task = session._idle_reset_task
    session._idle_reset_task = None
    if task is not None and not task.done():
        task.cancel()


def schedule_idle_reset(session) -> None:
    """Count down to a visitor conversation reset while the stage sits idle."""
    if (
        session._presenter != "stage"
        or not session._conversation_dirty
        or not session._is_conversation_idle()
    ):
        return
    delay = session._idle_reset_delay()
    if delay <= 0:
        return
    task = session._idle_reset_task
    if task is not None and not task.done():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    session._idle_reset_task = loop.create_task(session._reset_after_idle(delay))


def note_interaction(session) -> None:
    """Restart both idle deadlines without changing capture preferences."""
    session._conversation_dirty = True
    session._cancel_idle_reset()
    session._schedule_idle_reset()


async def reset_after_idle(session, delay: float) -> None:
    """Clear stage display after short delay, then reset visitor session after full delay."""
    try:
        full_delay = session._full_reset_delay()
        short_delay = min(delay, full_delay)
        await asyncio.sleep(short_delay)
        if session._conversation_dirty and session._is_conversation_idle():
            session._emit("board_clear")
            session._emit("answer_clear")
        await asyncio.sleep(max(0.0, full_delay - short_delay))
    except asyncio.CancelledError:
        return
    session._idle_reset_task = None
    if not session._conversation_dirty or not session._is_conversation_idle():
        return
    session.reset_conversation()


def reset_conversation(session) -> None:
    """Forget the previous visitor: history, shown board items and stage content."""
    resolve_dep("clear_session_history", clear_session_history)(session.sessionid)
    session.attachments.clear()
    session._weather_confirmed.clear()
    session._composer_editing = False
    session._board_display_receipts.clear()
    session._history_finalized_turns.clear()
    session._metrics_emitted_turns.clear()
    session._conversation_dirty = False
    session._conversation_epoch += 1
    session._emit("board_clear")
    session._emit("conversation_reset")
    logger.info("Visitor conversation reset session=%s", session.sessionid)
