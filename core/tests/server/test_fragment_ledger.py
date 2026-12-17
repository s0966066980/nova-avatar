# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import pytest

from nova_core.server.fragment_ledger import FragmentLedger

pytestmark = pytest.mark.speech


def test_commit_then_end_in_order():
    ledger = FragmentLedger()
    ledger.register(0, "你好。")
    assert ledger.mark_played(0, active=False, end=True) == (None, False)
    assert ledger.mark_played(0, active=True, end=False) == ("你好。", False)
    assert ledger.is_committed(0) and not ledger.is_ended(0)
    assert ledger.mark_played(0, active=True, end=True) == (None, True)
    assert ledger.mark_played(0, active=True, end=True) == (None, False)
    assert ledger.played_text == "你好。"


def test_register_keeps_first_text_and_unknown_never_commits():
    ledger = FragmentLedger()
    ledger.register(0, "a")
    ledger.register(0, "b")
    assert ledger.texts == {0: "a"}
    assert ledger.mark_played(5, active=True, end=True) == (None, False)


def test_end_state_requires_llm_finished():
    ledger = FragmentLedger()
    assert ledger.all_ended() and not ledger.has_unended()
    ledger.register(0, "a")
    assert not ledger.all_ended() and not ledger.has_unended()
    ledger.llm_finished = True
    assert ledger.has_unended() and not ledger.all_ended()
    ledger.mark_played(0, active=True, end=True)
    assert ledger.all_ended() and not ledger.has_unended()


def test_reset_clears_everything():
    ledger = FragmentLedger()
    ledger.register(0, "a")
    ledger.mark_played(0, active=True, end=True)
    ledger.llm_finished = True
    ledger.reset()
    assert ledger.is_empty() and ledger.played == [] and not ledger.llm_finished
    assert not ledger.is_committed(0) and not ledger.is_ended(0)
