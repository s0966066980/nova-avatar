# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""A turn always reaches an end, and per-turn state never grows without bound."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from nova_contracts.llm import Outcome
from nova_core.server.reply_streaming.circuit_breaker import ReplyCircuitBreaker
from nova_core.server.voice_session import OUTPUT_STALL_FRAMES, VoiceTurnSession
from nova_contracts.tts import strip_visual_markup
from clock_fakes import FakeClock
from llm_fakes import FakeLlm, answering
from session_fakes import FakeAvatar
import pytest

pytestmark = pytest.mark.conversation


def make_session():
    config = SimpleNamespace(
        asr=SimpleNamespace(type="whisper", model_size="base", language="zh"),
        vad=SimpleNamespace(),
        reply_streaming=SimpleNamespace(),
    )
    avatar = FakeAvatar()
    session = VoiceTurnSession(7, config, avatar, llm=FakeLlm())
    events = []
    session.attach_event_sink(lambda raw: events.append(json.loads(raw)))
    return session, avatar, events


class SilentReplyTests(unittest.IsolatedAsyncioTestCase):
    async def assert_turn_ends_without_audio(self, session, events, started):
        self.assertIsNone(session._turn_id)
        committed = [item for item in events if item["type"] == "turn_committed"]
        self.assertEqual([item["turn_id"] for item in committed], [started["turn_id"]])
        self.assertEqual(events[-1].get("state"), "listening")
        # The next question is accepted without having to interrupt anything.
        with answering(session, ""):
            following = await session.start_text_turn("下一題", interrupt=False)
            await session._turn_task
        self.assertNotEqual(following["turn_id"], started["turn_id"])

    async def test_streaming_board_only_reply_ends_the_turn(self):
        session, avatar, events = make_session()

        # The board went out as board events; no speakable fragment did.
        with answering(session, "看板：營業時間", speak=False):
            started = await session.start_text_turn("營業時間？", interrupt=False)
            await session._turn_task

        self.assertEqual(avatar.messages, [])
        await self.assert_turn_ends_without_audio(session, events, started)
        await session.close()

    async def test_reply_with_no_speakable_text_ends_the_turn(self):
        session, avatar, events = make_session()

        with answering(session, "😀😀"):
            started = await session.start_text_turn("笑一個", interrupt=False)
            await session._turn_task

        self.assertEqual(avatar.messages, [])
        await self.assert_turn_ends_without_audio(session, events, started)
        await session.close()


class PublishedConfigTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_core_hands_the_published_config_to_the_llm_layer(self):
        # The LLM layer does not read the core's global state; the core sends the
        # reply rules the console last published with every answer request.
        from nova_core.server.state import state

        session, _avatar, _events = make_session()
        session.config.conversation_snapshot = False
        published = SimpleNamespace(llm=SimpleNamespace(reply_rules={"revision": 7}))
        with patch.object(state, "config", published), answering(session, "") as llm:
            await session.start_text_turn("你好", interrupt=False)
            await session._turn_task
        self.assertEqual(llm.request.rules.revision, 7)
        await session.close()


class StreamingCircuitTests(unittest.IsolatedAsyncioTestCase):
    def make_breaker(self):
        now = [0.0]
        breaker = ReplyCircuitBreaker(clock=lambda: now[0], cooldown_seconds=60.0)
        for _ in range(3):
            breaker.allows_streaming()
            breaker.record_pipeline_error()
        return breaker, now

    def test_open_circuit_retries_streaming_after_cooldown_and_closes_on_success(self):
        breaker, now = self.make_breaker()
        self.assertFalse(breaker.allows_streaming())
        now[0] = 59.0
        self.assertFalse(breaker.allows_streaming())

        now[0] = 61.0
        self.assertTrue(breaker.allows_streaming())
        breaker.record_turn_success()

        self.assertFalse(breaker.is_open)
        self.assertTrue(breaker.allows_streaming())

    def test_failed_retry_reopens_for_a_full_cooldown(self):
        breaker, now = self.make_breaker()
        now[0] = 61.0
        self.assertTrue(breaker.allows_streaming())
        breaker.record_pipeline_error()

        now[0] = 100.0
        self.assertFalse(breaker.allows_streaming())
        now[0] = 122.0
        self.assertTrue(breaker.allows_streaming())

    async def test_greeting_playback_failures_do_not_open_the_circuit(self):
        session, _avatar, _events = make_session()
        session.greetings.finished = lambda **_kwargs: None
        for _ in range(3):
            session.start_greeting("歡迎光臨")
            session._fail_playback_turn()

        self.assertFalse(session._circuit_breaker.is_open)
        self.assertTrue(session._circuit_breaker.allows_streaming())
        with answering(session, "") as llm:
            await session.start_text_turn("你好", interrupt=False)
            await session._turn_task
        llm.assert_called_once()
        await session.close()


def broken_llm(request):
    raise RuntimeError("model unreachable")


class OpenCircuitSessionTests(unittest.IsolatedAsyncioTestCase):
    """An open breaker ends a visitor turn with a fixed sentence, never the LLM."""

    ZH = "我現在暫時無法回答，請稍後再試。"
    EN = "I cannot answer right now. Please try again in a moment."

    def make_session(self, locale="zh-TW"):
        now = [0.0]
        session, avatar, events = make_session()
        session._circuit_breaker = ReplyCircuitBreaker(
            clock=lambda: now[0], cooldown_seconds=60.0)
        session._conversation["locale"] = locale
        return session, avatar, events, now

    async def fail_turns(self, session, count=3):
        for _ in range(count):
            with answering(session, broken_llm):
                await session.start_text_turn("你好", interrupt=False)
                await session._turn_task
            self.assertIsNone(session._turn_id)

    async def play_and_end(self, session, avatar):
        """Play the queued fragment to its end and let the turn finish."""
        text, eventpoint = avatar.messages[-1]
        session.on_output_audio(True)
        session.on_output_audio_frame({**eventpoint, "fragment_end": True}, True)
        for _ in range(OUTPUT_STALL_FRAMES):
            session.on_output_audio(False)
        await session._tail_task
        return text

    async def test_three_failed_turns_then_the_fixed_sentence_in_either_language(self):
        for locale, sentence in (("zh-TW", self.ZH), ("en-US", self.EN)):
            with self.subTest(locale=locale):
                session, avatar, events, _now = self.make_session(locale)
                await self.fail_turns(session)
                self.assertTrue(session._circuit_breaker.is_open)

                with answering(session, "不該被呼叫", speak=True) as llm:
                    started = await session.start_text_turn("請問營業時間", interrupt=False)
                    await session._turn_task
                llm.assert_not_called()

                # One fragment on the normal path, subtitled once it plays.
                self.assertEqual(
                    [(text, point["fragment_sequence"]) for text, point in avatar.messages],
                    [(sentence, 0)])
                self.assertEqual(avatar.messages[0][1]["turn_id"], started["turn_id"])
                self.assertEqual(await self.play_and_end(session, avatar), sentence)
                subtitles = [e["text"] for e in events if e["type"] == "assistant_fragment"]
                self.assertEqual(subtitles, [sentence])
                committed = [e for e in events if e["type"] == "turn_committed"
                             and e["turn_id"] == started["turn_id"]]
                self.assertEqual([e["played_text"] for e in committed], [sentence])
                # The stage returns to idle and the breaker still refuses.
                self.assertIsNone(session._turn_id)
                self.assertEqual(events[-1].get("state"), "listening")
                self.assertTrue(session._circuit_breaker.is_open)
                await session.close()

    async def test_the_refused_turn_stays_isolated_from_the_previous_turn(self):
        session, avatar, _events, _now = self.make_session()
        await self.fail_turns(session)
        with answering(session, ""):
            first = await session.start_text_turn("第一題", interrupt=False)
            await session._turn_task
        stale = dict(avatar.messages[0][1])
        with answering(session, ""):
            await session.interrupt()
            second = await session.start_text_turn("第二題", interrupt=False)
            await session._turn_task
        self.assertNotEqual(first["turn_id"], second["turn_id"])
        self.assertEqual(avatar.messages[-1][1]["turn_id"], second["turn_id"])
        self.assertNotEqual(avatar.messages[-1][1]["generation"], stale["generation"])
        await session.close()

    async def test_half_open_trial_streams_and_success_closes_the_circuit(self):
        session, avatar, _events, now = self.make_session()
        await self.fail_turns(session)
        now[0] = 59.0
        with answering(session, "") as llm:
            await session.start_text_turn("冷卻中", interrupt=False)
            await session._turn_task
        llm.assert_not_called()
        await self.play_and_end(session, avatar)

        now[0] = 61.0
        with answering(session, "試一次", speak=True) as llm:
            await session.start_text_turn("半開", interrupt=False)
            await session._turn_task
        llm.assert_called_once()
        self.assertEqual(await self.play_and_end(session, avatar), "試一次")
        self.assertFalse(session._circuit_breaker.is_open)
        await session.close()

    async def test_half_open_trial_failure_reopens_for_a_full_cooldown(self):
        session, avatar, _events, now = self.make_session()
        await self.fail_turns(session)
        now[0] = 61.0
        with answering(session, broken_llm) as llm:
            await session.start_text_turn("半開", interrupt=False)
            await session._turn_task
        llm.assert_called_once()

        now[0] = 100.0
        with answering(session, "") as llm:
            await session.start_text_turn("再冷卻", interrupt=False)
            await session._turn_task
        llm.assert_not_called()
        self.assertEqual(avatar.messages[-1][0], self.ZH)
        await session.close()

    async def test_a_refused_turn_whose_tts_fails_ends_in_error_without_a_second_sentence(self):
        session, avatar, events, _now = self.make_session()
        session._event_loop = asyncio.get_running_loop()
        await self.fail_turns(session)
        with answering(session, ""):
            started = await session.start_text_turn("你好", interrupt=False)
            await session._turn_task
        self.assertEqual(len(avatar.messages), 1)
        eventpoint = avatar.messages[0][1]
        calls_before = session._llm.calls

        avatar.on_fragment_failed(eventpoint, "tts_exhausted_before_audio")
        await asyncio.sleep(0)

        error = [e for e in events if e.get("state") == "error"][-1]
        self.assertEqual(error["error"], "tts_error_before_commit")
        subtitle = [e for e in events if e["type"] == "assistant_response_delta"
                    and e["turn_id"] == started["turn_id"]]
        self.assertEqual([e["text_delta"] for e in subtitle], [self.ZH])
        # Nothing else was queued and the LLM was not asked for another answer.
        self.assertEqual(avatar.messages, [])
        self.assertEqual(session._llm.calls, calls_before)
        self.assertIsNone(session._turn_id)
        await session.close()

    async def test_greeting_turns_neither_count_nor_get_the_sentence(self):
        session, avatar, _events, _now = self.make_session()
        await self.fail_turns(session)
        session.greetings.finished = lambda **_kwargs: None
        session.start_greeting("歡迎光臨")
        self.assertEqual(avatar.messages[-1][0], "歡迎光臨")
        for _ in range(5):
            session._fail_playback_turn()
            session.start_greeting("歡迎光臨")
        # Open stays open and is not extended: the greeting reported nothing.
        self.assertTrue(session._circuit_breaker.is_open)
        await session.close()


class MicrophoneTrackLossTests(unittest.IsolatedAsyncioTestCase):
    async def test_track_error_reports_the_connection_lost(self):
        session, _avatar, events = make_session()
        lost = asyncio.Event()

        class BrokenTrack:
            async def recv(self):
                raise RuntimeError("decoder failed")

        session.start_track(BrokenTrack(), on_lost=lost.set)

        await asyncio.wait_for(lost.wait(), 1)
        self.assertEqual(events[-1].get("state"), "reconnecting")
        await session.close()

    async def test_cancelled_track_is_not_reported_lost(self):
        session, _avatar, _events = make_session()
        lost = []

        class QuietTrack:
            async def recv(self):
                await asyncio.Event().wait()

        session.start_track(QuietTrack(), on_lost=lambda: lost.append(True))
        await asyncio.sleep(0)
        await session.close()
        await asyncio.sleep(0)

        self.assertEqual(lost, [])


class SessionTaskTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_cancels_work_started_by_control_messages(self):
        session, _avatar, _events = make_session()
        started, cancelled = asyncio.Event(), asyncio.Event()

        async def slow_settings(_values):
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        session.apply_conversation = slow_settings
        session.handle_control(json.dumps({"type": "conversation_settings", "settings": {}}))
        await asyncio.wait_for(started.wait(), 1)

        await session.close()

        await asyncio.wait_for(cancelled.wait(), 1)

    async def test_second_finalize_cannot_orphan_the_running_one(self):
        session, _avatar, _events = make_session()
        release = __import__("threading").Event()
        flushes = []

        class SlowSegmenter:
            is_speaking = False

            def flush(self):
                flushes.append(True)
                release.wait(1)
                return []

            def reset(self):
                pass

        session._segmenter = SlowSegmenter()
        session._gate_open = True
        finalize = json.dumps({"type": "capture", "enabled": False, "finalize": True})
        session.handle_control(finalize)
        running = session._finalize_task
        session._gate_open = True
        session.handle_control(finalize)

        self.assertIs(session._finalize_task, running)
        release.set()
        await running
        self.assertIsNone(session._finalize_task)
        self.assertEqual(flushes, [True])
        await session.close()


class PerTurnMemoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_long_running_session_keeps_bounded_turn_bookkeeping(self):
        session, _avatar, _events = make_session()
        session._llm.acknowledge_board_item = lambda _receipt: Outcome(done=True)
        with answering(session, ""):
            for index in range(300):
                await session.start_text_turn(f"問題 {index}", interrupt=False)
                await session._turn_task
                session._acknowledge_board(
                    {"turn_id": session._turn_context.turn_id,
                     "board_id": session._turn_context.turn_id,
                     "item_index": 0, "presenter": "console"},
                    presenter="console",
                )

        self.assertLessEqual(len(session._history_finalized_turns), 64)
        self.assertLessEqual(len(session._metrics_emitted_turns), 64)
        self.assertLessEqual(len(session._board_display_receipts), 256)
        await session.close()

    def test_avatar_media_sequences_do_not_grow_per_turn(self):
        from threading import RLock

        from nova_render.base import BaseAvatar

        avatar = BaseAvatar.__new__(BaseAvatar)
        avatar._media_guard = None
        avatar._media_sequence_lock = RLock()
        avatar._media_sequences = {}
        avatar.audio_stream = SimpleNamespace(put_audio_frame=lambda *_args: False)

        for turn in range(200):
            for _ in range(3):
                avatar.put_audio_frame(
                    b"",
                    {"turn_id": f"turn-{turn}", "generation": 0, "fragment_sequence": 0},
                )
            frames = []
            avatar.audio_stream = SimpleNamespace(
                put_audio_frame=lambda _chunk, eventpoint: frames.append(eventpoint) or False
            )
        avatar.put_audio_frame(b"", {"turn_id": "turn-199", "generation": 0, "fragment_sequence": 0})

        self.assertEqual(frames[-1]["media_sequence"], 3)
        self.assertLessEqual(len(avatar._media_sequences), 8)


class ReplyCircuitBreakerTests(unittest.TestCase):
    def test_third_error_opens_breaker_for_next_turn_only(self):
        clock = FakeClock()
        breaker = ReplyCircuitBreaker(clock=clock)

        self.assertTrue(breaker.allows_streaming())
        for _ in range(2):
            self.assertFalse(breaker.record_pipeline_error())
            self.assertTrue(breaker.allows_streaming())
        self.assertTrue(breaker.record_pipeline_error())

        self.assertFalse(breaker.allows_streaming())

    def test_old_errors_expire(self):
        clock = FakeClock()
        breaker = ReplyCircuitBreaker(clock=clock)
        breaker.record_pipeline_error()
        clock.advance(301)
        breaker.record_pipeline_error()
        breaker.record_pipeline_error()
        self.assertTrue(breaker.allows_streaming())

    def test_successful_streaming_turn_resets_consecutive_error_streak(self):
        breaker = ReplyCircuitBreaker()
        breaker.record_pipeline_error()
        breaker.record_pipeline_error()
        breaker.record_turn_success()
        breaker.record_pipeline_error()

        self.assertTrue(breaker.allows_streaming())


if __name__ == "__main__":
    unittest.main()
