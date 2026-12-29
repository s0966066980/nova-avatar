# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The LLM layer's ``fake`` engine, driven through the in-process adapter.

The engine answers with fixed spoken text and a board, offline, so these tests
hold the layer's contract (its models, event order, cancellation and turn
commit or discard) on a machine with no model server.
"""
from __future__ import annotations

import re

import pytest
from pydantic import TypeAdapter

from nova_contracts.llm import (
    Board,
    BoardItemShown,
    BoardStart,
    ModelChunk,
    PrewarmRequest,
    Question,
    ReplyDone,
    ReplyEvent,
    ReplyModeChosen,
    ReplyRequest,
    ReplyStarted,
    SessionRef,
    SpeechEnd,
    SpokenDelta,
    TurnCommit,
    TurnRef,
)
from nova_core.config.schema import Config
from nova_llm.adapter import InProcessLlmService
from nova_llm.config_section import llm_session, reply_rules
from nova_llm.engines import ENGINES, FakeLLM, OpenAILLM
from nova_llm.engines.fake import answer_chunks
from nova_llm.prompts import compose_system_prompt
from nova_llm.reply_contract import auto_reply_grammar, simple_answer_needs_board
from nova_llm.request_context import RequestQuestion, with_activation_rule
from nova_llm.router import ReplyMode

pytestmark = pytest.mark.llm

EVENTS = TypeAdapter(ReplyEvent)


def _config(engine: str = "fake") -> Config:
    config = Config()
    config.llm.engine = engine
    config.llm.provider = "ollama"
    config.llm.model = "fake-model"
    return config


def _request(config: Config | None = None, *, turn_id: str = "t1", session_id: int = 7,
             **fields) -> ReplyRequest:
    config = config or _config()
    return ReplyRequest(session=llm_session(config, session_id), question=Question(text="嗨"),
                        rules=reply_rules(config), turn_id=turn_id, **fields)


FULL = dict(reply_mode="auto", report_mode=True, report_board=True, incremental_board=True,
            stream_speech=True)


def test_the_fake_engine_answers_offline_with_spoken_text_and_a_board():
    service = InProcessLlmService()

    events = list(service.reply(_request(**FULL)))

    kinds = [type(event) for event in events]
    assert kinds[0] is ReplyStarted and kinds[-1] is ReplyDone
    assert {ReplyModeChosen, SpokenDelta, SpeechEnd, BoardStart, BoardItemShown, Board} <= set(kinds)
    spoken = "".join(event.text for event in events if isinstance(event, SpokenDelta))
    assert spoken.strip() and events[-1].spoken == spoken.strip()
    board = next(event for event in events if isinstance(event, Board))
    assert board.title and len(board.items) >= 2


def test_every_event_round_trips_through_the_contract_models_in_the_documented_order():
    service = InProcessLlmService()

    events = list(service.reply(_request(**FULL)))

    wire = [EVENTS.validate_json(EVENTS.dump_json(event)) for event in events]
    assert wire == events
    order = [type(event).__name__ for event in events]
    assert order == ["ReplyStarted", "ModelChunk", "ReplyModeChosen", "ModelChunk", "BoardStart",
                     "BoardItemShown", "BoardItemShown", "SpokenDelta", "SpeechEnd", "SpeechEnd",
                     "Board", "ReplyDone"]
    assert all(event.turn_id == "t1" for event in events if hasattr(event, "turn_id"))
    # A spoken delta names the model chunk that carried it, after that chunk's checkpoint.
    chunk = next(e for e in events if isinstance(e, ModelChunk) and e.llm_sequence == 1)
    delta = next(e for e in events if isinstance(e, SpokenDelta))
    assert delta.llm_sequence == chunk.llm_sequence
    assert events.index(chunk) < events.index(delta)


def test_without_the_reporting_flags_the_reply_is_only_text_in_reply_done():
    events = list(InProcessLlmService().reply(_request()))

    assert [type(e) for e in events if not isinstance(e, ModelChunk)] == [ReplyStarted, ReplyDone]
    assert events[-1].spoken == "這是固定的測試回覆。"


class _Script:
    """Model chunks that record how many were pulled and whether the stream was released."""

    def __init__(self, *chunks: str) -> None:
        self.chunks = chunks
        self.pulled = 0
        self.closed = False

    def __call__(self, _message: str):
        try:
            for chunk in self.chunks:
                self.pulled += 1
                yield chunk
        finally:
            self.closed = True


def _service(script: _Script) -> InProcessLlmService:
    return InProcessLlmService(create_engine=lambda **options: FakeLLM(chunks=script, **options))


THREE = ("[[MODE:SIMPLE]]\n[[SPEECH]]\n第一句。", "第二句。", "第三句。\n[[END]]")


def test_cancelling_a_reply_stops_the_model_and_ends_the_events():
    script = _Script(*THREE)
    service = _service(script)
    stream = service.reply(_request(stream_speech=True))

    seen = []
    for event in stream:
        seen.append(event)
        if isinstance(event, ModelChunk) and event.llm_sequence == 1:
            break
    stream.close()

    assert next(stream, None) is None  # no further event after the cancellation
    assert not any(isinstance(event, (SpeechEnd, ReplyDone)) for event in seen)
    assert (script.pulled, script.closed) == (2, True)  # the third chunk was never requested


def test_a_cancelled_turn_that_is_discarded_leaves_no_history():
    service = _service(_Script(*THREE))
    stream = service.reply(_request(stream_speech=True))
    next(stream)
    stream.close()

    assert service.discard_turn(TurnRef(session_id=7, turn_id="t1")).done
    assert service.session_history(SessionRef(session_id=7)).messages == ()
    assert not service.has_session_records(SessionRef(session_id=7)).present


def _history(service) -> list[tuple[str, str]]:
    return [(m.role, m.content) for m in service.session_history(SessionRef(session_id=7)).messages]


def test_a_committed_turn_enters_the_history_once_and_cannot_be_discarded_afterwards():
    service = InProcessLlmService()
    events = list(service.reply(_request(stream_speech=True)))
    assert _history(service) == []  # nothing is remembered before the core commits
    commit = TurnCommit(session_id=7, turn_id="t1", assistant_text=events[-1].spoken,
                        terminal_reason="completed")

    assert service.commit_turn(commit).done
    assert _history(service) == [("user", "嗨"), ("assistant", "這是固定的測試回覆。")]
    assert not service.commit_turn(commit).done
    assert not service.discard_turn(TurnRef(session_id=7, turn_id="t1")).done
    assert _history(service) == [("user", "嗨"), ("assistant", "這是固定的測試回覆。")]


def test_a_discarded_turn_cannot_be_committed_and_the_next_turn_starts_clean():
    service = InProcessLlmService()
    list(service.reply(_request(turn_id="t1")))

    assert service.discard_turn(TurnRef(session_id=7, turn_id="t1")).done
    assert not service.commit_turn(TurnCommit(session_id=7, turn_id="t1", assistant_text="x",
                                              terminal_reason="completed")).done
    list(service.reply(_request(turn_id="t2")))
    assert service.commit_turn(TurnCommit(session_id=7, turn_id="t2", assistant_text="好。",
                                          terminal_reason="completed")).done
    assert _history(service) == [("user", "嗨"), ("assistant", "好。")]


# ---------------------------------------------------------------- selection through config


def test_the_engine_is_chosen_by_the_llm_section_and_is_no_console_endpoint():
    from nova_core.config.loader import dict_to_config
    from nova_core.server.runtime_settings import endpoint_choices

    config = dict_to_config({"llm": {"engine": "fake", "provider": "ollama",
                                     "base_url": "http://127.0.0.1:11434/v1", "model": "m"}})

    assert llm_session(config, 7).settings.engine == "fake"
    listed = endpoint_choices(config)
    assert listed[0]["provider"] == "ollama"
    assert "fake" not in str(listed)


def test_an_engine_name_nobody_provides_is_refused_when_the_configuration_loads():
    from nova_core.config.loader import dict_to_config

    with pytest.raises(ValueError, match="未知的 LLM 引擎"):
        dict_to_config({"llm": {"engine": "fkae"}})


def test_a_configuration_without_an_engine_keeps_the_openai_compatible_client():
    settings = llm_session(_config(engine=""), 7).settings

    assert ENGINES[settings.engine] is OpenAILLM


def test_a_fake_engine_needs_no_model_server_to_prewarm_or_to_answer_for_a_llamacpp_endpoint():
    config = _config()
    config.llm.provider = "llamacpp"
    session = llm_session(config, 7)
    service = InProcessLlmService()

    assert session.settings.local_server is not None
    assert service.prewarm(PrewarmRequest(settings=session.settings,
                                          rules=reply_rules(config))).ready
    assert list(service.reply(_request(config)))[-1].spoken == "這是固定的測試回覆。"


def test_an_empty_scripted_answer_is_a_model_that_says_nothing():
    service = InProcessLlmService(
        create_engine=lambda **options: FakeLLM(chunks=answer_chunks(""), **options))

    events = list(service.reply(_request(stream_speech=True)))

    assert events[-1] == ReplyDone(spoken="", visible="")


@pytest.mark.parametrize("fields, carried", [
    ({"report_mode": True}, True), ({"reply_mode": "auto"}, True),
    ({}, False), ({"reply_mode": "simple"}, False), ({"reply_mode": "board"}, False),
])
def test_the_saved_activation_rule_sits_beside_the_question_only_when_the_model_chooses(fields, carried):
    asked = []

    class Recording(FakeLLM):
        def chat_stream(self, message, *args, **kwargs):
            asked.append(message)
            return super().chat_stream(message, *args, **kwargs)

    service = InProcessLlmService(create_engine=lambda **options: Recording(**options))
    request = _request(**fields)
    rules = request.rules.model_copy(update={"activation": "只在訪客要求時用看板。"})
    list(service.reply(request.model_copy(update={"rules": rules})))

    assert str(asked[0]) == "嗨"  # history and identity checks keep the visitor's words
    assert ("只在訪客要求時用看板。" in getattr(asked[0], "request_instructions", "")) is carried


def test_the_activation_rule_precedes_web_instructions_and_keeps_the_web_flag():
    question = RequestQuestion("問題", "網頁資料")
    question.web_evidence = True

    asked = with_activation_rule(question, "規則")

    rule, web = asked.request_instructions.split("\n\n")
    assert "看板啟用規則" in rule and "\n規則\n" in rule and web == "網頁資料"
    assert rule.endswith("\n問題")  # otherwise small talk is answered by reciting the Rule
    assert asked.web_evidence is True


PROMISE = "安裝通常有幾個步驟。我會用看板詳細說明。"
BOARD_REPLY = ('[[MODE:BOARD]]\n[[SPEECH]]\n不可播出的第二次口語。\n[[BOARD_JSON]]\n'
               '{"title":"安裝","items":[{"title":"準備","content":"確認環境。"},'
               '{"title":"安裝","content":"執行安裝。"}]}\n[[END]]')


def _follow_up_service(spoken, second=BOARD_REPLY):
    asked = []

    def chunks(message):
        asked.append(message)
        if not getattr(message, "board_only", False):
            yield from answer_chunks(spoken)
        elif isinstance(second, Exception):
            raise second
        else:
            yield second

    return InProcessLlmService(create_engine=lambda **options: FakeLLM(chunks=chunks, **options)), asked


def test_a_simple_answer_that_announces_a_board_gets_one_after_its_speech():
    service, asked = _follow_up_service(PROMISE)

    events = list(service.reply(_request(**FULL)))

    kinds = [type(event) for event in events]
    assert "".join(event.text for event in events if isinstance(event, SpokenDelta)).strip() == PROMISE
    assert kinds.index(SpeechEnd) < kinds.index(BoardStart)
    assert [item.title for item in next(e for e in events if isinstance(e, Board)).items] == ["準備", "安裝"]
    assert [event.mode for event in events if isinstance(event, ReplyModeChosen)] == ["simple", "board"]
    sequences = [event.llm_sequence for event in events if isinstance(event, ModelChunk)]
    assert sequences == sorted(set(sequences))  # the core's chunk guard can still fence the turn
    assert events[-1].spoken == PROMISE
    assert len(asked) == 2 and str(asked[1]) == "嗨" and PROMISE in asked[1].request_instructions


def test_an_answer_the_model_wrote_in_simplified_chinese_is_recognised_too():
    service, asked = _follow_up_service("系统安装主要包含以下四个步骤。")

    events = list(service.reply(_request(**FULL)))

    assert len(asked) == 2 and any(isinstance(event, Board) for event in events)


def test_a_failed_board_follow_up_keeps_the_spoken_answer():
    service, _ = _follow_up_service(PROMISE, RuntimeError("down"))

    events = list(service.reply(_request(**FULL)))

    assert events[-1].spoken == PROMISE
    assert not any(isinstance(event, Board) for event in events)


@pytest.mark.parametrize("fields, spoken", [
    (FULL, "目前沒有這項資料。"),
    ({**FULL, "report_board": False}, PROMISE),
    ({**FULL, "reply_mode": "simple"}, PROMISE),
])
def test_no_board_follow_up_when_none_is_missing_or_wanted(fields, spoken):
    service, asked = _follow_up_service(spoken)

    list(service.reply(_request(**fields)))

    assert len(asked) == 1


@pytest.mark.parametrize("question, spoken, needed", [
    ("怎麼安裝", "具體步驟請看看板。", True),
    ("怎麼安裝", "我把步驟整理在看板裡。", True),
    ("怎麼安裝", "系統安裝部署的步驟我整理如下。", True),
    ("怎麼安裝", "系統安裝部署主要包含以下幾個步驟。", True),
    ("怎麼安裝", "系統安裝部署的步驟我整理給您。", True),
    ("怎麼安裝", "先準備環境，接著安裝軟體，最後測試運作。", True),
    ("怎麼安裝", "首先是準備環境，接著是安裝軟體，然後再測試。", True),
    ("how to install", "The steps are on the board.", True),
    ("不要用看板，怎麼安裝", "先準備環境，接著安裝軟體，最後測試運作。", False),
    ("怎麼安裝", "這題不需要用看板。", False),
    ("怎麼安裝", "請告訴我您想安裝哪一種系統。", False),
    ("看板是什麼", "看板是顯示重點的區域。", False),
    ("怎麼安裝", "", False),
])
def test_only_the_answers_own_words_call_for_a_board(question, spoken, needed):
    assert simple_answer_needs_board(question, spoken) is needed


def test_the_follow_up_grammar_allows_only_a_board():
    prompt = compose_system_prompt("角色", reply_mode=ReplyMode.AUTO)

    assert auto_reply_grammar(prompt, max_items=4, board_only=True).startswith("root ::= board\n")
    assert auto_reply_grammar(prompt, max_items=4).startswith("root ::= (simple | board)\n")


def test_board_strings_cannot_swallow_the_end_of_the_envelope():
    grammar = auto_reply_grammar(compose_system_prompt("角色", reply_mode=ReplyMode.AUTO), max_items=4)

    rule = next(line for line in grammar.splitlines() if line.startswith("json-char ::= "))
    plain = re.compile(rule.removeprefix("json-char ::= ").split(" | ")[0])
    assert all(plain.fullmatch(char) for char in "步 a1。/:")
    assert not any(plain.fullmatch(char) for char in '[]{}"\\\n')
