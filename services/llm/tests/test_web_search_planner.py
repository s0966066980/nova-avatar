# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The web-search planner tells venue questions from public-data questions."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from nova_contracts.llm import LlmSettings, VenueIdentity, WebSearchPlan
from nova_llm.adapter import _settings_view
from nova_llm.web_search import planner

pytestmark = pytest.mark.llm


def _config(name="海景展館", description="公開的海景展覽場館", system_prompt="你是導覽員，內部代號 X-7。",
            restriction="內部規則：不得透露員工名單"):
    return SimpleNamespace(llm=SimpleNamespace(
        provider="ollama", model="m", api_key="k", base_url="http://127.0.0.1:1/v1", extra_body={},
        venue_identity=SimpleNamespace(name=name, description=description, official_domains=[]),
        assistant_profile=SimpleNamespace(
            assistant_name="助手自稱", system_prompt=system_prompt, restriction_prompt=restriction)))


def _run(config, question, reply):
    """Run the planner against a fake model; return (decision, user payload, system prompt)."""
    create = AsyncMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(reply)))]))

    class Client:
        def __init__(self, **_):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

    with patch.object(planner, "AsyncOpenAI", Client):
        decision = asyncio.run(planner.plan(config, question, []))
    messages = create.call_args.kwargs["messages"]
    return decision, json.loads(messages[1]["content"]), messages[0]["content"]


def test_venue_question_is_marked_and_not_searched():
    decision, _, _ = _run(_config(), "展場開放時間是幾點？",
                          {"search": False, "query": "", "reuse": False, "venue": True})
    assert decision == {"search": False, "query": "", "reuse": False, "venue": True}


def test_venue_flag_forces_search_off_even_if_model_says_search():
    decision, _, _ = _run(_config(), "展場開放時間是幾點？",
                          {"search": True, "query": "展場 開放時間", "reuse": False, "venue": True})
    # The topic keywords survive for an official-domain lookup; search itself stays off.
    assert decision["venue"] is True and decision["search"] is False and decision["query"] == "展場 開放時間"


def test_public_data_question_keeps_search():
    decision, _, _ = _run(_config(), "Python 最新版本是多少？",
                          {"search": True, "query": "Python latest release", "reuse": False, "venue": False})
    assert decision == {"search": True, "query": "Python latest release", "reuse": False, "venue": False}


def test_planner_receives_venue_identity_but_not_system_or_restriction_prompt():
    _, payload, system = _run(_config(), "停車費多少？",
                              {"search": False, "query": "", "reuse": False, "venue": True})
    assert payload["venue_identity"] == {"name": "海景展館", "description": "公開的海景展覽場館"}
    sent = json.dumps(payload, ensure_ascii=False) + system
    for private in ("X-7", "員工名單", "助手自稱"):
        assert private not in sent


def test_empty_identity_sends_no_identity_text():
    _, payload, _ = _run(_config(name="", description=""), "hi",
                         {"search": False, "query": "", "reuse": False, "venue": False})
    assert "venue_identity" not in payload
    assert "X-7" not in json.dumps(payload, ensure_ascii=False)


def test_identity_description_is_bounded():
    _, payload, _ = _run(_config(description="長" * 5000), "hi",
                         {"search": False, "query": "", "reuse": False, "venue": False})
    assert len(payload["venue_identity"]["description"]) <= 200


def test_the_llm_service_hands_the_planner_everything_it_reads():
    """The adapter builds the planner's configuration; a hand-made one cannot catch a missing field."""
    settings = LlmSettings(provider="ollama", base_url="http://127.0.0.1:1/v1", model="m",
                           venue_identity=VenueIdentity(name="海景展館"))
    _, payload, _ = _run(_settings_view(settings), "票價？",
                         {"search": False, "query": "", "reuse": False, "venue": True})
    assert payload["venue_identity"] == {"name": "海景展館", "description": ""}


def test_missing_venue_field_is_rejected():
    with pytest.raises(ValueError):
        _run(_config(), "hi", {"search": False, "query": "", "reuse": False})


def test_non_bool_venue_is_rejected():
    with pytest.raises(ValueError):
        _run(_config(), "hi", {"search": False, "query": "", "reuse": False, "venue": "yes"})


def test_prompt_and_schema_describe_venue():
    _, _, prompt = _run(_config(), "hi", {"search": False, "query": "", "reuse": False, "venue": False})
    assert "venue" in prompt and "venue" in planner.SCHEMA["required"]


def test_contract_plan_defaults_venue_false():
    assert WebSearchPlan(search=False).venue is False


def test_prompt_blocks_only_questions_whose_subject_is_the_venue():
    _, _, prompt = _run(_config(), "hi", {"search": False, "query": "", "reuse": False, "venue": False})
    # No standalone "names no third party" block: public topics without an entity may search.
    assert "沒有可指名的第三方實體" not in prompt
    assert "「請查最新新聞」=>" in prompt


def test_prompt_treats_clearly_self_referential_questions_as_venue_without_identity():
    _, _, prompt = _run(_config(name="", description=""), "hi",
                        {"search": False, "query": "", "reuse": False, "venue": False})
    assert "你們" in prompt and "本館" in prompt


def test_contract_plan_rejects_venue_with_search():
    with pytest.raises(ValueError):
        WebSearchPlan(search=True, venue=True, query="q")
    assert WebSearchPlan(search=False, venue=True).venue is True
