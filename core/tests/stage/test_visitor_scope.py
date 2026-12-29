# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""A visitor at the stage is not told how to stop or check the machine; the console still is."""
from __future__ import annotations

import asyncio

import pytest

from nova_core.server.answer_stages import AnswerInputs, Speak, StageContext
from nova_core.server.answer_stages.visitor_scope import visitor_scope_stage
from session_fakes import make_session

pytestmark = pytest.mark.conversation

OPERATE = {"content": "執行 bash scripts/start-all.sh 就會啟動服務，按 Ctrl+C 可以停止。", "confident": True}
INSTALL = {"content": "系統安裝部署分成四個步驟，執行 scripts/setup-env.sh 安裝所需套件。", "confident": True}
POOL = {"content": "泳池在頂樓", "confident": True}


def run(sources, *, presenter="stage", locale="zh-TW", status="matched"):
    async def scoped():
        session, _avatar, _events = make_session(None, presenter=presenter)
        session._conversation["locale"] = locale
        session._asked = ("t1", "怎麼關閉系統")
        inputs = AnswerInputs("怎麼關閉系統", {"status": status, "sources": sources})
        try:
            outcome = await visitor_scope_stage(StageContext(session, "t1", 0), inputs, inputs.text, None)
            return outcome, inputs, session._asked
        finally:
            await session.close()

    return asyncio.run(scoped())


@pytest.mark.parametrize("locale, staff", [
    ("zh-TW", "現場人員"), ("en-US", "staff"), ("ja-JP", "スタッフ"), ("ko-KR", "직원")])
def test_operating_the_machine_is_referred_to_the_staff(locale, staff):
    outcome, _inputs, asked = run([OPERATE, POOL], locale=locale)
    assert isinstance(outcome, Speak) and staff in outcome.text
    # Otherwise a following 「謝謝」 would be searched together with it and refused as well.
    assert asked == ("t1", "")


def test_a_greeting_that_barely_matched_is_answered_without_the_commands():
    outcome, _inputs, asked = run([{**OPERATE, "confident": False}])
    assert outcome.rag_result == {"status": "empty", "sources": []}
    assert asked == ("t1", "怎麼關閉系統")


def test_other_passages_still_answer():
    outcome, _inputs, _asked = run([INSTALL, OPERATE, POOL])
    assert outcome.rag_result == {"status": "matched", "sources": [INSTALL, POOL]}


@pytest.mark.parametrize("sources, presenter, status", [
    ([OPERATE], "console", "matched"), ([INSTALL, POOL], "stage", "matched"), ([], "stage", "timeout")])
def test_everything_else_is_left_alone(sources, presenter, status):
    outcome, inputs, _asked = run(sources, presenter=presenter, status=status)
    assert outcome is inputs
