# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""What Japanese and Korean conversations share across the reply path."""

from datetime import date, timedelta
import re

import pytest

from nova_contracts.locales import LOCALES
from nova_core.config.schema import Config, GreetingConfig
from nova_core.greetings.content import validate_content
from nova_core.profiles.language import _TRANSLATIONS, fixed_text
from nova_llm.identity_policy import IdentityPolicy
from nova_llm.reply_contract import AUTO_MODE_PROMPT, auto_reply_grammar, guard_board_summary
from nova_llm.tools.weather_keywords import keyword_route

pytestmark = pytest.mark.conversation

SATURDAY = date(2026, 8, 1)


def test_every_fixed_reply_is_written_in_every_conversation_language():
    for text in _TRANSLATIONS:
        assert len({fixed_text(text, locale) for locale in LOCALES}) == 4
        assert not re.search("[\u3400-\u9fff]", fixed_text(text, "ko-KR"))
        assert re.search("[\u3040-\u30ff]", fixed_text(text, "ja-JP"))


def test_the_grammar_keeps_japanese_and_korean_in_their_own_script():
    def rules(locale):
        text = auto_reply_grammar(AUTO_MODE_PROMPT, max_items=4, locale=locale)
        return dict(line.split(" ::= ", 1) for line in text.splitlines())

    korean, japanese = rules("ko-KR"), rules("ja-JP")
    for name in ("speech", "board-speech"):
        assert korean[name].startswith(r"[\uac00-\ud7a3] ")
        assert japanese[name].startswith("([" + r"\u3041-\u3096")
    for name in ("speech", "board-speech", "json-char"):
        assert r"\u3400-\u9fff" in korean[name]
    assert "gap-j" in japanese["item"]
    # Every rule a grammar uses is defined; llama.cpp refuses the request otherwise.
    for grammar in (korean, japanese):
        for body in grammar.values():
            bare = re.sub(r'"(?:\\.|[^"\\])*"|\[(?:\\.|[^\]\\])*\]', " ", body)
            assert set(re.findall(r"[a-z]+(?:-[a-z]+)*", bare)) <= set(grammar)
    english = rules("en-US")
    for name in ("speech", "board-speech", "json-char"):
        assert r"\u3400-\u9fff" in english[name] and r"\u3400-\u9fff" not in rules("zh-TW")[name]


def test_board_text_cannot_run_away_in_any_language():
    for locale in LOCALES:
        grammar = auto_reply_grammar(AUTO_MODE_PROMPT, max_items=4, locale=locale)
        rules = dict(line.split(" ::= ", 1) for line in grammar.splitlines())
        for name in ("json-string", "item", "gap-j"):
            assert not re.search(r"\]\+|\)\+|json-char\*|\]\*|,\}", rules.get(name, ""))


@pytest.mark.parametrize(("text", "county", "days", "kind"), [
    ("台北の天気はどうですか？", "臺北市", 0, "forecast"),
    ("明日、高雄は雨が降りますか？", "高雄市", 1, "forecast"),
    ("今の台南の気温は？", "臺南市", 0, "current"),
    ("타이베이 날씨 어때요?", "臺北市", 0, "forecast"),
    ("내일 가오슝에 비가 와요?", "高雄市", 1, "forecast"),
    ("지금 타이난 기온이 어떻게 돼요?", "臺南市", 0, "current"),
])
def test_japanese_and_korean_weather_questions_name_a_county_and_day(text, county, days, kind):
    query = keyword_route(text, SATURDAY)
    assert query is not None
    assert (query["county"], query["start_date"], query["kind"]) == (
        county, (SATURDAY + timedelta(days=days)).isoformat(), kind)


@pytest.mark.parametrize("text", ["来週の台北の天気は？", "明後日の台北の天気は？", "다음 주 타이베이 날씨는?", "신주 날씨 어때요?"])
def test_unresolved_dates_and_ambiguous_places_are_left_to_the_model(text):
    assert keyword_route(text, SATURDAY) is None


@pytest.mark.parametrize(("locale", "name", "claim", "introduction"), [
    ("ja-JP", "ノバ", "私はGoogleによって開発された大規模言語モデルです。", "私はノバです。"),
    ("ko-KR", "노바", "저는 구글에서 개발한 언어 모델입니다.", "저는 노바입니다."),
])
def test_model_claims_are_replaced_in_the_conversation_language(locale, name, claim, introduction):
    profile = Config().llm.assistant_profile
    profile.output_locale, profile.assistant_name = locale, name
    profile.restriction_prompt = "不得提供LLM模型資訊。"
    text = IdentityPolicy(profile).redact_identity_disclosures(claim)
    assert introduction in text
    assert "Google" not in text and "구글" not in text


def test_spoken_steps_become_a_board_summary_in_the_conversation_language():
    assert "보드" in guard_board_summary("먼저 표를 사고, 다음에 줄을 서고, 마지막으로 입장합니다.", locale="ko-KR")
    assert "ボード" in guard_board_summary("まず券を買い、次に並び、最後に入場します。", locale="ja-JP")


def test_greeting_scripts_are_kept_for_every_language():
    saved = validate_content({"scripts_ja": [" いらっしゃいませ "], "scripts_ko": ["어서 오세요"]}, required=True)
    assert (saved["scripts_ja"], saved["scripts_ko"]) == (["いらっしゃいませ"], ["어서 오세요"])
    assert GreetingConfig().scripts_ja == []
