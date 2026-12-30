# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
import asyncio
import json
import time
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy as np

from src.server.voice_session import (
    OUTPUT_STALL_FRAMES,
    VoiceTurnSession,
    speech_input_rejection_reason,
)


class FakeAvatar:
    def __init__(self):
        self.messages = []
        self.flush_count = 0
        self.media_guard = None
        self.on_stale_drop = None
        self.on_fragment_queued = None

    def put_msg_txt(self, text, data=None):
        eventpoint = data or {}
        self.messages.append((text, eventpoint))
        if self.on_fragment_queued is not None:
            self.on_fragment_queued(text, eventpoint)

    def flush_talk(self):
        self.flush_count += 1

    def configure_media_fence(
        self,
        *,
        media_guard,
        on_stale_drop,
        on_fragment_queued=None,
        **_unused,
    ):
        self.media_guard = media_guard
        self.on_stale_drop = on_stale_drop
        self.on_fragment_queued = on_fragment_queued


class FakeSegmenter:
    def __init__(self, segment=None):
        self.segment = segment
        self.is_speaking = False
        self.reset_count = 0

    def process(self, _pcm):
        if self.segment is None:
            return []
        segment, self.segment = self.segment, None
        return [segment]

    def flush(self):
        return []

    def reset(self):
        self.reset_count += 1
        self.is_speaking = False


class FakeASR:
    def transcribe(self, _audio):
        return {"text": "你好", "language": "zh"}


class VoiceTurnSessionTests(unittest.IsolatedAsyncioTestCase):
    def test_speech_input_quality_rejects_short_audio_and_low_confidence_text(self):
        settings = SimpleNamespace(
            min_speech_ms=450,
            min_audio_rms=0.003,
            min_confidence=0.35,
        )
        audio = np.ones(16000, dtype=np.int16) * 600

        self.assertEqual(
            speech_input_rejection_reason(
                audio, 16000, 200, {"text": "上一輪內容"}, settings
            ),
            "speech_too_short",
        )
        self.assertEqual(
            speech_input_rejection_reason(
                audio, 16000, 700, {"text": "上一輪內容", "confidence": 0.1}, settings
            ),
            "transcript_low_confidence",
        )
        self.assertIsNone(
            speech_input_rejection_reason(
                audio, 16000, 700, {"text": "有效問題", "confidence": 0.9}, settings
            )
        )

    async def test_low_confidence_speech_transcript_never_reaches_llm(self):
        segment = SimpleNamespace(
            audio=np.ones(16000, dtype=np.int16) * 600,
            sample_rate=16000,
            speech_ms=700,
        )
        session, _, events = self.make_session(segment, clock=lambda: 0.0)
        session.config.asr = SimpleNamespace(
            min_speech_ms=450,
            min_audio_rms=0.003,
            min_confidence=0.35,
        )
        session._asr = SimpleNamespace(
            transcribe=Mock(return_value={"text": "上一輪內容", "confidence": 0.1})
        )

        with patch("src.server.voice_session.llm_response", return_value="") as llm:
            await session.feed_pcm(np.ones(512, dtype=np.int16))
            await session._turn_task

            llm.assert_not_called()
            self.assertNotIn("user_transcript", [event["type"] for event in events])
            self.assertIn(
                {"type": "speech_rejected", "reason": "transcript_low_confidence"},
                [
                    {"type": event["type"], "reason": event.get("reason")}
                    for event in events
                    if event["type"] == "speech_rejected"
                ],
            )
            self.assertIsNone(session._turn_task)
            self.assertIsNone(session._turn_id)
            self.assertTrue(session._gate_open)
            self.assertEqual(events[-1]["state"], "listening")

            session._segmenter.segment = segment
            session._asr.transcribe = Mock(
                return_value={"text": "下一輪有效問題", "confidence": 0.9}
            )
            await session.feed_pcm(np.ones(512, dtype=np.int16))
            await session._turn_task

        llm.assert_called_once()
        self.assertIn("下一輪有效問題", str(llm.call_args))
        self.assertTrue(session._gate_open)
        await session.close()

    async def test_short_non_speech_reopens_listening_without_running_asr(self):
        segment = SimpleNamespace(
            audio=np.ones(16000, dtype=np.int16) * 600,
            sample_rate=16000,
            speech_ms=200,
        )
        session, _, events = self.make_session(segment)
        session.config.asr = SimpleNamespace(
            min_speech_ms=450,
            min_audio_rms=0.003,
            min_confidence=0.35,
        )
        session._asr = SimpleNamespace(transcribe=Mock())

        await session.feed_pcm(np.ones(512, dtype=np.int16))
        await session._turn_task

        session._asr.transcribe.assert_not_called()
        self.assertIsNone(session._turn_task)
        self.assertIsNone(session._turn_id)
        self.assertTrue(session._gate_open)
        self.assertEqual(events[-1]["state"], "listening")
        await session.close()

    def make_session(self, segment=None, *, clock=time.monotonic):
        config = SimpleNamespace(
            asr=SimpleNamespace(type="whisper", model_size="base", language="zh"),
            vad=SimpleNamespace(),
            reply_streaming=SimpleNamespace(),
        )
        avatar = FakeAvatar()
        session = VoiceTurnSession(7, config, avatar, clock=clock)
        session._segmenter = FakeSegmenter(segment)
        session._asr = FakeASR()
        events = []
        session.attach_event_sink(lambda raw: events.append(json.loads(raw)))
        return session, avatar, events

    async def test_parallel_prepare_keeps_capture_gate_closed_until_ready(self):
        import threading
        entered, finish = threading.Event(), threading.Event()
        session, _, events = self.make_session()
        def warm():
            entered.set()
            finish.wait(2)
        with patch.object(session, "_prepare_sync", side_effect=warm):
            pending = asyncio.create_task(session.prepare())
            try:
                while not entered.is_set():
                    await asyncio.sleep(.005)
                events.clear()
                session.attach_event_sink(lambda raw: events.append(json.loads(raw)))
                session._refresh_gate()
                self.assertFalse(session._gate_open)
                self.assertFalse(any(e.get("state") == "listening" for e in events))
            finally:
                finish.set()
            await pending
            self.assertTrue(session._gate_open)
        await session.close()

    async def test_final_transcript_and_response_share_one_turn(self):
        segment = SimpleNamespace(
            audio=np.ones(1600, dtype=np.int16),
            sample_rate=16000,
        )
        session, avatar, events = self.make_session(segment)

        # 逐句串流後，推送 TTS 的責任在 llm_response 內部，輪次只負責把
        # turn_id 交下去。用 side_effect 模擬它逐句回推。
        def fake_llm(
            text,
            avatar_stream,
            *,
            stream_to_avatar=True,
            datainfo=None,
            chunk_guard=None,
            defer_history_commit=False,
        ):
            self.assertTrue(stream_to_avatar)
            self.assertTrue(chunk_guard(0))
            self.assertEqual(datainfo["generation"], session._generation)
            fragment_info = dict(datainfo or {})
            fragment_info.pop("on_board", None)
            fragment_info["fragment_sequence"] = 0
            avatar_stream.put_msg_txt("您好", fragment_info)
            return "您好"

        with patch("src.server.voice_session.llm_response", side_effect=fake_llm):
            await session.feed_pcm(np.ones(512, dtype=np.int16))
            task = session._turn_task
            self.assertIsNotNone(task)
            await task

        transcript = next(item for item in events if item["type"] == "user_transcript")
        eventpoint = avatar.messages[0][1]
        self.assertNotIn("assistant_fragment", [item["type"] for item in events])
        session.on_output_audio_frame(eventpoint, True)
        answer = next(item for item in events if item["type"] == "assistant_fragment")
        self.assertEqual(transcript["turn_id"], answer["turn_id"])
        self.assertEqual(
            avatar.messages,
            [
                (
                    "您好",
                    {
                        "turn_id": answer["turn_id"],
                        "generation": 0,
                        "fragment_sequence": 0,
                    },
                )
            ],
        )
        self.assertEqual([item["seq"] for item in events], sorted(item["seq"] for item in events))
        await session.close()


    async def test_legacy_turn_exposes_first_audio_metric(self):
        class FakeClock:
            now = 0.0

            def __call__(self):
                return self.now

        clock = FakeClock()
        segment = SimpleNamespace(
            audio=np.ones(1600, dtype=np.int16),
            sample_rate=16000,
        )
        session, _, _ = self.make_session(segment, clock=clock)

        with patch("src.server.voice_session.llm_response", return_value="您好"):
            await session.feed_pcm(np.ones(512, dtype=np.int16))
            await session._turn_task
        clock.now = 0.8
        session.on_output_audio(True)

        self.assertEqual(session.metrics_snapshot()["first_audio_seconds"], 0.8)
        await session.close()

    async def test_streaming_vad_does_not_block_the_media_event_loop(self):
        started = Event()
        release = Event()

        class SlowSegmenter(FakeSegmenter):
            def process(self, _pcm):
                started.set()
                release.wait(timeout=0.15)
                return []

        session, _, _ = self.make_session()
        session._segmenter = SlowSegmenter()

        started_at = time.monotonic()
        feed_task = asyncio.create_task(
            session.feed_pcm(np.ones(512, dtype=np.int16))
        )
        await asyncio.sleep(0)
        heartbeat_delay = time.monotonic() - started_at
        release.set()
        await feed_task

        self.assertTrue(started.is_set())
        self.assertLess(heartbeat_delay, 0.05)
        await session.close()

    async def test_microphone_resampling_does_not_block_the_media_event_loop(self):
        started = Event()
        release = Event()
        keep_track_open = asyncio.Event()

        class SlowResampler:
            def resample(self, _frame):
                started.set()
                release.wait(timeout=0.15)
                return []

        class OneFrameTrack:
            def __init__(self):
                self.calls = 0

            async def recv(self):
                self.calls += 1
                if self.calls == 1:
                    return object()
                await keep_track_open.wait()

        session, _, _ = self.make_session()
        session._resampler = SlowResampler()

        started_at = time.monotonic()
        session.start_track(OneFrameTrack())
        await asyncio.sleep(0)
        heartbeat_delay = time.monotonic() - started_at
        release.set()

        self.assertTrue(started.is_set())
        self.assertLess(heartbeat_delay, 0.05)
        await session.close()

    async def test_paused_microphone_is_drained_without_resampling(self):
        class Track:
            def __init__(self):
                self.frames = iter(range(20))

            async def recv(self):
                try:
                    return next(self.frames)
                except StopIteration:
                    raise asyncio.CancelledError

        session, _, _ = self.make_session()
        session.handle_control(json.dumps({"type": "capture", "enabled": False}))
        session._resample_frame_sync = Mock(return_value=[])
        try:
            with self.assertRaises(asyncio.CancelledError):
                await session._consume_track(Track())
            session._resample_frame_sync.assert_not_called()
        finally:
            await session.close()

    async def test_push_to_talk_finalize_does_not_block_the_media_event_loop(self):
        started = Event()
        release = Event()

        class SlowFlushSegmenter(FakeSegmenter):
            def flush(self):
                started.set()
                release.wait(timeout=0.15)
                return []

        session, _, _ = self.make_session()
        session._segmenter = SlowFlushSegmenter()

        started_at = time.monotonic()
        session.handle_control(
            json.dumps({"type": "capture", "enabled": False, "finalize": True})
        )
        control_delay = time.monotonic() - started_at
        await asyncio.sleep(0)
        heartbeat_delay = time.monotonic() - started_at
        release.set()

        self.assertLess(control_delay, 0.05)
        self.assertLess(heartbeat_delay, 0.05)
        await session.close()

    async def test_outbound_audio_closes_gate_and_emits_speaking_edges(self):
        session, _, events = self.make_session()
        self.assertTrue(session._gate_open)
        session.on_output_audio(True)
        self.assertFalse(session._gate_open)
        session.on_output_audio(False)
        session.on_output_audio(False)
        session.on_output_audio(False)
        kinds = [item["type"] for item in events]
        self.assertIn("speaking_start", kinds)
        self.assertIn("speaking_end", kinds)
        await session.close()

    async def test_interrupt_flushes_old_turn_and_reopens_after_guard(self):
        session, avatar, events = self.make_session()
        session._turn_id = "old-turn"

        class MediaPlayer:
            discard_count = 0

            def discard_stale_media(self):
                self.discard_count += 1

        media_player = MediaPlayer()
        session.attach_media_player(media_player)
        with patch("src.server.voice_session.asyncio.sleep", new=AsyncMock()):
            await session.interrupt()
        self.assertEqual(avatar.flush_count, 1)
        self.assertEqual(media_player.discard_count, 1)
        self.assertTrue(session._gate_open)
        self.assertTrue(any(item["type"] == "turn_cancelled" for item in events))
        await session.close()

    async def test_avatar_media_guard_rejects_cancelled_generation(self):
        session, avatar, _ = self.make_session()
        session._turn_id = "turn-1"
        session._start_turn_context("turn-1")
        eventpoint = {
            "turn_id": "turn-1",
            "generation": 0,
            "fragment_sequence": 0,
            "media_sequence": 0,
        }

        self.assertIsNotNone(avatar.media_guard)
        self.assertTrue(avatar.media_guard(eventpoint, "avatar_audio_enqueue"))
        session._turn_id = None
        self.assertFalse(avatar.media_guard(eventpoint, "avatar_audio_enqueue"))
        session._turn_id = "turn-1"
        with patch("src.server.voice_session.asyncio.sleep", new=AsyncMock()):
            await session.interrupt()
        self.assertFalse(avatar.media_guard(eventpoint, "avatar_audio_enqueue"))
        avatar.on_stale_drop("avatar_audio", "stale_generation")
        self.assertEqual(
            session.metrics_snapshot()["stale_drops"],
            {"avatar_audio:stale_generation": 1},
        )
        await session.close()

    async def test_executor_llm_cannot_enqueue_after_turn_is_cancelled(self):
        segment = SimpleNamespace(
            audio=np.ones(1600, dtype=np.int16),
            sample_rate=16000,
        )
        session, avatar, _ = self.make_session(segment)
        started = Event()
        release = Event()
        finished = Event()

        def blocked_llm(
            _text,
            avatar_stream,
            *,
            stream_to_avatar=True,
            datainfo=None,
            chunk_guard=None,
            defer_history_commit=False,
        ):
            started.set()
            release.wait(timeout=1)
            if chunk_guard is None or chunk_guard(0):
                avatar_stream.put_msg_txt("舊回覆", dict(datainfo or {}))
            finished.set()
            return "舊回覆"

        with patch("src.server.voice_session.llm_response", side_effect=blocked_llm):
            await session.feed_pcm(np.ones(512, dtype=np.int16))
            self.assertTrue(await asyncio.to_thread(started.wait, 1))
            with patch("src.server.voice_session.asyncio.sleep", new=AsyncMock()):
                await session.interrupt()
            release.set()
            self.assertTrue(await asyncio.to_thread(finished.wait, 1))

        self.assertEqual(avatar.messages, [])
        await session.close()

    async def test_disconnect_fences_executor_llm_output(self):
        segment = SimpleNamespace(
            audio=np.ones(1600, dtype=np.int16),
            sample_rate=16000,
        )
        session, avatar, _ = self.make_session(segment)
        started = Event()
        release = Event()
        finished = Event()

        def blocked_llm(
            _text,
            avatar_stream,
            *,
            stream_to_avatar=True,
            datainfo=None,
            chunk_guard=None,
            defer_history_commit=False,
        ):
            started.set()
            release.wait(timeout=1)
            if chunk_guard is None or chunk_guard(0):
                avatar_stream.put_msg_txt("舊回覆", dict(datainfo or {}))
            finished.set()
            return "舊回覆"

        with patch("src.server.voice_session.llm_response", side_effect=blocked_llm):
            await session.feed_pcm(np.ones(512, dtype=np.int16))
            self.assertTrue(await asyncio.to_thread(started.wait, 1))
            await session.close()
            release.set()
            self.assertTrue(await asyncio.to_thread(finished.wait, 1))

        self.assertEqual(avatar.messages, [])


class ReplyModeBehaviorTests(unittest.IsolatedAsyncioTestCase):
    def make_session(self):
        config = SimpleNamespace(
            asr=SimpleNamespace(type="whisper", model_size="base", language="zh"),
            vad=SimpleNamespace(),
            reply_streaming=SimpleNamespace(),
        )
        avatar = FakeAvatar()
        session = VoiceTurnSession(7, config, avatar)
        events = []
        session.attach_event_sink(lambda raw: events.append(json.loads(raw)))
        session._segmenter = FakeSegmenter()
        session._asr = FakeASR()
        return session, avatar, events

    async def test_text_turn_pauses_microphone_before_llm_or_avatar_output(self):
        session, _avatar, events = self.make_session()
        microphone_segment = SimpleNamespace(
            audio=np.ones(1600, dtype=np.int16),
            sample_rate=16000,
            speech_ms=700,
        )
        session._segmenter.segment = microphone_segment
        self.assertTrue(session._gate_open)

        with patch("src.server.voice_session.llm_response", return_value="簡短回答"):
            started = await session.start_text_turn("執行測試", interrupt=False)

            self.assertFalse(session._gate_open)
            await session.feed_pcm(np.ones(512, dtype=np.int16))
            self.assertIs(session._segmenter.segment, microphone_segment)
            self.assertEqual(session._turn_id, started["turn_id"])
            self.assertNotIn("speech_detected", [event.get("state") for event in events])
            await session._turn_task

        await session.close()

    async def test_board_events_include_a_stable_board_id(self):
        session, _avatar, events = self.make_session()

        def fake_llm(_text, _avatar_stream, **kwargs):
            info = kwargs["datainfo"]
            info["on_board"](
                {"kind": "begin", "title": "部署前檢查", "turn_id": info["turn_id"]}
            )
            info["on_board"](
                {
                    "kind": "item",
                    "index": 0,
                    "title": "確認設定",
                    "body": "確認環境變數已套用。",
                    "turn_id": info["turn_id"],
                }
            )
            return "先確認部署設定。"

        with patch("src.server.voice_session.llm_response", side_effect=fake_llm):
            started = await session.start_text_turn("列出部署步驟", interrupt=False)
            await session._turn_task
            await asyncio.sleep(0)

        board_events = [event for event in events if event["type"] in {"board_begin", "board_item"}]
        self.assertEqual([event["type"] for event in board_events], ["board_begin", "board_item"])
        self.assertTrue(all(event["board_id"] == started["turn_id"] for event in board_events))
        await session.close()

    async def test_display_receipt_is_forwarded_once_per_presenter_item(self):
        session, _avatar, _events = self.make_session()

        with patch(
            "src.server.voice_session.acknowledge_session_board_item",
            create=True,
            return_value=True,
        ) as acknowledge:
            receipt = json.dumps(
                {
                    "type": "board_displayed",
                    "turn_id": "turn-42",
                    "board_id": "turn-42",
                    "item_index": 1,
                    "presenter": "console",
                }
            )
            session.handle_control(receipt)
            session.handle_control(receipt)

        acknowledge.assert_called_once_with(
            session.sessionid,
            turn_id="turn-42",
            board_id="turn-42",
            item_index=1,
            presenter="console",
        )
        await session.close()

    async def test_no_first_audio_fails_and_releases_turn(self):
        session, avatar, events = self.make_session()

        def fake_llm(_text, avatar_stream, **kwargs):
            info = dict(kwargs["datainfo"])
            info["fragment_sequence"] = 0
            avatar_stream.put_msg_txt("沒有開始播放的回覆", info)
            return "沒有開始播放的回覆"

        with patch(
            "src.server.voice_session.llm_response",
            side_effect=fake_llm,
        ):
            await session.start_text_turn("測試無首音", interrupt=False)
            await session._turn_task

        for _ in range(OUTPUT_STALL_FRAMES):
            session.on_output_audio(False)

        errors = [
            item
            for item in events
            if item["type"] == "state" and item.get("state") == "error"
        ]
        self.assertEqual(errors[-1]["error"], "playback_error_before_commit")
        self.assertIsNone(session._turn_id)
        self.assertEqual(avatar.flush_count, 1)
        await session.close()

    async def test_streaming_text_turn_uses_guarded_played_fragment_delivery(self):
        session, avatar, events = self.make_session()

        def fake_llm(
            text,
            avatar_stream,
            *,
            stream_to_avatar=True,
            datainfo=None,
            chunk_guard=None,
            defer_history_commit=False,
        ):
            self.assertEqual(text, "請串流")
            self.assertTrue(stream_to_avatar)
            self.assertIsNotNone(datainfo)
            self.assertIsNotNone(chunk_guard)
            self.assertTrue(defer_history_commit)
            self.assertTrue(chunk_guard(0))
            info = dict(datainfo)
            info["fragment_sequence"] = 0
            avatar_stream.put_msg_txt("逐段回覆", info)
            return "逐段回覆"

        with patch("src.server.voice_session.llm_response", side_effect=fake_llm):
            started = await session.start_text_turn("請串流", interrupt=False)
            await session._turn_task

        self.assertNotIn("reply_mode", started)
        self.assertNotIn("assistant_response", [item["type"] for item in events])
        self.assertEqual(
            [item for item in events if item["type"] == "assistant_fragment"],
            [],
        )
        session.on_output_audio_frame(avatar.messages[0][1], True)
        fragments = [item for item in events if item["type"] == "assistant_fragment"]
        self.assertEqual([item["text"] for item in fragments], ["逐段回覆"])
        await session.close()

    async def test_streaming_inter_fragment_gap_does_not_falsely_stall(self):
        session, avatar, events = self.make_session()

        def slow_streaming_llm(text, avatar_stream, **kwargs):
            datainfo = kwargs.get("datainfo") or {}
            event0 = {**datainfo, "fragment_sequence": 0}
            session.register_fragment("第一句話。", event0)
            session.on_output_audio(True)
            session.on_output_audio_frame(event0, True)
            session.on_output_audio_frame({**event0, "fragment_end": True}, True)
            # fragment 0 finishes playing, now audio is silent
            # Simulate 60 frames (1.2s) of silence while LLM is still generating
            for _ in range(60):
                session.on_output_audio(False)
            # LLM emits fragment 1 after 1.2s pause
            event1 = {**datainfo, "fragment_sequence": 1}
            session.register_fragment("第二句話。", event1)
            session.on_output_audio(True)
            session.on_output_audio_frame(event1, True)
            session.on_output_audio_frame({**event1, "fragment_end": True}, True)
            return "第一句話。第二句話。"

        with patch("src.server.voice_session.llm_response", side_effect=slow_streaming_llm):
            started = await session.start_text_turn("測試串流間隔不誤殺", interrupt=False)
            await session._turn_task

        # Turn should NOT be cancelled or errored
        errors = [item for item in events if item.get("type") == "state" and item.get("state") == "error"]
        self.assertEqual(errors, [])
        cancelled = [item for item in events if item.get("type") == "turn_cancelled"]
        self.assertEqual(cancelled, [])
        self.assertIsNotNone(session._turn_id)

        # And now all fragments end after LLM finishes
        session.on_output_audio(False)
        session.on_output_audio(False)
        session.on_output_audio(False)
        await asyncio.sleep(0.35)
        await session.close()


class OpenCircuitSessionTests(unittest.IsolatedAsyncioTestCase):
    """An open breaker ends a visitor turn with a fixed sentence, never the LLM."""

    ZH = "我現在暫時無法回答，請稍後再試。"
    EN = "I cannot answer right now. Please try again in a moment."

    def make_session(self, locale="zh-TW"):
        from src.server.reply_streaming.circuit_breaker import ReplyCircuitBreaker

        now = [0.0]
        config = SimpleNamespace(
            asr=SimpleNamespace(type="whisper", model_size="base", language="zh"),
            vad=SimpleNamespace(),
            reply_streaming=SimpleNamespace(),
        )
        avatar = FakeAvatar()
        session = VoiceTurnSession(7, config, avatar, clock=lambda: now[0])
        session._circuit_breaker = ReplyCircuitBreaker(
            clock=lambda: now[0], cooldown_seconds=60.0
        )
        session._conversation["locale"] = locale
        events = []
        session.attach_event_sink(lambda raw: events.append(json.loads(raw)))
        session._segmenter = FakeSegmenter()
        session._asr = FakeASR()
        return session, avatar, events, now

    async def fail_turns(self, session, count=3):
        for _ in range(count):
            with patch(
                "src.server.voice_session.llm_response",
                side_effect=RuntimeError("model unreachable"),
            ):
                await session.start_text_turn("你好", interrupt=False)
                await session._turn_task
            self.assertIsNone(session._turn_id)

    async def play_and_end(self, session, avatar):
        text, eventpoint = avatar.messages[-1]
        session.on_output_audio(True)
        session.on_output_audio_frame(eventpoint, True)
        session.on_output_audio_frame({**eventpoint, "fragment_end": True}, True)
        for _ in range(OUTPUT_STALL_FRAMES):
            session.on_output_audio(False)
        await session._tail_task
        return text

    async def test_three_failed_turns_then_fixed_sentence_in_either_language(self):
        for locale, sentence in (("zh-TW", self.ZH), ("en-US", self.EN)):
            with self.subTest(locale=locale):
                session, avatar, events, _now = self.make_session(locale)
                await self.fail_turns(session)
                self.assertTrue(session._circuit_breaker.is_open)

                with patch("src.server.voice_session.llm_response") as llm:
                    await session.start_text_turn("請問現在幾點", interrupt=False)
                    await session._turn_task
                llm.assert_not_called()

                spoken = await self.play_and_end(session, avatar)
                self.assertEqual(spoken, sentence)
                fragments = [e["text"] for e in events if e["type"] == "assistant_fragment"]
                self.assertEqual(fragments[-1], sentence)
                # Refused turn does not close the breaker.
                self.assertTrue(session._circuit_breaker.is_open)
                await session.close()

    async def test_half_open_retry_after_cooldown_calls_llm_and_closes_on_success(self):
        session, avatar, _events, now = self.make_session("zh-TW")
        await self.fail_turns(session)
        now[0] = 61.0

        def ok_llm(text, avatar_stream, **kwargs):
            info = dict(kwargs["datainfo"])
            info["fragment_sequence"] = 0
            avatar_stream.put_msg_txt("恢復正常回答。", info)
            return "恢復正常回答。"

        with patch("src.server.voice_session.llm_response", side_effect=ok_llm) as llm:
            await session.start_text_turn("恢復了嗎", interrupt=False)
            await session._turn_task
        llm.assert_called_once()
        await self.play_and_end(session, avatar)
        self.assertFalse(session._circuit_breaker.is_open)
        await session.close()

    async def test_read_aloud_turns_neither_count_nor_get_refused(self):
        session, avatar, _events, _now = self.make_session("zh-TW")
        await self.fail_turns(session)
        await session.start_read_aloud_turn("歡迎光臨", interrupt=False)
        self.assertEqual(avatar.messages[-1][0], "歡迎光臨")
        session._fail_playback_turn()
        self.assertTrue(session._circuit_breaker.is_open)
        await session.close()


class WebRTCOfferCapacityTests(unittest.IsolatedAsyncioTestCase):
    async def test_offer_rejects_before_loading_when_session_capacity_is_full(self):
        from src.server.routes.webrtc import offer
        from src.server.state import state

        request = AsyncMock()
        request.json.return_value = {
            "client_role": "console",
            "sdp": "offer",
            "type": "offer",
        }
        config = SimpleNamespace(app=SimpleNamespace(max_session=1))
        with (
            patch.object(state, "model_ready", True),
            patch.object(state, "model", object()),
            patch.object(state, "avatar", object()),
            patch.object(state, "config", config),
            patch.object(state, "avatar_streams", {1: object()}),
            patch.object(state, "session_roles", {1: "console"}, create=True),
        ):
            response = await offer(request)

        self.assertEqual(response.status, 429)
        request.json.assert_awaited_once()

    async def test_console_and_stage_have_independent_capacity(self):
        from src.server.routes.webrtc import offer
        from src.server.state import state

        class ReachedOfferParsing(Exception):
            pass

        request = AsyncMock()
        request.json.return_value = {
            "client_role": "console",
            "sdp": "offer",
            "type": "offer",
        }
        config = SimpleNamespace(app=SimpleNamespace(max_session=1))
        with (
            patch.object(state, "model_ready", True),
            patch.object(state, "model", object()),
            patch.object(state, "avatar", object()),
            patch.object(state, "config", config),
            patch.object(state, "avatar_streams", {1: object()}),
            patch.object(state, "session_roles", {1: "stage"}, create=True),
            patch(
                "src.server.routes.webrtc.RTCSessionDescription",
                side_effect=ReachedOfferParsing,
            ),
        ):
            with self.assertRaises(ReachedOfferParsing):
                await offer(request)


class ChatReplyModeRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_human_chat_delegates_to_text_turn_and_returns_ack(self):
        from src.server.routes.chat import human
        from src.server.state import state

        request = AsyncMock()
        request.json.return_value = {
            "type": "chat",
            "text": "你好",
            "sessionid": 7,
            "interrupt": True,
        }
        voice_session = SimpleNamespace(
            start_text_turn=AsyncMock(
                return_value={
                    "turn_id": "turn-1",
                    "delivery": "events",
                }
            ),
            interrupt=AsyncMock(),
        )
        avatar = SimpleNamespace(flush_talk=Mock())
        with (
            patch.object(state, "voice_sessions", {7: voice_session}),
            patch.object(state, "avatar_streams", {7: avatar}),
        ):
            response = await human(request)

        payload = json.loads(response.text)
        self.assertEqual(payload["code"], 0)
        self.assertEqual(payload["msg"], "accepted")
        self.assertEqual(payload["turn_id"], "turn-1")
        self.assertNotIn("response", payload)
        voice_session.start_text_turn.assert_awaited_once_with("你好", interrupt=True)
        voice_session.interrupt.assert_not_awaited()
        avatar.flush_talk.assert_not_called()

    async def test_human_chat_rejects_missing_voice_session(self):
        from aiohttp import web
        from src.server.routes.chat import human
        from src.server.state import state

        request = AsyncMock()
        request.json.return_value = {
            "type": "chat",
            "text": "你好",
            "sessionid": 99,
        }
        with patch.object(state, "voice_sessions", {}), patch.object(
            state, "avatar_streams", {}
        ):
            with self.assertRaises(web.HTTPConflict):
                await human(request)

    async def test_human_chat_rejects_when_event_sink_is_not_ready(self):
        from aiohttp import web
        from src.server.routes.chat import human
        from src.server.state import state

        request = AsyncMock()
        request.json.return_value = {
            "type": "chat",
            "text": "你好",
            "sessionid": 7,
        }
        voice_session = SimpleNamespace(event_sink_ready=False)
        with (
            patch.object(state, "voice_sessions", {7: voice_session}),
            patch.object(state, "avatar_streams", {7: object()}),
        ):
            with self.assertRaises(web.HTTPConflict):
                await human(request)


class VoiceSessionPrepareTests(unittest.IsolatedAsyncioTestCase):
    async def test_prepare_prewarms_voice_for_all_non_default_locales(self):
        from src.config.schema import Config

        for locale, expected in (("zh-TW", False), ("en-US", True), ("ja-JP", True), ("ko-KR", True)):
            cfg = Config()
            cfg.conversation.locale = locale
            cfg.vad.enabled = True
            session = VoiceTurnSession(sessionid=1, config=cfg, avatar=FakeAvatar())
            with (
                patch.object(session, "_prepare_sync", return_value=None),
                patch.object(session, "_warm_knowledge_embedding", new=AsyncMock()),
                patch("src.server.conversations.warm_voice", new=AsyncMock()) as warm_mock,
            ):
                await session.prepare()
                if expected:
                    warm_mock.assert_awaited_once()
                else:
                    warm_mock.assert_not_awaited()


class VoiceSessionAuditFixTests(unittest.IsolatedAsyncioTestCase):
    def _make_session(self, *, test_result_sink=None, presenter="console"):
        from copy import deepcopy
        from src.config.schema import Config

        cfg = Config()
        cfg.vad.enabled = False
        avatar = SimpleNamespace(
            config=deepcopy(cfg),
            flush_talk=Mock(),
            put_msg_txt=Mock(),
        )
        events = []
        session = VoiceTurnSession(
            sessionid=42,
            config=cfg,
            avatar=avatar,
            presenter=presenter,
            test_result_sink=test_result_sink,
        )
        session.attach_event_sink(lambda raw: events.append(json.loads(raw)))
        return session, events

    async def test_overlapping_interrupt_does_not_clobber_new_turn_and_cancels_tasks(self):
        session, _events = self._make_session()
        tail_task = asyncio.create_task(asyncio.sleep(10))
        finalize_task = asyncio.create_task(asyncio.sleep(10))
        session._turn_id = "turn-1"
        session._start_turn_context("turn-1")
        session._tail_task = tail_task
        session._finalize_task = finalize_task

        first = asyncio.create_task(session.interrupt())
        await asyncio.sleep(0.05)
        self.assertTrue(tail_task.cancelled() or tail_task.done())
        self.assertTrue(finalize_task.cancelled() or finalize_task.done())
        self.assertIsNone(session._tail_task)
        self.assertIsNone(session._finalize_task)

        session._generation += 1
        session._turn_id = "turn-2"
        session._start_turn_context("turn-2")
        session._close_gate()

        await first
        self.assertEqual(session._turn_id, "turn-2")
        self.assertFalse(session._gate_open)
        await session.close()

    async def test_start_read_aloud_turn_resets_turn_id_on_put_msg_txt_error(self):
        session, _events = self._make_session()
        session.avatar.put_msg_txt.side_effect = RuntimeError("tts boom")

        with self.assertRaisesRegex(RuntimeError, "tts boom"):
            await session.start_read_aloud_turn("你好", interrupt=False)

        self.assertIsNone(session._turn_id)
        await session.close()

    async def test_tracked_turn_id_sets_are_bounded_and_cleared_on_reset(self):
        session, _events = self._make_session()
        for idx in range(300):
            tid = f"turn-{idx}"
            session._start_turn_context(tid)
            session._commit_history("completed", turn_id=tid)
            session._emit_turn_metrics("completed", turn_id=tid)

        self.assertLessEqual(len(session._history_finalized_turns), 256)
        self.assertLessEqual(len(session._metrics_emitted_turns), 256)
        self.assertIn("turn-299", session._history_finalized_turns)
        self.assertIn("turn-299", session._metrics_emitted_turns)
        self.assertNotIn("turn-0", session._history_finalized_turns)
        self.assertNotIn("turn-0", session._metrics_emitted_turns)

        session.reset_conversation()
        self.assertEqual(len(session._history_finalized_turns), 0)
        self.assertEqual(len(session._metrics_emitted_turns), 0)
        await session.close()

    async def test_apply_conversation_control_no_duplicate_error_and_returns_bool(self):
        from copy import deepcopy
        from src.config.schema import Config

        cfg = Config()
        cfg.asr.type = "whisper"
        cfg.tts.type = "edgetts"
        cfg.vad.enabled = False
        avatar = SimpleNamespace(config=deepcopy(cfg), flush_talk=Mock(), put_msg_txt=Mock())
        events = []
        session = VoiceTurnSession(sessionid=43, config=cfg, avatar=avatar)
        session.attach_event_sink(lambda raw: events.append(json.loads(raw)))

        with patch("src.server.conversations.warm_voice", new=AsyncMock(side_effect=RuntimeError("boom"))):
            ok = await session._apply_conversation_control({"locale": "en-US"})
        self.assertFalse(ok)
        self.assertEqual(len([e for e in events if e.get("type") == "conversation_settings_error"]), 1)

        events.clear()
        ok_invalid = await session._apply_conversation_control({"bogus": 123})
        self.assertFalse(ok_invalid)
        self.assertEqual(len([e for e in events if e.get("type") == "conversation_settings_error"]), 1)

        with patch("src.server.conversations.warm_voice", new=AsyncMock(return_value=None)):
            ok_good = await session._apply_conversation_control({"locale": "en-US"})
        self.assertTrue(ok_good)
        await session.close()

    async def test_fail_playback_turn_cancels_turn_and_tail_tasks(self):
        from src.server.voice import playback as voice_playback

        session, _events = self._make_session()
        session._turn_id = "turn-fail"
        session._start_turn_context("turn-fail")
        turn_task = asyncio.create_task(asyncio.sleep(10))
        tail_task = asyncio.create_task(asyncio.sleep(10))
        session._turn_task = turn_task
        session._tail_task = tail_task

        voice_playback.fail_playback_turn(session)
        await asyncio.sleep(0)

        self.assertTrue(turn_task.cancelled())
        self.assertTrue(tail_task.cancelled())
        self.assertIsNone(session._turn_task)
        self.assertIsNone(session._tail_task)
        self.assertIsNone(session._turn_id)
        await session.close()

    async def test_finish_tail_guard_does_not_clear_newer_turn(self):
        from src.server.voice import playback as voice_playback

        session, _events = self._make_session()
        session._turn_id = "turn-old"
        session._start_turn_context("turn-old")

        guard = asyncio.create_task(voice_playback.finish_tail_guard(session))
        await asyncio.sleep(0.05)

        session._generation += 1
        session._turn_id = "turn-new"
        session._start_turn_context("turn-new")

        await guard
        self.assertEqual(session._turn_id, "turn-new")
        await session.close()

    async def test_handle_control_ignores_non_dict_json(self):
        session, events = self._make_session()
        events.clear()
        for raw in ("[]", '"hello"', "123", "null"):
            session.handle_control(raw)
        self.assertEqual(events, [])
        await session.close()

    async def test_call_soon_threadsafe_callbacks_recheck_captured_generation(self):
        from src.server.voice import events as voice_events

        session, events = self._make_session()
        session._event_loop = asyncio.get_running_loop()
        session._turn_id = "turn-1"
        session._start_turn_context("turn-1")
        gen = session._generation

        voice_events.on_llm_chunk(
            session, "hi", {"turn_id": "turn-1", "generation": gen, "llm_sequence": 0}
        )
        voice_events.on_board_event(
            session, {"turn_id": "turn-1", "kind": "begin", "title": "T"}
        )
        voice_events.on_mode_event(session, "turn-1", "board")

        session._generation += 1
        session._turn_id = "turn-2"
        session._start_turn_context("turn-2")
        events.clear()

        await asyncio.sleep(0)
        self.assertEqual(events, [])
        await session.close()

    async def test_context_capacity_error_fails_context_and_emits_metrics(self):
        from src.llm.context_usage import ContextCapacityError
        from src.server.voice import turn_runner as voice_turn_runner

        sink_results = []
        session, events = self._make_session(test_result_sink=sink_results.append)
        session._turn_id = "turn-ctx"
        session._start_turn_context("turn-ctx")
        turn_context = session._turn_context
        gen = session._generation

        voice_turn_runner.handle_turn_error(
            session, ContextCapacityError("context_capacity"), "turn-ctx", gen
        )

        self.assertTrue(turn_context.terminal)
        self.assertEqual(turn_context.terminal_reason, "context_capacity")
        self.assertEqual(len(sink_results), 1)
        self.assertEqual(sink_results[0]["terminal_reason"], "context_capacity")
        self.assertTrue(
            any(
                e["type"] == "turn_metrics" and e["terminal_reason"] == "context_capacity"
                for e in events
            )
        )
        self.assertIsNone(session._turn_id)
        await session.close()

    async def test_discarded_vad_burst_and_empty_ptt_flush_clear_turn_id(self):
        from src.config.schema import Config

        cfg = Config()
        cfg.vad.enabled = True
        session = VoiceTurnSession(701, cfg, FakeAvatar())
        session._event_sink = lambda _raw: None
        session._gate_open = True

        # Simulate noise burst crossing speech_start_ms then dropping below min_speech_ms.
        class _BurstSeg:
            def __init__(self):
                self.is_speaking = False
                self._step = 0

            def reset(self):
                pass

            def process(self, _pcm):
                self._step += 1
                self.is_speaking = self._step == 1
                return []

            def flush(self):
                self.is_speaking = False
                return []

        session._segmenter = _BurstSeg()
        await session.feed_pcm(np.zeros(512, dtype=np.int16))
        self.assertIsNotNone(session._turn_id)
        await session.feed_pcm(np.zeros(512, dtype=np.int16))
        self.assertIsNone(session._turn_id)
        self.assertTrue(session._gate_open)

        # Simulate PTT release whose flush yields [].
        session._turn_id = "ptt-turn"
        session._start_turn_context("ptt-turn")
        await session._finalize_capture()
        self.assertIsNone(session._turn_id)
        self.assertTrue(session._gate_open)
        await session.close()

    async def test_interrupt_clears_talk_held_with_vad_disabled(self):
        from src.config.schema import Config

        cfg = Config()
        cfg.vad.enabled = False
        session = VoiceTurnSession(702, cfg, FakeAvatar())
        session._event_sink = lambda _raw: None
        session._talk_held = True
        await session.interrupt()
        self.assertFalse(session._talk_held)
        self.assertFalse(session._gate_open)
        await session.close()

    async def test_on_board_event_rejects_explicit_stale_generation(self):
        from src.config.schema import Config
        from src.server.voice import events as voice_events

        emitted = []
        session = VoiceTurnSession(703, Config(), FakeAvatar())
        session._event_loop = asyncio.get_running_loop()
        session._event_sink = lambda raw: emitted.append(json.loads(raw))
        session._turn_id = "turn-1"
        session._generation = 2
        voice_events.on_board_event(
            session, {"turn_id": "turn-1", "generation": 1, "kind": "begin", "title": "Stale"}
        )
        await asyncio.sleep(0)
        self.assertFalse(any(ev.get("type", "").startswith("board_") for ev in emitted))
        await session.close()


if __name__ == "__main__":
    unittest.main()
