# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import asyncio
import threading

import pytest

from nova_core.server.playback_gate import HELD_EVENT_TYPES, PlaybackGate

pytestmark = pytest.mark.conversation


class _Host:
    """Stands in for the session: turn identity, loop and sinks."""

    def __init__(self):
        self.key = ("t1", 1)
        self.closed = False
        self.loop = None
        self.now = 10.0
        self.emitted = []
        self.holds = []
        self.gate = PlaybackGate(
            clock=lambda: self.now,
            current_key=lambda: self.key,
            emit_released=lambda *args: self.emitted.append(args),
            loop=lambda: self.loop,
            is_closed=lambda: self.closed,
            record_routing_hold=self.holds.append,
        )

    def wait_in_thread(self, generation=1):
        done = threading.Event()

        def run():
            self.gate.await_release({"turn_id": "t1", "generation": generation})
            done.set()

        worker = threading.Thread(target=run)
        worker.start()
        return worker, done


def test_hold_is_active_only_for_the_live_turn_and_generation():
    host = _Host()
    assert not host.gate.is_held()
    host.gate.hold("t1", 1)
    assert host.gate.is_held()
    host.key = ("t1", 2)  # fenced: the hold goes stale
    assert not host.gate.is_held()


def test_defer_buffers_only_while_held_and_release_replays_in_order():
    host = _Host()
    assert host.gate.defer("assistant_response_start", "t1", {}) is False
    host.gate.hold("t1", 1)
    assert host.gate.defer("assistant_response_start", "t1", {"a": 1}) is True
    assert host.gate.defer("assistant_response_delta", "t1", {"text": "x"}) is True
    assert host.emitted == []
    host.gate.release("t1", 1)
    assert host.emitted == [
        ("assistant_response_start", "t1", {"a": 1}),
        ("assistant_response_delta", "t1", {"text": "x"}),
    ]
    assert not host.gate.is_held()
    assert host.gate.defer("assistant_response_delta", "t1", {}) is False


def test_defer_ignores_event_types_that_are_not_held():
    host = _Host()
    host.gate.hold("t1", 1)
    assert host.gate.defer("assistant_response_done", "t1", {}) is False


def test_release_with_none_drops_buffered_events_and_records_nothing():
    host = _Host()
    host.gate.hold("t1", 1)
    host.gate.defer("assistant_response_delta", "t1", {})
    host.gate.release("t1", None)
    assert host.emitted == [] and host.holds == []
    assert not host.gate.is_held()


def test_release_for_another_generation_drops_events():
    host = _Host()
    host.gate.hold("t1", 1)
    host.gate.defer("assistant_response_delta", "t1", {})
    host.gate.release("t1", 2)
    assert host.emitted == [] and host.holds == []


def test_release_records_the_wait_measured_from_blocked_at():
    host = _Host()
    host.gate.hold("t1", 1)
    host.gate._note_blocked(("t1", 1), 10.0)
    host.gate._note_blocked(("t1", 1), 99.0)  # first blocked time wins
    host.now = 10.5
    host.gate.release("t1", 1)
    assert host.holds == [0.5]


def test_release_without_a_blocked_thread_records_zero():
    host = _Host()
    host.gate.hold("t1", 1)
    host.gate.release("t1", 1)
    assert host.holds == [0.0]


def test_held_event_types_cover_answer_content():
    assert "assistant_response_delta" in HELD_EVENT_TYPES
    assert "board_item" in HELD_EVENT_TYPES
    assert "assistant_response_done" not in HELD_EVENT_TYPES


def test_await_release_ignores_malformed_or_unheld_eventpoints():
    host = _Host()
    host.gate.await_release({})
    host.gate.await_release({"turn_id": "t1", "generation": "x"})
    host.gate.await_release({"turn_id": "t1", "generation": 1})  # no hold


def test_await_release_wakes_on_release_and_notes_blocking_through_the_loop():
    async def scenario():
        host = _Host()
        host.loop = asyncio.get_running_loop()
        host.gate.hold("t1", 1)
        worker, done = host.wait_in_thread()
        await asyncio.sleep(0.2)
        assert not done.is_set()
        host.now = 10.25
        host.gate.release("t1", 1)
        await asyncio.to_thread(worker.join, 2)
        assert done.is_set()
        return host

    host = asyncio.run(scenario())
    assert len(host.holds) == 1 and host.holds[0] >= 0.0


def test_await_release_returns_on_generation_change():
    host = _Host()
    host.gate.hold("t1", 1)
    worker, done = host.wait_in_thread()
    host.key = ("t1", 2)
    worker.join(2)
    assert done.is_set()


def test_await_release_returns_on_close():
    host = _Host()
    host.gate.hold("t1", 1)
    worker, done = host.wait_in_thread()
    host.closed = True
    worker.join(2)
    assert done.is_set()


def test_await_release_never_blocks_the_session_loop_itself():
    async def scenario():
        host = _Host()
        host.loop = asyncio.get_running_loop()
        host.gate.hold("t1", 1)
        host.gate.await_release({"turn_id": "t1", "generation": 1})  # returns at once

    asyncio.run(asyncio.wait_for(scenario(), 1))


def test_await_release_with_a_closed_loop_drops_the_timing_and_still_waits():
    loop = asyncio.new_event_loop()
    loop.close()
    host = _Host()
    host.loop = loop
    host.gate.hold("t1", 1)
    worker, done = host.wait_in_thread()
    worker.join(0.2)
    assert not done.is_set()
    host.gate.release("t1", 1)
    worker.join(2)
    assert done.is_set()
    assert host.holds == [0.0]  # timing was dropped, never applied off-loop
