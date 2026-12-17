# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Multilingual (zh-TW, en-US, ja-JP, ko-KR) tests for LLM, knowledge refusal, and STT sync."""

from __future__ import annotations

import pytest

from src.llm.reply_contract import first_sentence_prompt, guard_board_summary


@pytest.mark.parametrize(
    ("locale", "expected_fragment"),
    [
        ("zh-TW", "15 字"),
        ("en-US", "12 words"),
        ("ja-JP", "20"),
        ("ko-KR", "15"),
    ],
)
def test_first_sentence_prompt_covers_all_four_locales(locale: str, expected_fragment: str):
    prompt = first_sentence_prompt(locale)
    assert expected_fragment in prompt
    assert "[[SPEECH]]" in prompt


def test_first_sentence_prompt_distinguishes_all_four_locales():
    prompts = {
        loc: first_sentence_prompt(loc)
        for loc in ("zh-TW", "en-US", "ja-JP", "ko-KR")
    }
    assert len(set(prompts.values())) == 4


@pytest.mark.parametrize(
    ("locale", "enumerated_text", "clean_text"),
    [
        (
            "zh-TW",
            "首先檢查網路，其次重啟服務，最後確認日誌。",
            "系統目前運作正常，請放心使用。",
        ),
        (
            "en-US",
            "First check the network, then restart the service, and finally verify the logs.",
            "The system is running normally right now.",
        ),
        (
            "ja-JP",
            "まずネットワークを確認し、次にサービスを再起動し、最後にログを確認してください。",
            "システムは現在正常に動作しています。",
        ),
        (
            "ko-KR",
            "먼저 네트워크를 확인하고, 다음으로 서비스를 재시작한 뒤, 마지막으로 로그를 확인하세요.",
            "시스템이 현재 정상적으로 작동하고 있습니다.",
        ),
    ],
)
def test_guard_board_summary_replaces_enumerations_for_all_four_locales(
    locale: str, enumerated_text: str, clean_text: str
):
    guarded = guard_board_summary(enumerated_text, locale=locale)
    assert guarded != enumerated_text
    assert guard_board_summary(clean_text, locale=locale) == clean_text


def test_guard_board_summary_returns_distinct_localized_fallbacks():
    fallbacks = {
        "zh-TW": guard_board_summary("第一點說明，第二點說明。", locale="zh-TW"),
        "en-US": guard_board_summary("The steps are login and verify.", locale="en-US"),
        "ja-JP": guard_board_summary("1番目の手順と2番目の手順です。", locale="ja-JP"),
        "ko-KR": guard_board_summary("첫 번째 단계와 두 번째 단계입니다.", locale="ko-KR"),
    }
    assert len(set(fallbacks.values())) == 4


def test_response_protocol_format_recovery_covers_all_four_locales():
    from src.llm.response_protocol import FORMAT_RECOVERY_MESSAGES, ResponseProtocolParser
    from src.llm.router import ReplyMode

    recovered = {}
    for locale in ("zh-TW", "en-US", "ja-JP", "ko-KR"):
        parser = ResponseProtocolParser(mode=ReplyMode.SIMPLE, output_locale=locale)
        parser.feed("<think>only reasoning</think>")
        tail, _board = parser.flush()
        assert tail == [FORMAT_RECOVERY_MESSAGES[locale]]
        recovered[locale] = parser.speech_text
    assert len(set(recovered.values())) == 4


class _StubLLM:
    pass


@pytest.mark.parametrize(
    ("locale", "expected_board_title", "expected_lang_keywords"),
    [
        ("zh-TW", "看板回覆", ("臺灣繁體中文",)),
        ("en-US", "Answer details", ("English", "Chinese")),
        ("ja-JP", "回答ボード", ("Japanese", "日本語")),
        ("ko-KR", "답변 보드", ("Korean", "한국어")),
    ],
)
def test_base_llm_injects_locale_instruction_and_board_title(
    locale: str, expected_board_title: str, expected_lang_keywords: tuple[str, ...]
):
    from types import SimpleNamespace
    from src.llm.base import BaseLLM
    from src.llm.router import ReplyMode

    captured_prompts: list[str] = []

    class DummyLLM(BaseLLM):
        def chat_stream(self, message: str, system_prompt: str | None = None):
            captured_prompts.append(system_prompt or "")
            yield '[[SPEECH]]\nSummary.\n[[BOARD_JSON]]\n{"title":"T","items":[{"title":"A","content":"B"}]}\n[[END]]'

    config = SimpleNamespace(
        llm=SimpleNamespace(
            assistant_profile=SimpleNamespace(
                system_prompt="You are a guide.",
                output_locale=locale,
                enforce_output_locale=False,
                assistant_name="",
                forbidden_self_names=[],
                restriction_prompt="",
            ),
            board=SimpleNamespace(max_items=4),
            model="test-model",
        ),
        reply_streaming=None,
    )
    llm = DummyLLM(config)
    board_events: list[dict] = []
    llm.generate_response(
        "Hello",
        stream_to_avatar=False,
        reply_mode=ReplyMode.BOARD,
        datainfo={"on_board": board_events.append, "incremental_board": True, "turn_id": "t1"},
        rag_context="【參考資料】這是一段中文知識庫內容。",
    )
    assert len(captured_prompts) == 1
    prompt = captured_prompts[0]
    for kw in expected_lang_keywords:
        assert kw in prompt
    # Must instruct that even Chinese knowledge-base documents don't override stage language
    if locale != "zh-TW":
        assert "knowledge base" in prompt.lower() or "reference" in prompt.lower()
    begin_events = [e for e in board_events if e.get("kind") == "begin"]
    assert begin_events and begin_events[0]["title"] == expected_board_title


def test_resolve_refusal_message_covers_all_four_locales_and_preserves_custom():
    from src.knowledge.settings import DEFAULT_REFUSAL_MESSAGES, resolve_refusal_message

    resolved = {}
    for locale in ("zh-TW", "en-US", "ja-JP", "ko-KR"):
        msg = resolve_refusal_message(None, locale)
        assert msg == DEFAULT_REFUSAL_MESSAGES[locale]
        assert resolve_refusal_message({"refusal_message": "Custom refusal"}, locale) == "Custom refusal"
        resolved[locale] = msg
    assert len(set(resolved.values())) == 4


@pytest.mark.parametrize(
    ("locale", "configured_asr_lang", "expected"),
    [
        ("zh-TW", "auto", "zh"),
        ("en-US", "zh", "en"),
        ("ja-JP", "zh", "ja"),
        ("ko-KR", "auto", "ko"),
        (None, "auto", "auto"),
        ("", "auto", "auto"),
        (None, "zh", "zh"),
    ],
)
def test_resolve_asr_language_maps_stage_locale_and_preserves_auto(
    locale: str | None, configured_asr_lang: str, expected: str
):
    from types import SimpleNamespace
    from src.server.conversations import resolve_asr_language

    config = SimpleNamespace(asr=SimpleNamespace(language=configured_asr_lang))
    assert resolve_asr_language(config, locale) == expected


def test_whisper_asr_normalizes_locale_codes_and_preserves_auto():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from src.asr.engines.whisper import WhisperASR

    engine = WhisperASR.__new__(WhisperASR)
    engine.language = "auto"
    engine.model = Mock()
    engine.model.transcribe.return_value = ([], SimpleNamespace(language="ja"))

    engine._transcribe("dummy.wav", language="ja-JP")
    assert engine.model.transcribe.call_args.kwargs["language"] == "ja"

    engine._transcribe("dummy.wav", language="auto")
    assert engine.model.transcribe.call_args.kwargs["language"] is None


def test_voice_session_syncs_whisper_language_on_locale_switch_and_turn():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock, patch
    import numpy as np
    from src.config.schema import ASRConfig, ConversationConfig, TTSConfig, LLMConfig, AssistantProfileConfig
    from src.server.voice_session import VoiceTurnSession

    config = SimpleNamespace(
        asr=ASRConfig(type="whisper", language="auto"),
        tts=TTSConfig(type="edgetts"),
        llm=LLMConfig(assistant_profile=AssistantProfileConfig()),
        conversation=ConversationConfig(),
        vad=SimpleNamespace(type="silero", silence_duration=0.4),
    )

    avatar = SimpleNamespace(config=config)
    session = VoiceTurnSession(sessionid=901, avatar=avatar, config=config)
    session._asr = SimpleNamespace(
        supports_language_options=True,
        set_language=Mock(),
        transcribe=Mock(return_value={"text": "こんにちは", "confidence": 0.95}),
    )
    session.interrupt = AsyncMock()
    session._generate_turn = AsyncMock()

    async def _run():
        with patch("src.server.conversations.warm_voice", new=AsyncMock()):
            await session.apply_conversation({"locale": "ja-JP"})
        session._asr.set_language.assert_called_with("ja")

        audio = np.full(16000, 1000, dtype=np.int16)
        await session._process_turn(
            audio, 16000, "turn-ja", session._generation, speech_ms=600
        )
        assert session._asr.transcribe.call_args.kwargs["language"] == "ja"

    asyncio.run(_run())


def test_openai_llm_appends_zh_tw_per_turn_hint_without_polluting_history():
    from unittest.mock import Mock
    from src.config.schema import Config
    from src.llm.engines.openai import OpenAILLM

    config = Config()
    config.llm.assistant_profile.output_locale = "zh-TW"
    engine = OpenAILLM(config=config, api_key="test")
    engine.observe_context = False
    client = Mock()
    client.chat.completions.create.return_value = []
    engine._client = client

    transaction = engine.begin_history_turn("Tell me about Taipei", turn_id="zh-1")
    list(engine.chat_stream("Tell me about Taipei", "system", history_transaction=transaction))
    sent = client.chat.completions.create.call_args.kwargs["messages"][-1]["content"]
    assert sent.endswith("[本輪互動語系：繁體中文（臺灣用語）。請一律以繁體中文作答。]")
    engine.commit_history_turn(transaction, assistant_text="台北是臺灣的首都。", terminal_reason="completed")
    assert engine.conversation_history[0]["content"] == "Tell me about Taipei"


def test_compose_system_prompt_strips_conflicting_zh_lines_for_non_zh_locales():
    from src.llm.prompts import compose_system_prompt

    base_prompt = (
        "你是一位親切的導覽員。\n"
        "10. 一律使用「繁體中文」（臺灣用語）回答，語音為臺灣口音，請勿使用簡體字\n"
        "請一律使用中文。\n"
        "保持專業且有禮貌。"
    )

    zh_composed = compose_system_prompt(base_prompt, output_locale="zh-TW")
    assert "一律使用「繁體中文」" in zh_composed
    assert "請一律使用中文。" in zh_composed

    for locale in ("en-US", "ja-JP", "ko-KR"):
        non_zh = compose_system_prompt(base_prompt, output_locale=locale)
        assert "一律使用「繁體中文」" not in non_zh
        assert "請一律使用中文。" not in non_zh
        assert "保持專業且有禮貌。" in non_zh




