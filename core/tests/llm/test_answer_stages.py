# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The answer stages are two plain lists: a stage can be added, dropped or short-circuit the turn."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace

from nova_core.server import answer_stages
from nova_core.server.answer_stages import web_search
from nova_core.server.answer_stages import AnswerInputs, Speak, run_answer_stages, run_input_stages
from nova_core.server.answer_stages.attachments import attachments_stage
from nova_core.server.answer_stages.retrieval import retrieval_stage
from nova_core.server.answer_stages.visitor_scope import visitor_scope_stage
from nova_core.server.answer_stages.web_search import fixed_reply, web_search_stage
from nova_contracts.llm import Retrieval
import pytest

pytestmark = pytest.mark.conversation

CTX = SimpleNamespace(locale="zh-TW")


def test_the_shipped_stages_and_their_order():
    # Retrieval searches with the question the attachments extended.
    assert answer_stages.INPUT_STAGES == (attachments_stage, retrieval_stage)
    assert answer_stages.ANSWER_STAGES == (visitor_scope_stage, web_search_stage)


def test_input_stages_run_in_order_and_each_extends_the_inputs(monkeypatch):
    async def run():
        async def add_context(ctx, inputs):
            return replace(inputs, text=inputs.text + " +context")

        async def add_retrieval(ctx, inputs):
            return replace(inputs, rag_result={"status": "matched", "sources": [inputs.text]})

        monkeypatch.setattr(answer_stages, "INPUT_STAGES", (add_context, add_retrieval))
        inputs = await run_input_stages(CTX, "question")
        assert inputs == AnswerInputs("question +context", {"status": "matched", "sources": ["question +context"]})

    asyncio.run(run())


def test_a_stale_turn_stops_the_input_stages(monkeypatch):
    async def run():
        calls = []

        async def stale(ctx, inputs):
            calls.append("stale")

        async def never(ctx, inputs):
            calls.append("never")
            return inputs

        monkeypatch.setattr(answer_stages, "INPUT_STAGES", (stale, never))
        assert await run_input_stages(CTX, "question") is None
        assert calls == ["stale"]

    asyncio.run(run())


def test_with_no_stages_the_question_goes_through_unchanged(monkeypatch):
    async def run():
        monkeypatch.setattr(answer_stages, "INPUT_STAGES", ())
        monkeypatch.setattr(answer_stages, "ANSWER_STAGES", ())
        inputs = await run_input_stages(CTX, "question")
        assert inputs == AnswerInputs("question", None)
        assert await run_answer_stages(CTX, inputs, "question", None) is inputs

    asyncio.run(run())


def test_a_new_answer_stage_is_just_another_entry_in_the_list(monkeypatch):
    async def run():
        seen = []

        async def note_role(ctx, inputs, question, role_plan):
            seen.append((question, role_plan))
            return replace(inputs, text=inputs.text + "!")

        monkeypatch.setattr(answer_stages, "ANSWER_STAGES", (note_role,))
        outcome = await run_answer_stages(CTX, AnswerInputs("hi", None), "hi", {"role": "a"})
        assert outcome == AnswerInputs("hi!", None)
        assert seen == [("hi", {"role": "a"})]

    asyncio.run(run())


def test_a_stage_that_speaks_ends_the_stages(monkeypatch):
    async def run():
        async def speak(ctx, inputs, question, role_plan):
            return Speak("fixed")

        async def never(ctx, inputs, question, role_plan):
            raise AssertionError("a stage after Speak must not run")

        monkeypatch.setattr(answer_stages, "ANSWER_STAGES", (speak, never))
        assert await run_answer_stages(CTX, AnswerInputs("hi", None), "hi", None) == Speak("fixed")

    asyncio.run(run())


def test_a_stale_turn_stops_the_answer_stages(monkeypatch):
    async def run():
        async def stale(ctx, inputs, question, role_plan):
            return None

        monkeypatch.setattr(answer_stages, "ANSWER_STAGES", (stale,))
        assert await run_answer_stages(CTX, AnswerInputs("hi", None), "hi", None) is None

    asyncio.run(run())


def test_the_web_search_fixed_replies_follow_the_evidence():
    base = AnswerInputs("q", None)
    assert fixed_reply(CTX, base) is None
    assert "未能整理出" in fixed_reply(CTX, replace(base, web_selection={"mode": "x", "items": []}))
    assert fixed_reply(CTX, replace(base, web_selection={"items": [1]}, web_quote="the quote")) == "the quote"
    assert "最新資訊尚未查證" in fixed_reply(CTX, replace(base, web_result={"sources": []}))
    english = SimpleNamespace(locale="en-US")
    assert fixed_reply(english, replace(base, web_result={"sources": []})).startswith("I could not retrieve")


def _retrieval(sites_config, selection):
    asked = []

    async def retrieve(request):
        asked.append(request)
        return Retrieval(status="empty")

    ctx = SimpleNamespace(
        config=sites_config, rag_selection=selection, previous_question="", retrieval_budget=1,
        llm=SimpleNamespace(retrieve=retrieve), emit=lambda *_a, **_k: None, stage_start=lambda _n: None,
        stage_end=lambda _n: None, is_current=lambda: True)
    asyncio.run(retrieval_stage(ctx, AnswerInputs("泳池幾點開", None)))
    return asked


def _role(enabled, official=(), allowed=()):
    return SimpleNamespace(
        profile_web_search={"enabled": enabled, "allowed_domains": list(allowed)},
        llm=SimpleNamespace(venue_identity=SimpleNamespace(official_domains=list(official))))


def test_the_roles_own_websites_are_searched_with_or_without_a_knowledge_base():
    off = {"enabled": False, "dataset_ids": ["kb"], "document_ids": []}
    [request] = _retrieval(_role(True, official=["hotel.example.com"], allowed=["gov.example.org"]), off)
    assert request.site_domains == ("hotel.example.com",), "a domain for public searches is not the venue's own"
    assert request.dataset_ids == ()
    [request] = _retrieval(_role(True, allowed=["hotel.example.com"]), off)
    assert request.site_domains == ("hotel.example.com",)
    assert _retrieval(_role(False, official=["hotel.example.com"]), off) == [], "no web access, no site"
    [request] = _retrieval(_role(True), {**off, "enabled": True})
    assert request.dataset_ids == ("kb",) and request.site_domains == ()


@pytest.mark.parametrize("confident", [True, False])
def test_only_a_sure_match_stops_the_web_search(monkeypatch, confident):
    planned = []

    async def plan(request):
        planned.append(request["question"])

    monkeypatch.setattr(web_search, "llm_settings", lambda _config: None)
    monkeypatch.setattr(web_search, "WebSearchPlanRequest", lambda **request: request)
    ctx = SimpleNamespace(
        config=_role(True), emit=lambda *_a, **_k: None, stage_start=lambda _n: None, stage_end=lambda _n: None,
        web_cache=SimpleNamespace(previous=lambda *_a: None), is_current=lambda: False,
        llm=SimpleNamespace(plan_web_search=plan))
    inputs = AnswerInputs("q", {"status": "matched", "sources": [{"content": "x", "confident": confident}]})
    found = asyncio.run(web_search.search(ctx, inputs, "介紹一下泳池", None))
    if confident:
        assert found.path == "rag_gated_skip" and not planned
    else:
        assert found is None and planned == ["介紹一下泳池"]
