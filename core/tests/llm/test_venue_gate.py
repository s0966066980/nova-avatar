# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Venue facts come from the knowledge base first; the web never overrides or replaces them (ADR 0024)."""
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from nova_contracts.llm import LlmSettings, WebEvidenceSelection, WebQuote, WebSearchPlan, WebSearchResult, WebSource, WebSummary
from nova_core.server.answer_stages import AnswerInputs, Speak
from nova_core.server.answer_stages import web_search as stage

pytestmark = pytest.mark.conversation

MATCHED = {"status": "matched", "sources": [{"document_name": "venue", "content": "展場開放時間為9：00到18：00"}]}
EMPTY = {"status": "empty", "sources": []}
VENUE_PLAN = WebSearchPlan(search=False, venue=True, query="", reuse=False)


class FakeLlm:
    def __init__(self, plan=None, sources=True, summary="fail"):
        self.plan = plan or WebSearchPlan(search=True, query="q", reuse=False)
        self.sources = sources
        self.summary = summary
        self.calls = []
        self.requests = []

    async def plan_web_search(self, request):
        self.calls.append("plan")
        return self.plan

    async def search_web(self, request):
        self.calls.append("search")
        self.requests.append(request)
        found = ((WebSource(id="s1", title="t", url="https://a.example/x", snippet="s", kind="snippet"),)
                 if self.sources else ())
        return WebSearchResult(status="snippets" if found else "timeout", query="q", sources=found)

    async def summarize_web(self, request):
        self.calls.append("summarize")
        if self.summary == "fail":
            raise RuntimeError("boom")
        return WebSummary(selection=WebEvidenceSelection(mode="quote", items=(WebQuote(source_id="s1", quote="x"),)),
                          quote="the quote")


async def role_confirmed():
    pass


def make_ctx(llm, locale="zh-TW", official=(), allowed=(), name=""):
    cache = SimpleNamespace(previous=lambda role, policy: None, put=lambda *a: None)
    return SimpleNamespace(
        llm=llm, locale=locale, web_cache=cache, attachments=SimpleNamespace(selection=None),
        config=SimpleNamespace(
            profile_web_search={"enabled": True, "allowed_domains": list(allowed)}, profile_id="r",
            llm=SimpleNamespace(venue_identity=SimpleNamespace(
                name=name, description="", official_domains=list(official)))),
        emit=lambda *a, **k: None, stage_start=lambda n: None, stage_end=lambda n: None, is_current=lambda: True,
        role_confirmed=role_confirmed)


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(stage, "llm_settings", lambda config: LlmSettings(
        provider="llamacpp", base_url="http://x/v1", model="m"))


def run(llm, question, rag, locale="zh-TW", **venue):
    return asyncio.run(stage.web_search_stage(
        make_ctx(llm, locale, **venue), AnswerInputs(question, rag), question, None))


def test_matched_knowledge_skips_planner_and_search():
    llm = FakeLlm()
    outcome = run(llm, "展場開放時間", MATCHED)
    assert llm.calls == []
    assert outcome == AnswerInputs("展場開放時間", MATCHED, path="rag_gated_skip")


def test_venue_question_without_knowledge_says_no_data_and_never_searches():
    llm = FakeLlm(plan=VENUE_PLAN)
    outcome = run(llm, "停車費多少", EMPTY)
    assert llm.calls == ["plan"]
    assert isinstance(outcome, Speak) and "現場人員" in outcome.text
    english = run(FakeLlm(plan=VENUE_PLAN), "parking fee", EMPTY, "en-US")
    assert isinstance(english, Speak) and "staff" in english.text


def test_refresh_with_knowledge_falls_back_to_knowledge_when_web_fails():
    llm = FakeLlm(summary="fail")
    outcome = run(llm, "請重新查最新開放時間", MATCHED)
    assert llm.calls == ["plan", "search", "summarize"]
    assert isinstance(outcome, AnswerInputs)
    assert outcome.rag_result == MATCHED
    assert outcome.web_quote is None
    assert outcome.web_result is not None and not outcome.web_result["sources"]
    assert outcome.path == "web_failed_fallback_rag"


def test_refresh_with_empty_search_also_falls_back_to_knowledge():
    outcome = run(FakeLlm(sources=False), "latest opening hours", MATCHED)
    assert isinstance(outcome, AnswerInputs) and outcome.path == "web_failed_fallback_rag"


def test_knowledge_match_disables_direct_web_quote():
    outcome = run(FakeLlm(summary="ok"), "重新查最新版本", MATCHED)
    assert isinstance(outcome, AnswerInputs)
    assert outcome.web_quote is None and outcome.web_selection["items"]


def test_public_question_without_knowledge_is_unchanged():
    outcome = run(FakeLlm(summary="ok"), "Python 最新版本", EMPTY)
    assert isinstance(outcome, Speak) and outcome.text == "the quote"
    failed = run(FakeLlm(summary="fail"), "Python 最新版本", EMPTY)
    assert isinstance(failed, Speak) and "未能整理出" in failed.text


def test_reply_prompt_says_knowledge_wins_and_web_is_unverified():
    from nova_llm.web_search.service import answer_instructions, unverified_instructions
    result = {"status": "snippets", "query": "q", "sources": []}
    assert "以知識庫為準" in answer_instructions(result, None, today="2026-12-01", knowledge_matched=True)
    assert "以知識庫為準" not in answer_instructions(result, None, today="2026-12-01")
    assert "未查證" in unverified_instructions(today="2026-12-01")


def test_adapter_marks_the_web_unverified_only_when_knowledge_answers():
    from nova_contracts.llm import Question, ReplyRequest, RetrievedChunk, WebEvidence
    from nova_llm.adapter import _message

    def request(retrieval):
        return ReplyRequest.model_construct(
            question=Question(text="開放時間"), retrieval=retrieval,
            web=WebEvidence(result=WebSearchResult(status="timeout")))

    chunk = RetrievedChunk(content="9:00-18:00")
    assert "未查證" in _message(request((chunk,))).request_instructions
    assert str(_message(request(()))) == "開放時間"
    assert not hasattr(_message(request(())), "request_instructions")


OFFICIAL = ("venue.example",)


def test_venue_question_searches_only_official_domains_when_configured():
    llm = FakeLlm(plan=WebSearchPlan(search=False, venue=True, query="開放時間", reuse=False), summary="ok")
    outcome = run(llm, "展場開放時間", EMPTY, official=OFFICIAL, allowed=("public.example",), name="海景展館")
    assert llm.calls == ["plan", "search", "summarize"]
    # Official domains stand alone: allowed_domains never joins or replaces them.
    assert llm.requests[0].allowed_domains == OFFICIAL
    assert "開放時間" in llm.requests[0].query and "海景展館" in llm.requests[0].query
    assert isinstance(outcome, Speak) and outcome.text == "the quote"


def test_venue_official_search_failure_falls_back_to_no_data_reply():
    for llm in (FakeLlm(plan=WebSearchPlan(search=False, venue=True, query="停車費", reuse=False), sources=False),
                FakeLlm(plan=WebSearchPlan(search=False, venue=True, query="停車費", reuse=False), summary="fail")):
        outcome = run(llm, "停車費多少", EMPTY, official=OFFICIAL)
        assert isinstance(outcome, Speak) and "現場人員" in outcome.text
        assert llm.calls.count("search") == 1 and llm.requests[0].allowed_domains == OFFICIAL


def test_venue_official_query_falls_back_to_name_and_blocks_without_either():
    plan = WebSearchPlan(search=False, venue=True, query="", reuse=False)
    llm = FakeLlm(plan=plan, summary="ok")
    run(llm, "停車費多少", EMPTY, official=OFFICIAL, name="海景展館")
    assert llm.requests[0].query == "海景展館"
    blocked = FakeLlm(plan=plan)
    outcome = run(blocked, "停車費多少", EMPTY, official=OFFICIAL)
    assert "search" not in blocked.calls and isinstance(outcome, Speak) and "現場人員" in outcome.text


def test_venue_official_result_is_not_cached_for_public_questions():
    puts = []
    ctx = make_ctx(FakeLlm(plan=WebSearchPlan(search=False, venue=True, query="開放時間", reuse=False),
                           summary="ok"), official=OFFICIAL)
    ctx.web_cache.put = lambda *a: puts.append(a)
    asyncio.run(stage.web_search_stage(ctx, AnswerInputs("q", EMPTY), "q", None))
    assert puts == []


def test_venue_refresh_with_knowledge_and_no_official_domains_keeps_knowledge_without_search():
    llm = FakeLlm(plan=WebSearchPlan(search=False, venue=True, query="開放時間", reuse=False))
    outcome = run(llm, "請重新查最新開放時間", MATCHED)
    assert "search" not in llm.calls and isinstance(outcome, AnswerInputs) and outcome.rag_result == MATCHED


def test_venue_refresh_with_knowledge_searches_official_domains_only():
    llm = FakeLlm(plan=WebSearchPlan(search=False, venue=True, query="開放時間", reuse=False), summary="ok")
    outcome = run(llm, "請重新查最新開放時間", MATCHED, official=OFFICIAL, allowed=("public.example",), name="海景展館")
    assert llm.calls == ["plan", "search", "summarize"]
    assert llm.requests[0].allowed_domains == OFFICIAL
    # The knowledge base stays the authority: the web quote must not replace it.
    assert isinstance(outcome, AnswerInputs) and outcome.rag_result == MATCHED
    assert outcome.web_quote is None and outcome.path == "venue_official_web"


def test_venue_refresh_with_knowledge_falls_back_to_knowledge_when_official_search_fails():
    for llm in (FakeLlm(plan=WebSearchPlan(search=False, venue=True, query="開放時間", reuse=False), sources=False),
                FakeLlm(plan=WebSearchPlan(search=False, venue=True, query="開放時間", reuse=False), summary="fail")):
        outcome = run(llm, "請重新查最新開放時間", MATCHED, official=OFFICIAL)
        assert isinstance(outcome, AnswerInputs) and outcome.path == "web_failed_fallback_rag"
        assert outcome.web_result is not None and not outcome.web_result["sources"]


def test_matched_knowledge_without_refresh_still_skips_planner_with_official_domains():
    llm = FakeLlm()
    run(llm, "展場開放時間", MATCHED, official=OFFICIAL)
    assert llm.calls == []


def test_failed_knowledge_lookup_for_a_venue_question_says_cannot_look_up_now():
    for status in ("timeout", "unavailable"):
        rag = {"status": status, "sources": []}
        outcome = run(FakeLlm(plan=VENUE_PLAN), "停車費多少", rag)
        assert isinstance(outcome, Speak) and "暫時無法查詢" in outcome.text and "沒有這項資料" not in outcome.text
        english = run(FakeLlm(plan=VENUE_PLAN), "parking fee", rag, "en-US")
        assert isinstance(english, Speak) and "right now" in english.text and "do not have" not in english.text


def test_unconfigured_or_empty_knowledge_keeps_the_no_data_reply():
    for rag in (None, EMPTY):
        outcome = run(FakeLlm(plan=VENUE_PLAN), "停車費多少", rag)
        assert isinstance(outcome, Speak) and "沒有這項資料" in outcome.text


def test_public_question_is_not_blocked_by_failed_knowledge_lookup():
    outcome = run(FakeLlm(summary="ok"), "Python 最新版本", {"status": "timeout", "sources": []})
    assert isinstance(outcome, Speak) and outcome.text == "the quote"


def test_public_search_keeps_allowed_domains_even_when_official_domains_exist():
    llm = FakeLlm(summary="ok")
    run(llm, "Python 最新版本", EMPTY, official=OFFICIAL, allowed=("public.example",))
    assert llm.requests[0].allowed_domains == ("public.example",)


# --- one path log line per turn, never the question -------------------------

SECRET = "停車費到底多少錢SECRET"
SCORED = {"status": "matched", "sources": [
    {"document_name": "venue", "content": "展場開放時間為9：00到18：00", "score": 0.42},
    {"document_name": "venue", "content": "KBSECRET", "score": 0.91},
    {"document_name": "venue", "content": "other", "score": None}]}


def turn_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("Turn answer path:")]


def run_logged(caplog, llm, question, rag, ctx=None, **venue):
    caplog.set_level(logging.INFO, logger=stage.logger.name)
    asyncio.run(stage.web_search_stage(
        ctx or make_ctx(llm, **venue), AnswerInputs(question, rag), question, None))
    return turn_lines(caplog)


def test_gated_skip_logs_status_top_score_and_path(caplog):
    lines = run_logged(caplog, FakeLlm(), SECRET, SCORED)
    assert lines == ["Turn answer path: rag_status=matched top_score=0.91 path=rag_gated_skip"]
    assert SECRET not in caplog.text and "KBSECRET" not in caplog.text and "9：00" not in caplog.text


def test_missing_scores_log_none(caplog):
    rag = {"status": "matched", "sources": [{"content": "x"}]}
    assert run_logged(caplog, FakeLlm(), SECRET, rag) == [
        "Turn answer path: rag_status=matched top_score=None path=rag_gated_skip"]
    caplog.clear()
    assert run_logged(caplog, FakeLlm(sources=False), SECRET, None) == [
        "Turn answer path: rag_status=None top_score=None path=fixed_reply"]


def test_venue_blocked_is_logged(caplog):
    lines = run_logged(caplog, FakeLlm(plan=VENUE_PLAN), SECRET, EMPTY)
    assert lines == ["Turn answer path: rag_status=empty top_score=None path=venue_blocked"]
    assert SECRET not in caplog.text


def test_official_web_is_logged(caplog):
    lines = run_logged(caplog, FakeLlm(plan=VENUE_PLAN, summary="ok"), SECRET, EMPTY,
                       official=("venue.example",), name="N")
    assert lines[0].endswith("path=venue_official_web")


def test_public_web_answer_logs_web(caplog):
    class Selecting(FakeLlm):
        async def summarize_web(self, request):
            return WebSummary(selection=WebEvidenceSelection(
                mode="quote", items=(WebQuote(source_id="s1", quote="x"),)), quote=None)
    lines = run_logged(caplog, Selecting(), SECRET, EMPTY)
    assert lines == ["Turn answer path: rag_status=empty top_score=None path=web"]
    assert SECRET not in caplog.text


def test_fixed_reply_is_logged(caplog):
    lines = run_logged(caplog, FakeLlm(sources=False), SECRET, EMPTY)
    assert lines == ["Turn answer path: rag_status=empty top_score=None path=fixed_reply"]


def test_web_failed_fallback_rag_is_logged(caplog):
    lines = run_logged(caplog, FakeLlm(sources=False), "請重新查詢" + SECRET, MATCHED)
    assert lines[0].endswith("path=web_failed_fallback_rag")
    assert SECRET not in caplog.text


def test_planner_no_search_logs_no_path_label(caplog):
    plan = WebSearchPlan(search=False, query="", reuse=False)
    lines = run_logged(caplog, FakeLlm(plan=plan), SECRET, EMPTY)
    assert lines == ["Turn answer path: rag_status=empty top_score=None path=none"]


def test_disabled_web_search_logs_nothing(caplog):
    ctx = make_ctx(FakeLlm())
    ctx.config.profile_web_search = {"enabled": False}
    assert run_logged(caplog, FakeLlm(), SECRET, MATCHED, ctx=ctx) == []
