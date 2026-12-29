# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The LLM layer's follow-up questions: only ones the material answers, in the visitor's language."""
from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from nova_contracts.common import ServiceError
from nova_contracts.llm import FollowUpRequest
from nova_core.config.schema import Config
from nova_llm.adapter import InProcessLlmService
from nova_llm.config_section import llm_settings
from nova_llm.follow_ups import FollowUpError, suggest_follow_ups

pytestmark = pytest.mark.conversation

POOL = "高空無邊際泳池長二十五公尺，池邊有水上酒吧。"
KIDS = "有兒童池、兒童遊戲區和水療池。"
FOOD = "威尼斯西餐廳是南歐主題吃到飽。"
BUS = "搭二號公車在古運河站下車。"


def suggest(items, **options):
    complete = AsyncMock(return_value=json.dumps({"items": items}, ensure_ascii=False))
    options = {"question": "介紹一下泳池", "answer": "我們的" + POOL, "material": (POOL, KIDS, FOOD, BUS)} | options
    return asyncio.run(suggest_follow_ups(Config(), complete=complete, **options)), complete


def item(fact, question):
    return {"fact": fact, "question": question}


def test_only_new_questions_with_a_fact_from_the_material_are_offered():
    questions, _ = suggest([
        item(POOL, "泳池有多長？"),  # just said
        item("泳池每天早上七點開放。", "泳池幾點開放？"),  # not in the material
        item(KIDS, "有什麼兒童設施？"),
        item(KIDS, "小孩可以玩什麼？"),  # the same fact again
        item(FOOD, "有什麼餐廳？"),
    ])
    assert questions == ["有什麼兒童設施？", "有什麼餐廳？"]


def test_asked_questions_are_not_offered_again_and_three_are_shown():
    offered = [item(KIDS, "有什麼兒童設施？"), item(FOOD, "有什麼餐廳？"), item(BUS, "怎麼搭公車？"),
               item("頂樓可以看夕陽。", "哪裡看夕陽？"), item("大廳提供免費導覽。", "有導覽嗎？")]
    material = (POOL, KIDS, FOOD, BUS, "頂樓可以看夕陽。", "大廳提供免費導覽。")
    questions, _ = suggest(offered, material=material, asked=("有什麼餐廳？",))
    assert questions == ["有什麼兒童設施？", "怎麼搭公車？", "哪裡看夕陽？"]


@pytest.mark.parametrize("locale, right, wrong", [
    ("zh-TW", "有什麼餐廳？", "What restaurants?"),
    ("en-US", "What restaurants are there?", "有什麼餐廳？"),
    ("ja-JP", "レストランはありますか？", "有什麼餐廳？"),
    ("ko-KR", "식당이 있나요?", "有什麼餐廳？"),
])
def test_a_question_in_another_language_is_dropped(locale, right, wrong):
    questions, complete = suggest([item(KIDS, wrong), item(FOOD, right)], locale=locale)
    assert questions == [right]
    grammar = complete.await_args.args[2]
    assert "fact ::=" in grammar and right[-1] in grammar


def test_without_material_the_model_answers_for_its_own_questions():
    questions, complete = suggest([{"question": "大氣是什麼組成的？"}], material=())
    assert questions == ["大氣是什麼組成的？"]
    assert "fact" not in complete.await_args.args[2]


@pytest.mark.parametrize("raw", ["not json", '{"items":[{}]}', '{"items":["x"]}', "[]"])
def test_an_unreadable_answer_is_one_error(raw):
    with pytest.raises(FollowUpError, match="^延伸詢問產生失敗，已略過本次$"):
        asyncio.run(suggest_follow_ups(Config(), question="q", answer="a", complete=AsyncMock(return_value=raw)))


def test_a_cloud_model_without_permission_never_receives_the_material():
    settings = llm_settings(Config())
    request = FollowUpRequest(settings=settings.model_copy(update={"provider": "openai-gpt"}),
                              question="q", answer="a", material=(POOL,))
    with patch("nova_llm.follow_ups.suggest_follow_ups", AsyncMock(return_value=["可以嗎？"])) as call:
        assert asyncio.run(InProcessLlmService().suggest_follow_ups(request)).questions == ("可以嗎？",)
        assert call.await_args.kwargs["material"] == ()
        asyncio.run(InProcessLlmService().suggest_follow_ups(request.model_copy(update={"settings": settings})))
        assert call.await_args.kwargs["material"] == (POOL,)
        call.side_effect = FollowUpError("略過")
        with pytest.raises(ServiceError, match="略過"):
            asyncio.run(InProcessLlmService().suggest_follow_ups(request))


def test_the_copied_fact_stays_in_the_script_of_the_material():
    from nova_llm.follow_ups import _fact

    assert "\u3040-\u30ff" in _fact("晶圓是圓形的矽片") and "\uac00-\ud7a3" in _fact("晶圓是圓形的矽片")
    assert "\u3040-\u30ff" not in _fact("プールは屋上にあります")
