# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import pytest

from nova_core.server.board_events import dispatch_board_event

pytestmark = pytest.mark.conversation


def _run(payload, current_turn_id="t-live"):
    events = []
    dispatch_board_event(payload, current_turn_id, lambda kind, **kw: events.append((kind, kw)))
    return events


def test_full_board_expands_to_begin_items_end():
    events = _run({"title": "T", "items": [{"title": "a", "content": "x"}]})
    assert [kind for kind, _ in events] == [
        "assistant_board", "board_begin", "board_item", "board_end"]
    assert events[0][1]["turn_id"] == "t-live"
    assert events[2][1]["body"] == "x"


def test_incremental_board_ends_immediately():
    events = _run({"items": [], "incremental": True, "turn_id": "t1"})
    assert [kind for kind, _ in events] == ["assistant_board", "board_end"]
    assert events[1][1]["board_id"] == "t1"


def test_streamed_kinds_map_to_one_event_and_unknown_is_ignored():
    assert [k for k, _ in _run({"kind": "begin", "title": "T"})] == ["board_begin"]
    assert _run({"kind": "item", "index": 2, "body": "b"})[0][1]["index"] == 2
    assert [k for k, _ in _run({"kind": "end"})] == ["board_end"]
    assert _run({"kind": "bogus"}) == []
