# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The playback hold that keeps a speculative answer from clients and the speaker.

A main answer is generated while routing still decides whether it may play
(ADR 0022). The gate holds its answer events and blocks its TTS thread at the
audio boundary until routing releases it or a fence discards it.
"""
from __future__ import annotations

import asyncio
from threading import Event
from typing import Callable, Optional

from nova_core.utils.logging import logger

# Answer content a held turn keeps from clients until routing releases it.
HELD_EVENT_TYPES = frozenset({
    "rag_retrieval",
    "assistant_response_start",
    "assistant_response_delta",
    "assistant_response_mode",
    "assistant_board",
    "board_begin",
    "board_item",
    "board_end",
})


class PlaybackGate:
    """Owns the hold, its release Event, ``blocked_at`` and the held events.

    ``hold``, ``release``, ``defer`` and ``_note_blocked`` run on the session
    loop thread only. ``await_release`` is the one TTS-thread method: it must
    never block the session loop and leaves its wait loop on a generation
    change or close. ``current_key`` and ``is_closed`` are plain unlocked
    attribute reads, called (never captured) so a fence makes the hold stale.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float],
        current_key: Callable[[], tuple[Optional[str], int]],
        emit_released: Callable[[str, Optional[str], dict], None],
        loop: Callable[[], Optional[asyncio.AbstractEventLoop]],
        is_closed: Callable[[], bool],
        record_routing_hold: Callable[[float], None],
    ) -> None:
        self._clock = clock
        self._current_key = current_key
        self._emit_released = emit_released
        self._loop = loop
        self._is_closed = is_closed
        self._record_routing_hold = record_routing_hold
        # (turn_id, generation) of a main answer generated before routing decided.
        self._hold: Optional[tuple[str, int]] = None
        self._released = Event()
        self._released.set()
        self._blocked_at: Optional[float] = None
        self._held_events: list[tuple[str, Optional[str], dict]] = []

    def hold(self, turn_id: str, generation: int) -> None:
        self._held_events = []
        self._blocked_at = None
        self._hold = (turn_id, generation)
        self._released.clear()

    def is_held(self) -> bool:
        """Whether the active turn's answer still waits for routing."""
        hold = self._hold
        return hold is not None and hold == tuple(self._current_key())

    def defer(self, event_type: str, turn_id: Optional[str], payload: dict) -> bool:
        """Buffer a held answer event; True when it was kept back."""
        if event_type in HELD_EVENT_TYPES and self.is_held():
            # Routing may still discard this answer; clients see it on release.
            self._held_events.append((event_type, turn_id, payload))
            return True
        return False

    def release(self, turn_id: str, generation: Optional[int]) -> None:
        """Let a held answer play (``generation``) or drop it (``None``)."""
        hold = self._hold
        blocked_at = self._blocked_at
        held, self._held_events = self._held_events, []
        self._hold = None
        self._blocked_at = None
        self._released.set()
        if generation is None or hold != (turn_id, generation):
            return
        waited = 0.0 if blocked_at is None else self._clock() - blocked_at
        self._record_routing_hold(max(0.0, waited))
        for event_type, event_turn, payload in held:
            self._emit_released(event_type, event_turn, payload)

    def await_release(self, eventpoint: dict) -> None:
        """Block a TTS thread's held answer audio until routing decides."""
        try:
            key = (str(eventpoint["turn_id"]), int(eventpoint["generation"]))
        except (KeyError, TypeError, ValueError):
            return
        if self._hold != key:
            return
        loop = self._loop()
        try:
            if asyncio.get_running_loop() is loop:
                return  # never block the session loop itself
        except RuntimeError:
            pass
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self._note_blocked, key, self._clock())
            except RuntimeError:
                logger.debug("Dropped playback hold timing: session loop closed")
        while (self._hold == key and self._current_key()[1] == key[1]
               and not self._is_closed()):
            self._released.wait(0.05)

    def _note_blocked(self, key, blocked_at: float) -> None:
        if self._hold == key and self._blocked_at is None:
            self._blocked_at = blocked_at
