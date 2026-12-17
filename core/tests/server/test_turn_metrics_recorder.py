# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import pytest

from nova_core.server.turn_metrics_recorder import TurnMetricsRecorder

pytestmark = pytest.mark.conversation


def _recorder(sink=None, events=None):
    events = events if events is not None else []
    return TurnMetricsRecorder(
        lambda: 0.0,
        sink,
        emit=lambda kind, **kw: events.append((kind, kw)),
        played_text=lambda: "played",
        is_current=lambda turn_id, generation: True,
    )


def test_calls_before_a_turn_begins_are_ignored():
    recorder = _recorder()
    recorder.mark_stage_end("x")
    recorder.record_stale_drop("tts", "stale")
    assert recorder.snapshot() is None


def test_turn_metrics_emit_once_with_sink_payload():
    events, persisted = [], []
    recorder = _recorder(persisted.append, events)
    recorder.begin("t1")
    recorder.emit_turn("completed", turn_id="t1")
    recorder.emit_turn("completed", turn_id="t1")
    assert [kind for kind, _ in events] == ["turn_metrics"]
    assert persisted[0]["assistant_response"] == "played"
    assert persisted[0]["terminal_reason"] == "completed"


def test_emit_ignores_other_turns_and_begin_keeps_same_turn():
    events = []
    recorder = _recorder(events=events)
    recorder.begin("t1")
    first = recorder.current
    recorder.begin("t1")
    assert recorder.current is first
    recorder.emit_turn("completed", turn_id="other")
    assert events == []
    recorder.begin("t2")
    assert recorder.current is not first
