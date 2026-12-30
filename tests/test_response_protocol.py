import time
import unittest

from src.config.schema import Config
from src.llm.base import BaseLLM
from src.llm.engines.openai import OpenAILLM
from src.llm.response_protocol import (
    BoardItem,
    BoardPayload,
    FORMAT_RECOVERY_MESSAGE,
    ResponseProtocolParser,
    ThinkFilter,
)
from src.llm.router import ReplyMode


class ThinkFilterTests(unittest.TestCase):
    def test_single_chunk_think(self):
        filter_ = ThinkFilter()
        out = filter_.feed("<think>internal reasoning</think>實際回覆")
        tail = filter_.flush()
        self.assertEqual("".join(out + tail), "實際回覆")

    def test_split_think_tags(self):
        filter_ = ThinkFilter()
        chunks = [
            "前言",
            "<th",
            "ink>",
            "思考過程一",
            "思考過程二",
            "</thi",
            "nk>",
            "正式回答",
        ]
        out = []
        for c in chunks:
            out.extend(filter_.feed(c))
        out.extend(filter_.flush())
        self.assertEqual("".join(out), "前言正式回答")

    def test_multiple_think_blocks(self):
        filter_ = ThinkFilter()
        out = filter_.feed("<think>think1</think>speech1<think>think2</think>speech2")
        out.extend(filter_.flush())
        self.assertEqual("".join(out), "speech1speech2")

    def test_unclosed_think_block(self):
        filter_ = ThinkFilter()
        out = filter_.feed("<think>never closed reasoning...")
        out.extend(filter_.flush())
        self.assertEqual("".join(out), "")


class ResponseProtocolParserTests(unittest.TestCase):
    def test_board_marker_can_arrive_one_character_at_a_time(self):
        parser = ResponseProtocolParser(mode=ReplyMode.AUTO)
        raw = ('[[MODE:BOARD]][[SPEECH]]看板摘要。[[BOARD_JSON]]'
               '{"title":"部署","items":[{"title":"準備","content":"檢查環境。"}]}[[END]]')
        speech = []
        for char in raw:
            speech.extend(parser.feed(char))
        tail, board = parser.flush()
        self.assertEqual("".join(speech + tail).strip(), "看板摘要。")
        self.assertIsNotNone(board)
        self.assertEqual(board.items[0].content, "檢查環境。")

    def test_simple_mode_stream(self):
        parser = ResponseProtocolParser(mode=ReplyMode.SIMPLE)
        out = []
        for c in ["你好", "，這是一般", "回覆。"]:
            out.extend(parser.feed(c))
        out.extend(parser.flush()[0])
        self.assertEqual("".join(out), "你好，這是一般回覆。")
        self.assertIsNone(parser.board_payload)

    def test_simple_mode_with_think(self):
        parser = ResponseProtocolParser(mode=ReplyMode.SIMPLE)
        out = []
        for c in ["<th", "ink>思考</think>", "簡單回答"]:
            out.extend(parser.feed(c))
        out.extend(parser.flush()[0])
        self.assertEqual("".join(out), "簡單回答")

    def test_simple_mode_suppresses_split_raw_json_and_returns_recovery(self):
        parser = ResponseProtocolParser(mode=ReplyMode.SIMPLE)
        speech = []
        for chunk in ('{"tit', 'le":"建議","items":[]}'):
            speech.extend(parser.feed(chunk))
        tail, board = parser.flush()

        self.assertEqual("".join(speech + tail), FORMAT_RECOVERY_MESSAGE)
        self.assertIsNone(board)
        self.assertTrue(parser.structured_payload_suppressed)

    def test_board_mode_full_chunk(self):
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        raw = (
            "[[SPEECH]]\n"
            "這是一段整體結論與語音摘要。\n"
            "[[BOARD_JSON]]\n"
            '{\n  "title": "建議架構",\n  "summary": "三層設計",\n  "items": [\n'
            '    {"title": "Router", "content": "規則優先"},\n'
            '    {"title": "LLM", "content": "單一模型"}\n'
            "  ]\n}\n"
            "[[END]]"
        )
        speech = parser.feed(raw)
        flush_speech, board = parser.flush()
        all_speech = "".join(speech + flush_speech).strip()
        self.assertEqual(all_speech, "這是一段整體結論與語音摘要。")
        self.assertIsNotNone(board)
        self.assertEqual(board.title, "建議架構")
        self.assertEqual(board.summary, "三層設計")
        self.assertEqual(len(board.items), 2)
        self.assertEqual(board.items[0].title, "Router")
        self.assertEqual(board.items[0].content, "規則優先")

    def test_board_mode_split_chunks(self):
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        chunks = [
            "[[SPE",
            "ECH]]\n",
            "第一句語音。",
            "第二句語音。",
            "\n[[BO",
            "ARD_JSON]]\n",
            '{"title": "專案清單", "items": [',
            '{"title": "項目一", "content": "內容一"},',
            '{"title": "項目二", "content": "內容二"}',
            "]}\n",
            "[[E",
            "ND]]",
        ]
        speech = []
        for c in chunks:
            speech.extend(parser.feed(c))
        flush_speech, board = parser.flush()
        all_speech = "".join(speech + flush_speech).strip()

        self.assertEqual(all_speech, "第一句語音。第二句語音。")
        self.assertIsNotNone(board)
        self.assertEqual(board.title, "專案清單")
        self.assertEqual(len(board.items), 2)

    def test_first_speech_chunk_latency_guarantee(self):
        """Speech chunks must be yielded immediately without waiting for BOARD_JSON."""
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        first_feed = parser.feed("[[SPEECH]]\n首句即時輸出。")
        self.assertTrue(len(first_feed) > 0)
        self.assertIn("首句即時輸出。", "".join(first_feed))
        # Board JSON has not arrived yet
        self.assertIsNone(parser.board_payload)

    def test_board_markdown_fenced_json(self):
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        raw = (
            "[[SPEECH]]\n摘要回答\n"
            "[[BOARD_JSON]]\n"
            "```json\n"
            '{"title": "Fenced", "items": [{"title": "T", "content": "C"}]}\n'
            "```\n"
            "[[END]]"
        )
        speech = parser.feed(raw)
        flush_speech, board = parser.flush()
        self.assertEqual("".join(speech + flush_speech).strip(), "摘要回答")
        self.assertIsNotNone(board)
        self.assertEqual(board.title, "Fenced")
        self.assertEqual(len(board.items), 1)

    def test_malformed_json_fallback_does_not_crash(self):
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        raw = (
            "[[SPEECH]]\n語音摘要正常生成。\n"
            "[[BOARD_JSON]]\n"
            "{malformed json, invalid\n"
            "[[END]]"
        )
        speech = parser.feed(raw)
        flush_speech, board = parser.flush()
        self.assertEqual("".join(speech + flush_speech).strip(), "語音摘要正常生成。")
        # Board parse failed safely, returns None, does not crash
        self.assertIsNone(board)

    def test_max_items_truncation(self):
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD, max_items=3)
        items_json = ", ".join(
            [f'{{"title": "Item {i}", "content": "Content {i}"}}' for i in range(10)]
        )
        raw = f'[[SPEECH]]\n短答\n[[BOARD_JSON]]\n{{"title": "10 items", "items": [{items_json}]}}\n[[END]]'
        parser.feed(raw)
        _, board = parser.flush()
        self.assertIsNotNone(board)
        self.assertEqual(len(board.items), 3)

    def test_model_omits_speech_tag(self):
        """Tolerate models that start directly with speech text."""
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        chunks = [
            "這是直接說出的語音內容，沒有 SPEECH 標記。\n",
            "[[BOARD_JSON]]\n",
            '{"title": "無標記看板", "items": [{"title": "A", "content": "B"}]}\n',
            "[[END]]",
        ]
        speech = []
        for c in chunks:
            speech.extend(parser.feed(c))
        flush_speech, board = parser.flush()
        all_speech = "".join(speech + flush_speech).strip()
        self.assertEqual(all_speech, "這是直接說出的語音內容，沒有 SPEECH 標記。")
        self.assertIsNotNone(board)
        self.assertEqual(board.title, "無標記看板")

    def test_model_outputs_only_speech(self):
        """If model outputs only text without board markup, return all as speech."""
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        speech = parser.feed("模型只產出了純文字回答，沒有任何看板標記。")
        flush_speech, board = parser.flush()
        all_speech = "".join(speech + flush_speech).strip()
        self.assertEqual(all_speech, "模型只產出了純文字回答，沒有任何看板標記。")
        self.assertIsNone(board)


class EndToEndProtocolStreamingTests(unittest.TestCase):
    def test_board_lists_split_across_chunks_never_reach_tts_or_history(self):
        from types import SimpleNamespace
        for summary in (
            "部署需先確認環境準備，再執行安裝操作，最後進行功能測試。",
            "三個步驟是環境檢查與安全配置，以及版本相容性驗證。",
            "First check the environment, then install the service, finally run the tests.",
        ):
            with self.subTest(summary=summary):
                class ListLLM(OpenAILLM):
                    def chat_stream(self, message, system_prompt=None, **kwargs):
                        raw = ('[[MODE:BOARD]][[SPEECH]]' + summary + '[[BOARD_JSON]]'
                               '{"title":"部署","items":[{"title":"環境","content":"確認依賴版本。"}]}[[END]]')
                        for offset in range(0, len(raw), 3):
                            yield raw[offset:offset + 3]
                spoken, boards = [], []
                llm = ListLLM(Config(), api_key='test', model='any-model')
                result = llm.generate_response('部署流程', SimpleNamespace(
                    put_msg_txt=lambda text, info: spoken.append(text)), reply_mode=ReplyMode.AUTO,
                    datainfo={'on_board': boards.append})
                self.assertNotIn(summary, ''.join(spoken))
                self.assertNotIn(summary, repr(llm.conversation_history))
                self.assertIn('看板', result)
                self.assertEqual(len(boards[-1]['items']), 1)

    def test_simple_mode_keeps_requested_spoken_steps(self):
        class SpokenLLM(OpenAILLM):
            def chat_stream(self, message, system_prompt=None, **kwargs):
                yield '[[MODE:SIMPLE]][[SPEECH]]首先檢查環境，其次安裝，最後測試。[[END]]'
        result = SpokenLLM(Config(), api_key='test', model='any-model').generate_response(
            '只用口述說明', stream_to_avatar=False, reply_mode=ReplyMode.AUTO)
        self.assertEqual(result, '首先檢查環境，其次安裝，最後測試。')

    def test_lfm_tool_only_reply_recovers_without_poisoning_history(self):
        class ToolOnlyLLM(OpenAILLM):
            def chat_stream(self, message, system_prompt=None, **kwargs):
                yield "<|tool_call_st"
                yield "art|>[BOARD(MODE:BOARD)]<|tool_call_end|>"

        class Avatar:
            def __init__(self):
                self.fragments = []
            def put_msg_txt(self, text, datainfo=None):
                self.fragments.append(text)

        avatar = Avatar()
        llm = ToolOnlyLLM(Config(), api_key="test", model="test-model")
        result = llm.generate_response(
            "請列出系統安裝部署四步驟", avatar,
            reply_mode=ReplyMode.AUTO,
            datainfo={"on_mode": lambda mode: None},
        )
        self.assertEqual(result, FORMAT_RECOVERY_MESSAGE)
        self.assertEqual("".join(avatar.fragments), FORMAT_RECOVERY_MESSAGE)
        self.assertNotIn("BOARD(", repr(llm.conversation_history))

    def test_mode_marker_inside_tool_call_cannot_become_spoken_text(self):
        parser = ResponseProtocolParser(mode=ReplyMode.AUTO)
        output = []
        for chunk in ("<|tool_", "call_start|>[SIMPLE[MODE:SIMPLE], ",
                      "[[SPEECH]]internal tool data]<|tool_call_end|>",
                      "[[MODE:SIMPLE]][[SPEECH]]真正的回答。"):
            output.extend(parser.feed(chunk))
        final, _ = parser.flush()
        self.assertEqual("".join(output + final), "真正的回答。")

    def test_generate_response_never_falls_back_to_suppressed_raw_json(self):
        class RawJsonLLM(BaseLLM):
            def chat_stream(self, message, system_prompt=None, **kwargs):
                del message, system_prompt, kwargs
                yield '{"tit'
                yield 'le":"建議","items":[]}'

        result = RawJsonLLM(Config()).generate_response(
            "請給我建議",
            stream_to_avatar=False,
            reply_mode=ReplyMode.SIMPLE,
        )

        self.assertEqual(result, FORMAT_RECOVERY_MESSAGE)
        self.assertNotIn('"title"', result)

    def test_board_mode_speech_streamed_to_avatar_board_sent_to_callback(self):
        class MockStreamingLLM(BaseLLM):
            def chat_stream(self, message, system_prompt=None, **kwargs):
                del message, system_prompt
                yield "<think>模型正在思考中</think>"
                yield "[[SPE"
                yield "ECH]]\n"
                yield "第一部分口語結論。"
                yield "第二部分口語補充。"
                yield "\n[[BOARD_JSON]]\n"
                yield '{"title": "建議架構", "summary": "說明", "items": ['
                yield '{"title": "第一點", "content": "詳細說明一"},'
                yield '{"title": "第二點", "content": "詳細說明二"}'
                yield "]}\n[[END]]"

        class RecordingAvatar:
            def __init__(self):
                self.fragments = []
                self.notified_chunks = []

            def put_msg_txt(self, text, datainfo=None):
                self.fragments.append(text)

            def notify_llm_chunk(self, text, eventpoint=None):
                self.notified_chunks.append(text)

        avatar = RecordingAvatar()
        board_events = []

        llm = MockStreamingLLM(Config())
        result = llm.generate_response(
            "請規劃架構",
            avatar,
            reply_mode=ReplyMode.BOARD,
            datainfo={
                "turn_id": "turn-test-1",
                "generation": 1,
                "on_board": board_events.append,
            },
        )

        # 1. Spoken result contains only the speech summary
        self.assertIn("第一部分口語結論", result)
        self.assertIn("第二部分口語補充", result)
        self.assertNotIn("[[SPEECH]]", result)
        self.assertNotIn("[[BOARD_JSON]]", result)
        self.assertNotIn("[[END]]", result)
        self.assertNotIn("<think>", result)
        self.assertNotIn("模型正在思考中", result)

        # 2. Avatar put_msg_txt never received board markup or think tags
        combined_avatar_text = "".join(avatar.fragments)
        self.assertNotIn("[[BOARD_JSON]]", combined_avatar_text)
        self.assertNotIn("[[SPEECH]]", combined_avatar_text)
        self.assertNotIn("模型正在思考中", combined_avatar_text)

        # 3. Board event was emitted with structured BoardPayload
        self.assertEqual(len(board_events), 1)
        board_data = board_events[0]
        self.assertEqual(board_data["title"], "建議架構")
        self.assertEqual(len(board_data["items"]), 2)
        self.assertEqual(board_data["items"][0]["title"], "第一點")
        self.assertEqual(board_data["items"][0]["content"], "詳細說明一")

        # 4. Generated board content is not follow-up context until rendered.
        last_board = llm.get_last_board()
        self.assertIsNone(last_board)
        self.assertTrue(
            llm.acknowledge_board_display(
                turn_id="turn-test-1",
                board_id="turn-test-1",
                item_index=0,
            )
        )
        last_board = llm.get_last_board()
        self.assertIsNotNone(last_board)
        self.assertEqual(last_board.title, "建議架構")

    def test_direct_json_without_board_tag_is_suppressed(self):
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        raw = (
            "[[SPEECH]]\n"
            "台灣歷史經歷了多個重要階段。\n\n"
            '{"title": "台灣歷史", "items": [{"title": "原住民時期", "content": "多元文化。"}]}\n'
            "[[END]]"
        )
        speech = parser.feed(raw)
        flush_speech, board = parser.flush()
        all_speech = "".join(speech + flush_speech).strip()
        self.assertEqual(all_speech, "台灣歷史經歷了多個重要階段。")
        self.assertIsNone(board)
        self.assertTrue(parser.structured_payload_suppressed)

    def test_tool_call_board_format_is_not_a_board_without_explicit_marker(self):
        parser = ResponseProtocolParser(mode=ReplyMode.AUTO)
        raw = (
            "<|tool_call_start|>[BOARD(MODE='BOARD', SPEECH='部署步驟如下：', "
            "BOARD_JSON='{\"title\": \"部署步驟\", \"items\": [{\"title\": \"檢查網路\", \"content\": \"確認連通\"}]}')]<|tool_call_end|>"
        )
        speech = parser.feed(raw)
        flush_speech, board = parser.flush()
        all_speech = "".join(speech + flush_speech).strip()
        self.assertEqual(all_speech, FORMAT_RECOVERY_MESSAGE)
        self.assertIsNone(board)

    def test_json_double_bracket_repair(self):
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        raw = (
            "[[SPEECH]]\n"
            "簡要概述。\n"
            "[[BOARD_JSON]]\n"
            '{"title": "測試修復", "items": [{"title": "項目一", "content": "說明一"}]]}\n'
            "[[END]]"
        )
        speech = parser.feed(raw)
        _, board = parser.flush()
        self.assertIsNotNone(board)
        self.assertEqual(board.title, "測試修復")
        self.assertEqual(len(board.items), 1)

    def test_markdown_bullets_are_not_promoted_to_a_board(self):
        parser = ResponseProtocolParser(mode=ReplyMode.BOARD)
        raw = (
            "[[SPEECH]]\n"
            "台灣歷史的整體結論。\n\n"
            "- 原住民時期：多元文化與傳統部落社會。\n"
            "- 清朝統治時期：設府開墾與行政發展。\n"
        )
        speech = parser.feed(raw)
        flush_speech, board = parser.flush()
        all_speech = "".join(speech + flush_speech).strip()
        self.assertEqual(all_speech, "台灣歷史的整體結論。")
        self.assertIsNone(board)

    def test_generate_response_normalizes_output_locale_for_board_titles(self):
        for raw_locale in ("en-us", "zh_TW"):
            with self.subTest(locale=raw_locale):
                class IncrementalBoardLLM(BaseLLM):
                    def chat_stream(self, message, system_prompt=None, **kwargs):
                        del message, system_prompt, kwargs
                        yield (
                            '[[SPEECH]]Summary.\n[[BOARD_JSON]]'
                            '{"title":"Details","items":[{"title":"A","content":"B"}]}[[END]]'
                        )

                config = Config()
                config.llm.assistant_profile.output_locale = raw_locale
                board_events = []
                IncrementalBoardLLM(config).generate_response(
                    "details please",
                    stream_to_avatar=False,
                    reply_mode=ReplyMode.BOARD,
                    datainfo={"incremental_board": True, "on_board": board_events.append},
                )
                self.assertTrue(any(ev.get("kind") == "begin" for ev in board_events))

    def test_split_legacy_board_marker_enters_splitter(self):
        class SplitLegacyLLM(BaseLLM):
            def chat_stream(self, message, system_prompt=None, **kwargs):
                del message, system_prompt, kwargs
                yield "口語摘要。"
                yield "<<<"
                yield "BOARD\n標題：步驟\n- 第一步：準備\n- 第二步：執行\nBOARD>>>"

        board_events = []
        result = SplitLegacyLLM(Config()).generate_response(
            "步驟",
            stream_to_avatar=False,
            reply_mode=ReplyMode.SIMPLE,
            datainfo={"on_board": board_events.append},
        )
        self.assertEqual(result, "口語摘要。")
        self.assertNotIn("<<<BOARD", result)
        self.assertTrue(any(ev.get("kind") == "begin" and ev.get("title") == "步驟" for ev in board_events))
        self.assertTrue(any(ev.get("kind") == "item" and ev.get("title") == "第一步" for ev in board_events))

    def test_flush_emits_held_trailing_speech_in_simple_wrapped_and_board_wait_speech(self):
        parser_simple = ResponseProtocolParser(mode=ReplyMode.AUTO)
        out = []
        out.extend(parser_simple.feed("[[MODE:SIMPLE]][[SPEECH]]這是資料"))
        self.assertEqual("".join(out), "這是")
        tail, board = parser_simple.flush()
        self.assertEqual("".join(out + tail), "這是資料")
        self.assertIsNone(board)

        parser_board = ResponseProtocolParser(mode=ReplyMode.BOARD)
        out_b = parser_board.feed("口")
        self.assertEqual(out_b, [])
        tail_b, _ = parser_board.flush()
        self.assertEqual("".join(out_b + tail_b), "口")

    def test_llm_service_closes_client_on_remove_and_switch(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from src.llm import service as llm_service

        def make_fake_llm():
            client = Mock()
            return SimpleNamespace(
                config=Config(),
                system_prompt="",
                base_url="http://127.0.0.1:8080/v1",
                api_key="old-key",
                model="old-model",
                extra_body={},
                max_tokens=100,
                response_max_chars=120,
                _client=client,
                clear_history=Mock(),
                set_last_board=Mock(),
                generate_response=Mock(return_value="ok"),
            ), client

        old_instances = dict(llm_service._session_llm_instances)
        try:
            llm_service._session_llm_instances.clear()

            # 1. remove_session closes client
            fake1, client1 = make_fake_llm()
            llm_service._session_llm_instances[101] = fake1
            llm_service.remove_session(101)
            client1.close.assert_called_once()

            # 2. switch_llm_endpoint closes client when base_url changes
            fake2, client2 = make_fake_llm()
            llm_service._session_llm_instances[102] = fake2
            llm_service.switch_llm_endpoint(model="new-model", base_url="http://127.0.0.1:9090/v1")
            client2.close.assert_called_once()
            self.assertIsNone(fake2._client)

            # 3. llm_response closes client when base_url changes
            fake3, client3 = make_fake_llm()
            llm_service._session_llm_instances[103] = fake3
            cfg = Config()
            cfg.llm.provider = "openai"
            cfg.llm.base_url = "http://127.0.0.1:9999/v1"
            cfg.llm.model = "new-model"
            avatar = SimpleNamespace(sessionid=103, config=cfg)
            with patch.object(llm_service, "resolve_llm_api_key", return_value="new-key"):
                llm_service.llm_response("hi", avatar, stream_to_avatar=False)
            client3.close.assert_called_once()
            self.assertIsNone(fake3._client)
        finally:
            llm_service._session_llm_instances.clear()
            llm_service._session_llm_instances.update(old_instances)


def test_compact_wire_protocol_streaming_and_board_heartbeat():
    from src.llm.base import BaseLLM
    from src.llm.response_protocol import ResponseProtocolParser

    # 1. Compact SIMPLE tags streamed across chunk boundaries
    parser_simple = ResponseProtocolParser(mode=ReplyMode.AUTO)
    out = []
    for chunk in ("[", "[S]", "]\n你", "好，參考 [1] 資料。\n[", "[E]]"):
        out.extend(parser_simple.feed(chunk))
    tail, board = parser_simple.flush()
    out.extend(tail)
    assert parser_simple.mode == ReplyMode.SIMPLE
    assert board is None
    assert "".join(out).strip() == "你好，參考 [1] 資料。"

    # 2. Compact BOARD tags parsed into speech + board payload
    parser_board = ResponseProtocolParser(mode=ReplyMode.AUTO, max_items=4)
    out_b = []
    for chunk in ("[[B]]\n結論在此。\n[[J]]\n", '{"title":"步驟","items":[{"title":"A","content":"一"}]}', "\n[[E]]"):
        out_b.extend(parser_board.feed(chunk))
    tail_b, board_b = parser_board.flush()
    out_b.extend(tail_b)
    assert parser_board.mode == ReplyMode.BOARD
    assert "".join(out_b).strip() == "結論在此。"
    assert board_b is not None and board_b.title == "步驟" and len(board_b.items) == 1

    # 3. BaseLLM emits "" heartbeats during IN_BOARD chunks
    from types import SimpleNamespace
    from src.config.schema import Config

    heartbeats = []
    avatar = SimpleNamespace(
        put_msg_txt=lambda *_a, **_kw: None,
        notify_llm_chunk=lambda delta, *_a, **_kw: heartbeats.append(delta),
    )

    class _DummyLLM(BaseLLM):
        def chat_stream(self, *_a, **_kw):
            yield "[[B]]\n摘要句。\n[[J]]\n"
            yield '{"title":"清單","items":['
            yield '{"title":"一","content":"說明一"},'
            yield '{"title":"二","content":"說明二"}]}'
            yield "\n[[E]]"

    llm = _DummyLLM(Config())
    llm.generate_response(
        "列出兩項",
        avatar,
        stream_to_avatar=True,
        datainfo={"turn_id": "t1", "generation": 1},
        reply_mode=ReplyMode.AUTO,
    )
    assert "" in heartbeats
