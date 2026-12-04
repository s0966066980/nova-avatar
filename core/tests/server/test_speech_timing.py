# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import asyncio
import queue
import time
import unittest
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import numpy as np

from nova_core.server.reply_streaming.sentence_fragmenter import TextStreamProcessor
from nova_tts.base import BaseTTS
import pytest

pytestmark = pytest.mark.conversation


class TTSSpeechTextTests(unittest.TestCase):
    def test_tts_queue_removes_markdown_markers_and_emoji_before_synthesis(self):
        config = SimpleNamespace(audio=SimpleNamespace(fps=50))
        tts = BaseTTS(config, SimpleNamespace())

        tts.put_msg_txt("**這很重要**，請確認。😊")

        text, metadata = tts.msgqueue.get_nowait()
        self.assertEqual(text, "這很重要，請確認。")
        self.assertEqual(metadata, {})


class WebRTCPacingTests(unittest.IsolatedAsyncioTestCase):

    async def test_video_scheduler_jitter_does_not_create_periodic_rtp_gaps(self):
        from nova_core.server.webrtc_player import VIDEO_CLOCK_RATE, PlayerStreamTrack

        now = [100.0]
        timestamps = []
        releases = []

        async def overshooting_sleep(delay):
            now[0] += delay + 0.001

        track = PlayerStreamTrack(None, kind="video")
        try:
            with (
                patch("nova_core.server.webrtc_player.time.monotonic", side_effect=lambda: now[0]),
                patch("nova_core.server.webrtc_player.asyncio.sleep", new=overshooting_sleep),
                patch("nova_core.server.webrtc_player.mylogger"),
            ):
                for _ in range(160):
                    pts, _ = await track.next_timestamp()
                    timestamps.append(pts)
                    releases.append(now[0])
                    now[0] += 0.010  # Encode the frame before requesting another.

            gaps = np.diff(timestamps) / VIDEO_CLOCK_RATE
            self.assertLess(max(gaps), 0.050)
            self.assertLess(
                max(abs(pts / VIDEO_CLOCK_RATE - (at - releases[0]))
                    for pts, at in zip(timestamps, releases)),
                0.005,
            )
        finally:
            track.stop()


    async def test_player_reports_media_debt_and_av_offset_without_frames(self):
        from nova_core.server.webrtc_player import HumanPlayer

        observations = []
        player = HumanPlayer(
            None,
            on_media_timing=lambda **values: observations.append(values),
        )
        await player.audio.enqueue(object())
        await player.video.enqueue(object())

        eventpoint = {"turn_id": "turn-1", "generation": 0, "media_sequence": 0}
        player.notify_media_timing("audio", 0.10, eventpoint)
        player.notify_media_timing("video", 0.14, eventpoint)

        self.assertEqual(
            observations[-1],
            {
                "media_debt_seconds": 0.02,
                "av_offset_seconds": 0.04,
            },
        )
        player.audio.stop()
        player.video.stop()

    async def test_player_ignores_unpaired_media_for_av_metric(self):
        from nova_core.server.webrtc_player import HumanPlayer

        observations = []
        player = HumanPlayer(
            None,
            on_media_timing=lambda **values: observations.append(values),
        )

        player.notify_media_timing(
            "audio",
            0.10,
            {"turn_id": "turn-1", "generation": 0, "media_sequence": 0},
        )
        player.notify_media_timing(
            "video",
            0.26,
            {"turn_id": "turn-1", "generation": 0, "media_sequence": 3},
        )

        self.assertIsNone(observations[-1]["av_offset_seconds"])
        player.audio.stop()
        player.video.stop()

    async def test_speech_start_discards_only_paired_idle_runway(self):
        from nova_core.server.webrtc_player import HumanPlayer, VIDEO_PTIME

        player = HumanPlayer(None)
        audio = player.audio
        video = player.video
        for _ in range(audio.max_buffer_frames):
            await audio.enqueue(object())
        for _ in range(video.max_buffer_frames):
            await video.enqueue(object())

        await player.prepare_speech_start()

        # Keep at most one paired 40 ms idle runway.  A longer runway is
        # audible as avoidable silence before the first spoken PCM packet.
        self.assertLessEqual(audio.buffered_duration, 0.06)
        self.assertLessEqual(video.buffered_duration, 0.06)
        self.assertLessEqual(
            abs(audio.buffered_duration - video.buffered_duration),
            VIDEO_PTIME,
        )
        audio.stop()
        video.stop()

    async def test_speech_start_trims_idle_frames_tagged_with_avatar_epoch(self):
        # Since avatar epochs were added, every idle renderer frame carries
        # {"avatar_epoch": n}.  That marker is not reply metadata, so it must
        # not stop the trim (regression: ~0.2 s idle audio before speech).
        from nova_core.server.webrtc_player import HumanPlayer

        player = HumanPlayer(None)
        audio = player.audio
        video = player.video
        for _ in range(audio.max_buffer_frames):
            await audio.enqueue(object(), {"avatar_epoch": 3})
        for _ in range(video.max_buffer_frames):
            await video.enqueue(object(), {"avatar_epoch": 3})

        await player.prepare_speech_start()

        self.assertLessEqual(audio.buffered_duration, 0.06)
        self.assertLessEqual(video.buffered_duration, 0.06)
        audio.stop()
        video.stop()

    async def test_speech_start_keeps_queued_reply_audio(self):
        from nova_core.server.webrtc_player import HumanPlayer

        player = HumanPlayer(None)
        audio = player.audio
        video = player.video
        reply = {
            "turn_id": "turn-1",
            "generation": 0,
            "media_sequence": 0,
            "avatar_epoch": 3,
        }
        await audio.enqueue(object(), {"avatar_epoch": 3})
        await audio.enqueue(object(), {"avatar_epoch": 3})
        for _ in range(audio.max_buffer_frames - 2):
            await audio.enqueue(object(), reply)
        for _ in range(video.max_buffer_frames):
            await video.enqueue(object(), {"avatar_epoch": 3})

        await player.prepare_speech_start()

        # Only the leading idle pair is trimmed; reply PCM is never dropped.
        self.assertEqual(audio._queue.qsize(), audio.max_buffer_frames - 2)
        self.assertTrue(all(item[1] is reply for item in audio._queue._queue))
        audio.stop()
        video.stop()

    async def test_audio_and_video_apply_equal_low_latency_backpressure(self):
        from nova_core.server.webrtc_player import HumanPlayer

        player = HumanPlayer(None)
        audio = player.audio
        video = player.video

        self.assertLessEqual(audio.max_buffer_duration, 0.25)
        self.assertAlmostEqual(
            audio.max_buffer_duration,
            video.max_buffer_duration,
            places=3,
        )

        for _ in range(audio.max_buffer_frames):
            await audio.enqueue(object())
        blocked_put = asyncio.create_task(audio.enqueue(object()))
        await asyncio.sleep(0)

        self.assertFalse(blocked_put.done())
        self.assertLessEqual(audio.buffered_duration, 0.25)

        blocked_put.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await blocked_put
        audio.stop()
        video.stop()

    async def test_audio_and_video_share_one_stall_rebase(self):
        from nova_core.server.webrtc_player import HumanPlayer

        now = [100.0]
        sleeper = AsyncMock()
        player = HumanPlayer(None)
        audio = player.audio
        video = player.video

        with (
            patch("nova_core.server.webrtc_player.time.time", side_effect=lambda: now[0]),
            patch("nova_core.server.webrtc_player.time.monotonic", side_effect=lambda: now[0]),
            patch("nova_core.server.webrtc_player.asyncio.sleep", new=sleeper),
            patch("nova_core.server.webrtc_player.mylogger") as pacing_logger,
        ):
            await audio.next_timestamp()
            await video.next_timestamp()
            now[0] += 1.0
            await audio.next_timestamp()
            now[0] += 0.08
            await video.next_timestamp()

        self.assertAlmostEqual(audio._start, video._start, places=6)
        pacing_logger.warning.assert_called_once()
        audio.stop()
        video.stop()

    async def test_audio_rebases_and_video_skips_after_stall_without_bursting(self):
        from nova_core.server.webrtc_player import (
            AUDIO_PTIME,
            SAMPLE_RATE,
            VIDEO_CLOCK_RATE,
            VIDEO_PTIME,
            PlayerStreamTrack,
        )

        cases = (
            ("audio", AUDIO_PTIME, SAMPLE_RATE),
            ("video", VIDEO_PTIME, VIDEO_CLOCK_RATE),
        )
        for kind, packet_time, clock_rate in cases:
            with self.subTest(kind=kind):
                now = [100.0]
                sleeper = AsyncMock()
                track = PlayerStreamTrack(None, kind=kind)

                with (
                    patch("nova_core.server.webrtc_player.time.time", side_effect=lambda: now[0]),
                    patch("nova_core.server.webrtc_player.time.monotonic", side_effect=lambda: now[0]),
                    patch("nova_core.server.webrtc_player.asyncio.sleep", new=sleeper),
                    patch("nova_core.server.webrtc_player.mylogger") as pacing_logger,
                ):
                    first_pts, _ = await track.next_timestamp()
                    now[0] += 1.0
                    second_pts, _ = await track.next_timestamp()
                    third_pts, _ = await track.next_timestamp()

                sleeper.assert_awaited_once()
                pacing_logger.warning.assert_called_once()
                self.assertAlmostEqual(
                    sleeper.await_args.args[0], packet_time, places=6
                )
                packet_ticks = int(packet_time * clock_rate)
                expected = (
                    [0, packet_ticks, packet_ticks * 2]
                    if kind == "audio"
                    else [0, clock_rate, clock_rate + packet_ticks]
                )
                self.assertEqual([first_pts, second_pts, third_pts], expected)
                track.stop()

    async def test_video_does_not_release_catch_up_frames_after_short_stall(self):
        from nova_core.server.webrtc_player import VIDEO_PTIME, PlayerStreamTrack

        now = [100.0]
        deliveries = []

        async def fake_sleep(delay):
            now[0] += delay

        track = PlayerStreamTrack(None, kind="video")
        with (
            patch("nova_core.server.webrtc_player.time.monotonic", side_effect=lambda: now[0]),
            patch("nova_core.server.webrtc_player.asyncio.sleep", new=fake_sleep),
            patch("nova_core.server.webrtc_player.mylogger"),
        ):
            await track.next_timestamp()
            deliveries.append(now[0])
            now[0] += 0.080
            for _ in range(4):
                await track.next_timestamp()
                deliveries.append(now[0])

        intervals = [
            deliveries[index] - deliveries[index - 1]
            for index in range(1, len(deliveries))
        ]
        self.assertGreaterEqual(intervals[0], 0.079)
        for interval in intervals[1:]:
            self.assertGreaterEqual(interval, VIDEO_PTIME - 0.001)
        track.stop()

    async def test_audio_does_not_catch_up_after_sub_threshold_stall(self):
        from nova_core.server.webrtc_player import AUDIO_PTIME, SAMPLE_RATE, PlayerStreamTrack

        now = [100.0]
        deliveries = []

        async def fake_sleep(delay):
            now[0] += delay

        track = PlayerStreamTrack(None, kind="audio")
        with (
            patch("nova_core.server.webrtc_player.time.monotonic", side_effect=lambda: now[0]),
            patch("nova_core.server.webrtc_player.asyncio.sleep", new=fake_sleep),
            patch("nova_core.server.webrtc_player.mylogger"),
        ):
            pts_list = []
            first_pts, _ = await track.next_timestamp()
            pts_list.append(first_pts)
            deliveries.append(now[0])
            now[0] += 0.090
            for _ in range(5):
                pts, _ = await track.next_timestamp()
                pts_list.append(pts)
                deliveries.append(now[0])

        packet_ticks = int(AUDIO_PTIME * SAMPLE_RATE)
        self.assertEqual(pts_list, [index * packet_ticks for index in range(6)])
        intervals = [
            round(deliveries[index] - deliveries[index - 1], 6)
            for index in range(1, len(deliveries))
        ]
        self.assertGreaterEqual(intervals[0], 0.089)
        for interval in intervals[1:]:
            self.assertGreater(interval, 0.015)
            self.assertLess(interval, 0.025)
        self.assertFalse(
            any(
                left < 0.005 and right < 0.005
                for left, right in zip(intervals, intervals[1:])
            )
        )
        self.assertEqual(track.catch_up_burst_count, 0)
        track.stop()

    async def test_audio_recovers_20ms_pacing_after_short_stalls(self):
        from nova_core.server.webrtc_player import AUDIO_PTIME, SAMPLE_RATE, PlayerStreamTrack

        for stall in (0.030, 0.050, 0.090, 0.100, 1.0):
            with self.subTest(stall=stall):
                now = [100.0]

                async def fake_sleep(delay):
                    now[0] += delay

                track = PlayerStreamTrack(None, kind="audio")
                with (
                    patch("nova_core.server.webrtc_player.time.monotonic", side_effect=lambda: now[0]),
                    patch("nova_core.server.webrtc_player.asyncio.sleep", new=fake_sleep),
                    patch("nova_core.server.webrtc_player.mylogger"),
                ):
                    pts_list = []
                    deliveries = []
                    first_pts, _ = await track.next_timestamp()
                    pts_list.append(first_pts)
                    deliveries.append(now[0])
                    now[0] += stall
                    for _ in range(4):
                        pts, _ = await track.next_timestamp()
                        pts_list.append(pts)
                        deliveries.append(now[0])

                packet_ticks = int(AUDIO_PTIME * SAMPLE_RATE)
                self.assertEqual(
                    pts_list,
                    [index * packet_ticks for index in range(5)],
                )
                intervals = [
                    round(deliveries[index] - deliveries[index - 1], 6)
                    for index in range(1, len(deliveries))
                ]
                self.assertGreaterEqual(intervals[0], stall - 0.001)
                for interval in intervals[1:]:
                    self.assertGreater(interval, 0.015)
                    self.assertLess(interval, 0.025)
                self.assertEqual(track.catch_up_burst_count, 0)
                track.stop()

    async def test_audio_pacing_callback_is_content_free(self):
        from nova_core.server.webrtc_player import HumanPlayer

        observations = []
        now = [100.0]

        async def fake_sleep(delay):
            now[0] += delay

        player = HumanPlayer(
            None,
            on_audio_pacing=lambda **values: observations.append(values),
        )
        with (
            patch("nova_core.server.webrtc_player.time.monotonic", side_effect=lambda: now[0]),
            patch("nova_core.server.webrtc_player.asyncio.sleep", new=fake_sleep),
            patch("nova_core.server.webrtc_player.mylogger"),
        ):
            await player.audio.next_timestamp()
            now[0] += 0.090
            await player.audio.next_timestamp()
            await player.audio.next_timestamp()

        self.assertTrue(observations)
        self.assertGreaterEqual(observations[-1]["rebase_count"], 1)
        self.assertEqual(observations[-1]["catch_up_burst_count"], 0)
        self.assertTrue(
            {"text", "transcript", "pcm", "samples"}.isdisjoint(observations[-1])
        )
        player.audio.stop()
        player.video.stop()


class TextStreamTimingTests(unittest.TestCase):
    def test_comma_clause_waits_for_sentence_end(self):
        emitted = []
        processor = TextStreamProcessor()

        processor.process_chunk("我是 Linly 數字人助手，", emitted.append)
        self.assertEqual(emitted, [])

        processor.process_chunk("很高興為你服務，也可以協助處理各種問題。", emitted.append)
        self.assertEqual(
            emitted,
            ["我是 Linly 數字人助手，很高興為你服務，也可以協助處理各種問題。"],
        )


class MuseTalkAudioWindowTests(unittest.TestCase):
    def test_feature_window_is_centered_on_the_video_frame(self):
        from nova_render.musetalk.whisper.audio2feature import Audio2Feature

        processor = Audio2Feature.__new__(Audio2Feature)
        features = np.zeros((64, 5, 384), dtype=np.float32)

        _, selected = processor.get_sliced_feature(
            features,
            vid_idx=5,
            audio_feat_length=[2, 2],
            fps=25,
        )

        self.assertEqual(selected, list(range(6, 16)))


class MuseTalkBufferPolicyTests(unittest.TestCase):
    def test_empty_batch_uses_one_blocking_poll(self):
        from nova_render.audio_stream_handler import BaseAudioStreamHandler

        config = SimpleNamespace(
            audio=SimpleNamespace(fps=50, l=2, r=2),
            model=SimpleNamespace(batch_size=8),
        )
        handler = BaseAudioStreamHandler(config, parent=None)
        started = time.perf_counter()
        frames = handler.get_audio_frames(16)
        elapsed = time.perf_counter() - started

        self.assertEqual(len(frames), 16)
        self.assertLess(elapsed, 0.08)

    def test_waits_for_pending_tts_while_playback_has_headroom(self):
        from nova_render.musetalk.avatar import should_wait_for_tts_audio

        self.assertTrue(
            should_wait_for_tts_audio(
                tts_pending=True,
                queued_audio_frames=8,
                required_audio_frames=32,
                queued_video_frames=5,
            )
        )

    def test_partial_tts_batch_waits_instead_of_inserting_mid_speech_silence(self):
        from nova_render.musetalk.avatar import should_wait_for_tts_audio

        # Once real speech has entered the queue, consuming a short batch makes
        # run_step() fill the remainder with timeout-generated silence.  Keep
        # the partial batch intact even when the video runway is temporarily low.
        self.assertTrue(
            should_wait_for_tts_audio(True, 8, 32, queued_video_frames=4)
        )

    def test_pending_tts_wait_is_bounded_to_keep_idle_video_advancing(self):
        from nova_render.musetalk.avatar import (
            MAX_TTS_AUDIO_WAIT_SECONDS,
            should_wait_for_tts_audio,
        )

        self.assertTrue(
            should_wait_for_tts_audio(
                True,
                8,
                32,
                queued_video_frames=5,
                pending_wait_seconds=MAX_TTS_AUDIO_WAIT_SECONDS - 0.001,
            )
        )
        self.assertFalse(
            should_wait_for_tts_audio(
                True,
                8,
                32,
                queued_video_frames=5,
                pending_wait_seconds=MAX_TTS_AUDIO_WAIT_SECONDS,
            )
        )

    def test_does_not_starve_idle_playback_or_delay_ready_audio(self):
        from nova_render.musetalk.avatar import should_wait_for_tts_audio

        self.assertFalse(
            should_wait_for_tts_audio(True, 0, 32, queued_video_frames=4)
        )
        self.assertFalse(
            should_wait_for_tts_audio(True, 32, 32, queued_video_frames=5)
        )
        self.assertFalse(
            should_wait_for_tts_audio(False, 0, 32, queued_video_frames=5)
        )

    def test_tts_reports_work_while_synthesis_is_active(self):
        started = Event()
        release = Event()
        quit_event = Event()

        class BlockingTTS(BaseTTS):
            def txt_to_audio(self, msg):
                started.set()
                release.wait(timeout=1)

        config = SimpleNamespace(audio=SimpleNamespace(fps=50))
        tts = BlockingTTS(config, sink=None)
        tts.put_msg_txt("測試語音")
        worker = Thread(target=tts.process_tts, args=(quit_event,), daemon=True)
        worker.start()

        self.assertTrue(started.wait(timeout=1))
        self.assertTrue(tts.has_pending_work())

        quit_event.set()
        release.set()
        worker.join(timeout=1)
        self.assertFalse(tts.has_pending_work())


class MuseTalkShutdownTests(unittest.TestCase):
    def test_full_result_queue_releases_inference_when_stopping(self):
        from nova_render.musetalk.avatar import put_result_frame

        result_queue = queue.Queue(maxsize=1)
        result_queue.put(object())
        quit_event = Event()
        outcome = []
        worker = Thread(
            target=lambda: outcome.append(
                put_result_frame(result_queue, object(), quit_event)
            )
        )
        worker.start()
        self.assertTrue(worker.is_alive())

        quit_event.set()
        worker.join(timeout=0.3)

        self.assertFalse(worker.is_alive())
        self.assertEqual(outcome, [False])


class MuseTalkResultQueuePolicyTests(unittest.TestCase):
    @staticmethod
    def _idle_result(index):
        idle_audio = [
            (np.zeros(320, dtype=np.float32), 1, None),
            (np.zeros(320, dtype=np.float32), 1, None),
        ]
        return (None, index, idle_audio)

    def test_full_idle_queue_does_not_block_the_inference_thread(self):
        from nova_render.musetalk.avatar import put_result_frame

        result_queue = queue.Queue(maxsize=1)
        result_queue.put(self._idle_result(0))
        quit_event = Event()
        outcome = []
        worker = Thread(
            target=lambda: outcome.append(
                put_result_frame(result_queue, self._idle_result(1), quit_event)
            )
        )

        worker.start()
        worker.join(timeout=0.2)
        if worker.is_alive():
            quit_event.set()
            worker.join(timeout=0.3)

        self.assertFalse(worker.is_alive())
        self.assertEqual(outcome, [True])
        self.assertEqual(result_queue.qsize(), 1)

    def test_first_speech_result_does_not_wait_behind_idle_backlog(self):
        from nova_render.musetalk.avatar import put_result_frame

        result_queue = queue.Queue(maxsize=16)
        for index in range(12):
            result_queue.put(self._idle_result(index))

        speech_event = {
            "turn_id": "turn-1",
            "generation": 1,
            "fragment_sequence": 0,
            "media_sequence": 0,
            "status": "start",
        }
        speech_audio = [
            (np.ones(320, dtype=np.float32) * 0.1, 0, speech_event),
            (np.ones(320, dtype=np.float32) * 0.1, 0, speech_event),
        ]

        accepted = put_result_frame(
            result_queue,
            (object(), 12, speech_audio),
            Event(),
        )

        self.assertTrue(accepted)
        self.assertEqual(result_queue.qsize(), 1)
        queued = result_queue.get_nowait()
        self.assertEqual(queued[2], speech_audio)


class MuseTalkIdleContinuityTests(unittest.TestCase):
    def test_dropped_idle_surplus_does_not_skip_source_frames(self):
        """Idle rendering outruns the 25 fps consumer. The surplus silent pairs
        may be dropped, but the frames that do play must stay consecutive;
        skipping indices made idle motion visibly stutter."""
        from nova_render.musetalk.avatar import inference

        batch_size = 4
        quit_event = Event()
        result_queue = queue.Queue(maxsize=3)
        delivered = []
        audio_out_queue = queue.Queue()
        for _ in range(batch_size * 2 * 2):
            audio_out_queue.put((np.zeros(320, dtype=np.float32), 1, None))

        class FeatureQueue:
            calls = 0

            def get(self, block=True, timeout=None):
                self.calls += 1
                while not result_queue.empty():
                    delivered.append(result_queue.get_nowait()[1])
                if self.calls > 2:
                    quit_event.set()
                    raise queue.Empty
                return [np.zeros(1, dtype=np.float32)] * batch_size

        inference(
            quit_event,
            batch_size,
            [None] * 20,
            FeatureQueue(),
            audio_out_queue,
            result_queue,
            None,
            None,
            None,
            None,
        )

        self.assertEqual(delivered, [0, 1, 2, 3, 4, 5])


class MuseTalkSpeechOnsetTests(unittest.TestCase):
    def test_mixed_batch_keeps_leading_silent_pair_idle(self):
        import torch

        from nova_render.musetalk.avatar import inference

        quit_event = Event()
        audio_feat_queue = queue.Queue()
        audio_out_queue = queue.Queue()

        audio_feat_queue.put([np.zeros(1, dtype=np.float32) for _ in range(2)])
        # Edge keeps a short natural pause before the first active sample.  All
        # four frames belong to TTS (type 0), but only the second video pair is
        # audible and should receive a generated mouth frame.
        for amplitude in (0.0, 0.0, 0.1, 0.1):
            audio_out_queue.put(
                (np.full(320, amplitude, dtype=np.float32), 0, None)
            )

        class ResultQueue(queue.Queue):
            def put(self, item, block=True, timeout=None):
                super().put(item, block=block, timeout=timeout)
                if self.qsize() == 2:
                    quit_event.set()

        class FakeModel:
            dtype = torch.float32

            def __call__(self, latent_batch, _timesteps, **_kwargs):
                return SimpleNamespace(sample=latent_batch)

        class FakeVAE:
            @staticmethod
            def decode_latents(_pred_latents):
                return ["mouth-0", "mouth-1"]

        result_queue = ResultQueue()
        inference(
            quit_event,
            2,
            [torch.zeros((1, 1), dtype=torch.float32)],
            audio_feat_queue,
            audio_out_queue,
            result_queue,
            FakeVAE(),
            SimpleNamespace(device=torch.device("cpu"), model=FakeModel()),
            lambda value: value,
            torch.tensor([0]),
        )

        results = [result_queue.get_nowait() for _ in range(2)]
        self.assertEqual([item[0] for item in results], [None, "mouth-1"])
        self.assertEqual(
            [[frame_type for _, frame_type, _ in item[2]] for item in results],
            [[1, 1], [0, 0]],
        )


if __name__ == "__main__":
    unittest.main()
