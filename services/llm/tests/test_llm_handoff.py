# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The LLM layer's handoff entry: the core hands it members and context, never the role library."""
from __future__ import annotations

from datetime import datetime
import json
from types import SimpleNamespace

import pytest

from nova_llm.handoff import HandoffContext, RoleCandidate, RoutingError, route
from routing_fakes import RoutingStream, routing_client

pytestmark = pytest.mark.conversation

TAIPEI_TODAY = datetime.now().date().isoformat()


def _config(locale="zh-TW"):
    return SimpleNamespace(
        llm=SimpleNamespace(provider="llamacpp", model="gemma-4-E2B_q4_0-it", api_key="",
                            base_url="http://127.0.0.1:18080/v1", extra_body={}),
        conversation=SimpleNamespace(locale=locale))


MAIN = RoleCandidate(id="main", name="主數位人", main=True,
                     description="公司簡介與一般問題。", rules="")
SERVICE = RoleCandidate(id="service", name="客服小幫手", main=False,
                        description="回答會員、訂單與退換貨問題。", rules="會員或訂單問題交給客服。")
WEATHER = RoleCandidate(id="weather", name="天氣小幫手", main=False, description="天氣。", rules="",
                        weather_site={"county": "臺北市", "town": "中正區"})


def test_the_members_and_handoff_rules_the_core_sends_decide_the_target():
    factory, create = routing_client({"target": "service", "clarification": "", "context": "訂單"})
    history = [{"role": "user", "content": "我的訂單到哪了？"}]

    routed = route(_config(), "那退貨呢？", [MAIN, SERVICE],
                   HandoffContext(current_role="main", history=history), client_factory=factory)

    assert routed["target"] == "service" and routed["context"] == "訂單"
    assert routed["decided_by"] == "model"
    prompt = create.call_args.kwargs["messages"][0]["content"]
    data = json.loads(prompt[prompt.index('{"today"'):])
    assert data["current_role"] == "main"
    assert data["roles"][1] == {"id": "service", "name": "客服小幫手", "main": False,
                                "description": "回答會員、訂單與退換貨問題。",
                                "rules": "會員或訂單問題交給客服。", "tools": []}
    assert create.call_args.kwargs["messages"][1:] == [*history, {"role": "user", "content": "那退貨呢？"}]


def test_a_weather_question_uses_the_site_location_the_core_sends():
    factory, create = routing_client("{}")

    routed = route(_config(), "臺北市明天天氣如何？", [MAIN, WEATHER],
                   HandoffContext(current_role="main"), client_factory=factory)

    assert routed["target"] == "weather" and routed["decided_by"] == "keyword"
    assert routed["county"] == "臺北市"
    create.assert_not_called()


def test_the_visitor_location_comes_from_this_conversation_only():
    decision = {"target": "weather", "clarification": "", "county": "臺南市", "town": "東區",
                "kind": "forecast", "start_date": "", "end_date": "", "context": ""}
    factory, _ = routing_client(decision)

    confirmed = route(_config(), "那週末呢？", [MAIN, WEATHER],
                      HandoffContext(current_role="weather", confirmed={"county": "臺南市", "town": "東區"}),
                      client_factory=factory)
    fresh = route(_config(), "那週末呢？", [MAIN, WEATHER],
                  HandoffContext(current_role="weather"), client_factory=factory)

    assert (confirmed["county"], confirmed["town"]) == ("臺南市", "東區")
    # Without this conversation's confirmed place, a guessed county is refused.
    assert fresh["target"] is None and fresh["county"] == ""


@pytest.mark.parametrize("question, history, stays", [
    ("プールは何時から使えますか", [], True),
    ("明日は雨が降りますか", [], False),
    ("那明天呢？", [{"role": "user", "content": "天氣怎麼樣"}, {"role": "assistant", "content": "請問哪個縣市？"}], False)])
def test_only_a_weather_question_is_asked_for_its_county(question, history, stays):
    factory, _ = routing_client({"target": "weather", "clarification": "", "county": "", "town": "",
                                 "kind": "forecast", "start_date": "", "end_date": "", "context": "x"})

    routed = route(_config(), question, [MAIN, WEATHER],
                   HandoffContext(current_role="main", history=history), client_factory=factory)

    assert routed["county"] == ""
    assert (routed["target"] == "main") is stays


def test_an_unusable_decision_is_a_routing_error_of_the_llm_layer():
    factory, _ = routing_client("not json")

    with pytest.raises(RoutingError):
        route(_config(), "你好", [MAIN, SERVICE], HandoffContext(current_role="main"), client_factory=factory)


def _route_stream(decision, current, members, **options):
    stream = RoutingStream(json.dumps(decision, ensure_ascii=False))
    client = SimpleNamespace(close=lambda: None, chat=SimpleNamespace(
        completions=SimpleNamespace(create=lambda **_: stream)))
    routed = route(_config(), "這件事可以幫我嗎？", members, HandoffContext(current_role=current),
                   client_factory=lambda **_: client, **options)
    return routed, stream


def test_the_decision_stops_as_soon_as_the_current_role_keeps_the_turn():
    routed, stream = _route_stream(
        {"target": "main", "clarification": "", "context": "用不到的長前文" * 20}, "main", [MAIN, SERVICE])

    assert (routed["target"], routed["context"], routed["decided_by"]) == ("main", "", "model")
    assert stream.read < len(stream.chunks) and stream.closed


@pytest.mark.parametrize("target", ["service", "clarify"])
def test_a_handoff_or_a_clarification_is_read_to_the_end(target):
    routed, stream = _route_stream(
        {"target": target, "clarification": "先問哪個？", "context": "訂單"}, "main", [MAIN, SERVICE])

    assert routed["target"] == (None if target == "clarify" else target)
    assert (routed["clarification"], routed["context"]) == ("先問哪個？", "訂單")
    assert stream.read == len(stream.chunks) and stream.closed


def test_the_weather_role_keeps_its_place_when_it_stays():
    decision = {"target": "weather", "clarification": "", "county": "臺北市", "town": "中正區",
                "kind": "forecast", "start_date": "", "end_date": "", "context": ""}
    factory, create = routing_client(decision)

    routed = route(_config(), "那出門要注意什麼？", [MAIN, WEATHER],
                   HandoffContext(current_role="weather"), client_factory=factory)

    assert (routed["target"], routed["county"]) == ("weather", "臺北市")
    assert create.call_args.kwargs["stream"] is False
