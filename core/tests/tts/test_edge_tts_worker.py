# Copyright (c) 2026 Kedreamix
# Modified by HongXian0903, 2026
# SPDX-License-Identifier: Apache-2.0

import asyncio
import time
import unittest
from contextlib import contextmanager
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from aiohttp import WSServerHandshakeError
import numpy as np

from nova_contracts.tts import TtsEngineSettings
from nova_tts.config_section import TTSConfig
from nova_core.server.app import _await_edge_tts_prewarm, _start_edge_tts_prewarm
from nova_tts.adapter import InProcessTtsService
from edge_fakes import _handshake_error, _mp3_fixture, make_edge_tts
import pytest

pytestmark = pytest.mark.speech

FIRST_FRAGMENT = {"turn_id": "turn-1", "generation": 1, "fragment_sequence": 0}


class Parent:
    """The sink the engine speaks into: keeps every frame and every failure."""

    def __init__(self):
        self.frames = []
        self.failures = []
        self.first_pcm = Event()  # the first (or only) fragment is audible

    def put_audio_frame(self, _frame, eventpoint):
        self.frames.append(dict(eventpoint))
        if eventpoint.get("fragment_sequence") in (None, 0):
            self.first_pcm.set()

    def notify_fragment_synthesis_failed(self, eventpoint, reason):
        self.failures.append((dict(eventpoint), reason))

    @property
    def sequences(self):
        return [event.get("fragment_sequence") for event in self.frames]


# Each of these builds the stream() of one fake Edge connection.

def audio(*, started=None, until=None):
    """One playable MP3; the connection then stays open until ``until`` is set."""
    payload = _mp3_fixture()

    async def stream():
        if started is not None:
            started.set()
        yield {"type": "audio", "data": payload}
        while until is not None and not until.is_set():
            await asyncio.sleep(0.01)
    return stream


def breaks_after(seconds):
    """The connection drops once it has sent ``seconds`` of speech."""
    payload = _mp3_fixture(seconds)

    async def stream():
        yield {"type": "audio", "data": payload}
        raise asyncio.TimeoutError
    return stream


def rate_limited(retry_after):
    async def stream():
        raise WSServerHandshakeError(
            SimpleNamespace(real_url="https://example.invalid/tts"),
            (), status=429, headers={"Retry-After": retry_after},
        )
        yield  # Make this a stream even though it fails before audio.
    return stream


async def times_out():
    raise asyncio.TimeoutError
    yield


async def breaks_after_part_of_the_audio():
    payload = _mp3_fixture()
    yield {"type": "audio", "data": payload[: len(payload) * 3 // 4]}
    raise asyncio.TimeoutError


async def never_answers():
    await asyncio.Event().wait()
    yield


def edge_connections(*streams):
    """Edge plays ``streams`` in connection order; the last one also serves later connections."""
    remaining = list(streams)

    def connect(*_args):
        return SimpleNamespace(stream=remaining.pop(0) if len(remaining) > 1 else remaining[0])
    return patch("nova_tts.engines.edge.edge_tts.Communicate", side_effect=connect)


def queue_fragments(tts, *texts):
    for sequence, text in enumerate(texts):
        tts.put_msg_txt(text, {**FIRST_FRAGMENT, "fragment_sequence": sequence})


@contextmanager
def processing(tts):
    """Run the engine's own TTS loop for the duration of the block."""
    quit_event = Event()
    worker = Thread(target=tts.process_tts, args=(quit_event,))
    worker.start()
    try:
        yield worker
    finally:
        quit_event.set()
        worker.join(timeout=3)
    assert not worker.is_alive()


def eventually(condition, seconds):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)
    return condition()


class EdgeTTSStartupTests(unittest.TestCase):
    @staticmethod
    def _config(engine: str = "edgetts"):
        return SimpleNamespace(
            tts=TTSConfig(type=engine, ref_file="zh-TW-YunJheNeural", edge_connection_reuse=False)
        )

    @staticmethod
    def _tts():
        return InProcessTtsService(TtsEngineSettings())

    def test_edge_prewarm_finishes_before_readiness(self):
        called = Event()

        with patch(
            "nova_tts.engines.edge.prewarm_edge_tts",
            side_effect=lambda voice, **_kwargs: called.set() or True,
        ) as prewarm:
            worker = _start_edge_tts_prewarm(self._config(), self._tts())
            self.assertTrue(_await_edge_tts_prewarm(worker))

        self.assertTrue(called.is_set())
        prewarm.assert_called_once_with("zh-TW-YunJheNeural", decode_pcm=True, keep_connection=False,
                                        timeout_seconds=15.0)
        self.assertFalse(worker.is_alive())

    def test_non_edge_engine_does_not_start_edge_prewarm(self):
        with patch("nova_tts.engines.edge.prewarm_edge_tts") as prewarm:
            worker = _start_edge_tts_prewarm(self._config("googletts"), self._tts())
            _await_edge_tts_prewarm(worker)

        self.assertIsNone(worker)
        prewarm.assert_not_called()

    def test_startup_prewarm_recovers_from_a_temporary_failure(self):
        with patch("nova_tts.engines.edge.prewarm_edge_tts", side_effect=[False, True]) as prewarm, patch(
            "nova_core.server.app.EDGE_PREWARM_RETRY_SECONDS", 0,
        ):
            self.assertTrue(_await_edge_tts_prewarm(_start_edge_tts_prewarm(self._config(), self._tts())))
        self.assertEqual(prewarm.call_count, 2)

    def test_startup_prewarm_stops_after_three_failures(self):
        with patch("nova_tts.engines.edge.prewarm_edge_tts", return_value=False) as prewarm, patch(
            "nova_core.server.app.EDGE_PREWARM_RETRY_SECONDS", 0,
        ):
            self.assertFalse(_await_edge_tts_prewarm(_start_edge_tts_prewarm(self._config(), self._tts())))
        self.assertEqual(prewarm.call_count, 3)


class EdgeTTSTransportTests(unittest.IsolatedAsyncioTestCase):
    async def _capture_prewarm_url(self, endpoint):
        from edge_tts import communicate

        from nova_tts.engines.edge import _prewarm_edge_tts

        requests = []

        class ProbeComplete(Exception):
            pass

        class Session:
            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                pass

            def ws_connect(self, url, **_kwargs):
                requests.append(url)
                raise ProbeComplete

        with patch.object(communicate, "WSS_URL", endpoint), patch.object(
            communicate.aiohttp, "ClientSession", Session
        ):
            with self.assertRaises(ProbeComplete):
                await _prewarm_edge_tts("zh-TW-HsiaoChenNeural")
        return urlsplit(requests[0])

    async def test_prewarm_migrates_the_rejected_legacy_synthesis_endpoint(self):
        url = await self._capture_prewarm_url(
            "wss://speech.platform.bing.com/consumer/speech/synthesize/readaloud/edge/v1"
            "?TrustedClientToken=test-public-client-token"
        )
        self.assertEqual(url.netloc, "api.msedgeservices.com")
        self.assertEqual(url.path, "/tts/cognitiveservices/websocket/v1")
        query = parse_qs(url.query)
        self.assertEqual(query["Ocp-Apim-Subscription-Key"], ["test-public-client-token"])
        self.assertNotIn("TrustedClientToken", query)
        self.assertIn("Sec-MS-GEC", query)
        self.assertIn("ConnectionId", query)

    async def test_prewarm_preserves_an_upstream_replacement_endpoint(self):
        url = await self._capture_prewarm_url("wss://future.example/synthesize?key=test")
        self.assertEqual(url.netloc, "future.example")
        self.assertEqual(url.path, "/synthesize")


class EdgeTTSWorkerTests(unittest.TestCase):
    def test_prefetch_handoff_preserves_pcm_order_while_output_is_blocked(self):
        from nova_tts.engines.edge import _GatedFrameSink

        blocked, resume = Event(), Event()
        received = []

        class Parent:
            def put_audio_frame(self, samples, eventpoint):
                received.append((int(samples[0]), eventpoint["media_sequence"]))
                if eventpoint["media_sequence"] == 0:
                    blocked.set()
                    resume.wait(timeout=2)

        sink = _GatedFrameSink(Parent())
        for sequence in (0, 1):
            sink.emit(np.full(320, sequence), {"media_sequence": sequence})
        releasing = Thread(target=sink.release)
        releasing.start()
        try:
            self.assertTrue(blocked.wait(timeout=1))
            # The decoder continues while release waits on the bounded WebRTC
            # queue. New PCM must stay behind the already buffered samples.
            sink.emit(np.full(320, 2), {"media_sequence": 2, "fragment_end": True})
        finally:
            resume.set()
            releasing.join(timeout=2)

        self.assertFalse(releasing.is_alive())
        self.assertEqual(received, [(0, 0), (1, 1), (2, 2)])

    def test_cancelling_prefetch_handoff_discards_unsent_pcm(self):
        from nova_tts.engines.edge import _GatedFrameSink

        blocked, resume = Event(), Event()
        received = []

        class Parent:
            def put_audio_frame(self, _samples, eventpoint):
                received.append(eventpoint["media_sequence"])
                if eventpoint["media_sequence"] == 0:
                    blocked.set()
                    resume.wait(timeout=2)

        sink = _GatedFrameSink(Parent())
        for sequence in (0, 1):
            sink.emit(np.zeros(320), {"media_sequence": sequence})
        releasing = Thread(target=sink.release)
        releasing.start()
        try:
            self.assertTrue(blocked.wait(timeout=1))
            sink.cancel()
            sink.emit(np.zeros(320), {"media_sequence": 2})
        finally:
            resume.set()
            releasing.join(timeout=2)

        self.assertFalse(releasing.is_alive())
        self.assertEqual(received, [0])

    def test_rate_limit_wait_can_be_cancelled_without_another_request(self):
        waiting = Event()
        parent = Parent()
        tts = make_edge_tts(self, parent)
        wait_for_rate_limit = tts._wait_for_rate_limit

        async def observe_wait(max_wait_seconds):
            if tts._rate_limit_until > time.monotonic():
                waiting.set()
            return await wait_for_rate_limit(max_wait_seconds)

        worker = Thread(target=tts.txt_to_audio, args=(("取消等待。", FIRST_FRAGMENT),))
        # One second fits the real two-second retry wait of a turn, so this
        # exercises cancellation during cooldown, not exhaustion.
        with edge_connections(rate_limited("1")) as edge, patch.object(
                tts, '_wait_for_rate_limit', side_effect=observe_wait):
            worker.start()
            try:
                self.assertTrue(waiting.wait(timeout=1))
                tts.flush_talk()
                worker.join(timeout=0.5)
                self.assertFalse(worker.is_alive())
            finally:
                tts.flush_talk()
                worker.join(timeout=1)

        self.assertEqual(edge.call_count, 1)
        self.assertEqual(parent.failures, [])

    def test_rate_limit_does_not_exceed_the_retry_wait(self):
        parent = Parent()
        tts = make_edge_tts(self, parent)
        with edge_connections(rate_limited("5")) as edge:
            tts.txt_to_audio(("不得超出等待預算。", FIRST_FRAGMENT))

        self.assertEqual(edge.call_count, 1)
        self.assertEqual(parent.failures, [(FIRST_FRAGMENT, "tts_exhausted_before_audio")])

    def test_prefetched_first_reply_does_not_wait_past_its_retry_wait(self):
        parent = Parent()
        tts = make_edge_tts(self, parent)
        job = None
        try:
            with edge_connections(rate_limited("5")) as edge:
                job = tts._launch_stream(("第一輪回覆。", FIRST_FRAGMENT), gated=False)
                deadline = time.monotonic() + 0.3
                while time.monotonic() < deadline and not tts._finish_job(job):
                    pass
                self.assertEqual(parent.failures, [(FIRST_FRAGMENT, "tts_exhausted_before_audio")])
                self.assertEqual(edge.call_count, 1)
        finally:
            tts._cancel_job(job)

    def test_only_one_prefetch_talks_to_edge_and_all_fragments_play_in_order(self):
        release = Event()
        started = [Event() for _ in range(6)]
        parent = Parent()
        tts = make_edge_tts(self, parent)
        queue_fragments(tts, *"012345")
        with edge_connections(*(audio(started=event, until=release) for event in started)), processing(tts):
            self.assertTrue(started[0].wait(timeout=1))
            self.assertTrue(started[1].wait(timeout=1))
            self.assertFalse(started[2].wait(timeout=0.2))
            release.set()
            self.assertTrue(eventually(lambda: set(parent.sequences) == set(range(6)), 2))
            self.assertEqual(parent.sequences, sorted(parent.sequences))

    def test_each_rate_limited_prefetch_has_its_own_retry(self):
        # Two 429s in one reply used to share one retry, which ended the reply.
        parent = Parent()
        tts = make_edge_tts(self, parent)
        queue_fragments(tts, "第一段。", "第二段。", "第三段。")
        with edge_connections(audio(), rate_limited("0"), audio(), rate_limited("0"), audio()), patch(
                "nova_tts.engines.edge.EDGE_RATE_LIMIT_BACKOFF_SECONDS", 0.001), processing(tts):
            self.assertTrue(eventually(lambda: 2 in parent.sequences, 3))
        self.assertEqual(parent.failures, [])
        self.assertEqual(set(parent.sequences), {0, 1, 2})
        self.assertEqual(parent.sequences, sorted(parent.sequences))

    def test_persistent_worker_reuses_the_same_event_loop(self):
        tts = make_edge_tts(self, Parent())
        with edge_connections(audio()):
            tts.txt_to_audio(("第一段。", {}))
            loop = tts.worker_loop
            tts.txt_to_audio(("第二段。", {}))

        self.assertIsNotNone(loop)
        self.assertIs(tts.worker_loop, loop)
        self.assertTrue(loop.is_running())

    def test_all_queued_fragments_are_synthesized_before_first_finishes(self):
        first_hold, second_started, third_started = Event(), Event(), Event()
        parent = Parent()
        tts = make_edge_tts(self, parent)
        queue_fragments(tts, "第 1 段。", "第 2 段。", "第 3 段。")
        with edge_connections(audio(until=first_hold), audio(started=second_started),
                              audio(started=third_started)), processing(tts):
            self.assertTrue(parent.first_pcm.wait(timeout=1.5))
            self.assertTrue(second_started.wait(timeout=1.5))
            self.assertTrue(third_started.wait(timeout=1.5))
            self.assertEqual(set(parent.sequences), {0})
            first_hold.set()
            self.assertTrue(eventually(lambda: 2 in parent.sequences, 1.5))
            self.assertEqual(parent.sequences, sorted(parent.sequences))
            self.assertIn(1, parent.sequences)

    def test_mouth_backpressure_does_not_block_later_tts_network_requests(self):
        """Full LLM text must keep synthesizing while PCM waits for playback."""
        blocked, release, later_started = Event(), Event(), Event()
        stages = []

        class BlockedParent(Parent):
            def mark_stage_end(self, stage):
                stages.append(stage)

            def put_audio_frame(self, _frame, eventpoint):
                if eventpoint.get("fragment_sequence") == 0:
                    blocked.set()
                    release.wait(timeout=2)

        tts = make_edge_tts(self, BlockedParent())
        queue_fragments(tts, "聲音應該連續播放。", "聲音應該連續播放。")
        with edge_connections(audio(), audio(started=later_started)), processing(tts):
            try:
                self.assertTrue(blocked.wait(timeout=1))
                self.assertIn("tts_pcm_available", stages)
                self.assertNotIn("tts_first_pcm", stages)
                self.assertTrue(
                    later_started.wait(timeout=0.25),
                    "PCM backpressure blocked the shared TTS network loop",
                )
            finally:
                release.set()

    @pytest.mark.slow
    def test_flush_talk_drops_prefetched_fragment_audio(self):
        first_hold, second_started = Event(), Event()
        parent = Parent()
        tts = make_edge_tts(self, parent)
        queue_fragments(tts, "第一段。", "第二段。")
        with edge_connections(audio(until=first_hold), audio(started=second_started)), processing(tts) as worker:
            self.assertTrue(parent.first_pcm.wait(timeout=1.5))
            self.assertTrue(second_started.wait(timeout=1.5))
            tts.flush_talk()
            first_hold.set()
            worker.join(timeout=0.2)

        self.assertNotIn(1, parent.sequences)

    def test_in_flight_poll_timeout_is_not_a_synthesis_failure(self):
        first_hold = Event()
        parent = Parent()
        tts = make_edge_tts(self, parent)
        queue_fragments(tts, "第一段。")
        with edge_connections(audio(until=first_hold)), processing(tts):
            self.assertTrue(parent.first_pcm.wait(timeout=1.5))
            time.sleep(0.2)
            self.assertEqual(parent.failures, [])
            first_hold.set()

        self.assertEqual(parent.failures, [])

    def test_worker_close_stops_the_background_loop(self):
        tts = make_edge_tts(self, Parent())
        tts._ensure_worker()
        loop = tts.worker_loop
        thread = tts._worker.thread
        self.assertTrue(loop.is_running())
        tts.close_worker()
        self.assertFalse(loop.is_running())
        self.assertFalse(thread.is_alive())

    def test_ready_next_fragment_is_enqueued_before_previous_playback_ends(self):
        parent = Parent()
        # PCM is queued, but playback has not caught up.
        parent.fragment_playback_ended = lambda _eventpoint: False
        tts = make_edge_tts(self, parent)
        queue_fragments(tts, "固定回答。", "固定回答。")

        def complete(sequence):
            return lambda: any(event["fragment_sequence"] == sequence and event.get("status") == "end"
                               for event in list(parent.frames))

        with edge_connections(audio()), processing(tts):
            self.assertTrue(eventually(complete(0), 1.5))
            self.assertTrue(eventually(complete(1), .8))
            self.assertEqual(parent.sequences, sorted(parent.sequences))

    def test_last_fragment_prefetch_releases_and_completes_promptly(self):
        first_hold = Event()
        payload = _mp3_fixture()

        async def long_audio():
            # Yield enough audio chunks so it exceeds MAX_PREFETCH_FRAMES (50 frames)
            # and enters wait_for_space() while first fragment is held.
            for _ in range(20):
                yield {"type": "audio", "data": payload}
                await asyncio.sleep(0.005)

        parent = Parent()
        tts = make_edge_tts(self, parent)
        queue_fragments(tts, "第一段。", "第二段（最後一片段）。")
        with edge_connections(audio(until=first_hold), long_audio), processing(tts):
            self.assertTrue(parent.first_pcm.wait(timeout=1.5))
            # Allow second fragment to buffer and block in wait_for_space
            time.sleep(0.15)
            # Release first fragment so second fragment is released as the last fragment
            first_hold.set()
            # Second fragment must complete promptly (< 2.0 seconds), NOT hang for 30s
            self.assertTrue(eventually(
                lambda: any(event["fragment_sequence"] == 1 and event.get("status") == "end"
                            for event in list(parent.frames)), 2.0))


class FakeEdge:
    """Hands out scripted connections in order and records how each ended."""

    def __init__(self, *behaviours):
        self.behaviours = list(behaviours)
        self.opened = 0
        self.closed = []
        self.payload = _mp3_fixture()

    def __call__(self, *_args):
        behaviour = self.behaviours[self.opened]
        index = self.opened
        self.opened += 1
        edge = self

        class Connection:
            async def stream(self):
                try:
                    if behaviour == "429":
                        raise _handshake_error(429)
                    yield {"type": "audio", "data": edge.payload}
                finally:
                    edge.closed.append(index)

        return Connection()


class EdgeResilienceTests(unittest.TestCase):
    def speak(self, edge):
        parent = Parent()
        tts = make_edge_tts(self, parent)
        with patch("nova_tts.engines.edge.edge_tts.Communicate", side_effect=edge), \
                patch("nova_tts.engines.edge.EDGE_RATE_LIMIT_BACKOFF_SECONDS", 0.001):
            tts.txt_to_audio(("測試首音。", {}))
        return parent

    def test_a_429_is_retried_after_the_shared_cooldown(self):
        edge = FakeEdge("429", "ok")
        parent = self.speak(edge)
        self.assertTrue(parent.frames)
        self.assertEqual(edge.opened, 2)
        self.assertEqual(edge.closed, [0, 1])

    def test_repeated_429_cannot_expand_the_retry_budget(self):
        edge = FakeEdge("429", "429", "ok")
        parent = self.speak(edge)
        self.assertFalse(parent.frames)
        self.assertEqual(edge.opened, 2)
        self.assertEqual(edge.closed, [0, 1])


class StreamingSilenceTrimmerTests(unittest.TestCase):
    def test_trims_synthesizer_padding_but_keeps_short_natural_pause(self):
        sample_rate = 16000
        stream = np.concatenate(
            [
                np.zeros(int(sample_rate * 0.10), dtype=np.float32),
                np.full(int(sample_rate * 0.50), 0.1, dtype=np.float32),
                np.zeros(int(sample_rate * 0.72), dtype=np.float32),
            ]
        )

        trimmed = self._trim_chunked(stream, sample_rate, (stream.size,))

        self.assertEqual(trimmed.shape[0], int(sample_rate * (0.04 + 0.50 + 0.12)))
        self.assertTrue(np.allclose(trimmed[: int(sample_rate * 0.04)], 0.0))
        self.assertTrue(np.allclose(trimmed[-int(sample_rate * 0.12) :], 0.0))

    def test_streaming_trim_matches_whole_clip_trim_across_partial_frames(self):
        sample_rate = 16000
        stream = np.concatenate(
            [
                np.zeros(1731, dtype=np.float32),
                np.full(8123, 0.1, dtype=np.float32),
                np.zeros(11957, dtype=np.float32),
            ]
        )

        self.assertTrue(
            np.array_equal(
                self._trim_chunked(stream, sample_rate, (137,)),
                self._trim_chunked(stream, sample_rate, (stream.size,)),
            )
        )

    @staticmethod
    def _trim_chunked(stream, sample_rate, sizes):
        from nova_tts.pcm_emitter import StreamingSilenceTrimmer

        trimmer = StreamingSilenceTrimmer(sample_rate)
        output = []
        offset = 0
        index = 0
        while offset < stream.size:
            size = sizes[index % len(sizes)]
            output.append(trimmer.feed(stream[offset : offset + size]))
            offset += size
            index += 1
        output.append(trimmer.finish())
        return np.concatenate(output)

    def test_preserves_low_energy_onset_before_confirmed_speech(self):
        sample_rate = 16000
        quiet_onset = np.full(int(sample_rate * 0.08), 5e-5, dtype=np.float32)
        voiced = np.full(int(sample_rate * 0.02), 0.1, dtype=np.float32)
        source = np.concatenate((quiet_onset, voiced))

        result = self._trim_chunked(source, sample_rate, (173, 1, 160, 320, 137))

        self.assertEqual(result.size, source.size)
        self.assertTrue(np.allclose(result[: quiet_onset.size], quiet_onset))
        self.assertTrue(np.allclose(result[quiet_onset.size :], voiced))

    def test_preserves_ramped_low_energy_onset(self):
        sample_rate = 16000
        ramp = np.linspace(2e-5, 8e-5, int(sample_rate * 0.08), dtype=np.float32)
        voiced = np.full(int(sample_rate * 0.02), 0.1, dtype=np.float32)
        source = np.concatenate((ramp, voiced))

        result = self._trim_chunked(source, sample_rate, (137, 160, 320))

        self.assertEqual(result.size, source.size)
        self.assertTrue(np.allclose(result[: ramp.size], ramp, atol=1e-8))

    def test_tiny_codec_residual_does_not_keep_long_padding(self):
        sample_rate = 16000
        residual = np.full(int(sample_rate * 0.10), 1e-6, dtype=np.float32)
        voiced = np.full(int(sample_rate * 0.20), 0.1, dtype=np.float32)
        source = np.concatenate((residual, voiced))

        result = self._trim_chunked(source, sample_rate, (160, 320))

        self.assertEqual(result.size, int(sample_rate * (0.04 + 0.20)))
        self.assertTrue(np.allclose(result[: int(sample_rate * 0.04)], 1e-6))
        self.assertTrue(np.allclose(result[int(sample_rate * 0.04) :], voiced))

    def test_chunk_boundaries_do_not_change_onset_preservation(self):
        sample_rate = 16000
        quiet_onset = np.full(int(sample_rate * 0.08), 5e-5, dtype=np.float32)
        voiced = np.full(int(sample_rate * 0.12), 0.1, dtype=np.float32)
        source = np.concatenate((quiet_onset, voiced))
        expected = self._trim_chunked(source, sample_rate, (source.size,))
        rng = np.random.default_rng(0)
        size_sets = (
            (1,),
            (137,),
            (160,),
            (320,),
            tuple(int(size) for size in rng.integers(1, 401, size=12)),
        )
        for sizes in size_sets:
            with self.subTest(sizes=sizes):
                result = self._trim_chunked(source, sample_rate, sizes)
                self.assertTrue(np.array_equal(result, expected))


class EdgeTTSStreamingTests(unittest.TestCase):
    def test_pcm_is_emitted_before_remote_stream_finishes(self):
        remote_release = Event()
        parent = Parent()
        tts = make_edge_tts(self, parent)
        worker = Thread(target=tts.txt_to_audio, args=(("測試即時播放。", {}),))
        with edge_connections(audio(until=remote_release)):
            worker.start()
            try:
                self.assertTrue(parent.first_pcm.wait(timeout=0.20))
                self.assertTrue(worker.is_alive())
            finally:
                remote_release.set()
                worker.join(timeout=1)

    def test_a_short_first_packet_waits_for_more_speech(self):
        # Playing it at once left a silence inside the sentence when Edge was slow.
        more, end = Event(), Event()

        async def slow():
            yield {"type": "audio", "data": _mp3_fixture(0.4)}
            while not more.is_set():
                await asyncio.sleep(0.01)
            yield {"type": "audio", "data": _mp3_fixture()}
            while not end.is_set():
                await asyncio.sleep(0.01)

        parent = Parent()
        tts = make_edge_tts(self, parent)
        worker = Thread(target=tts.txt_to_audio, args=(("測試慢速續包。", {}),))
        with edge_connections(slow):
            worker.start()
            try:
                self.assertFalse(parent.first_pcm.wait(timeout=0.2))
                more.set()
                self.assertTrue(parent.first_pcm.wait(timeout=1))
            finally:
                more.set()
                end.set()
                worker.join(timeout=1)

    def test_speech_shorter_than_the_start_buffer_plays_when_the_stream_ends(self):
        async def short():
            yield {"type": "audio", "data": _mp3_fixture(0.2)}

        parent = Parent()
        tts = make_edge_tts(self, parent)
        with edge_connections(short):
            tts.txt_to_audio(("好。", FIRST_FRAGMENT))
        self.assertEqual([event.get("status") for event in parent.frames if event.get("status")], ["start", "end"])

    def test_a_break_inside_the_start_buffer_restarts_the_fragment(self):
        parent = Parent()
        tts = make_edge_tts(self, parent)
        with edge_connections(breaks_after(0.4), audio()) as edge:
            tts.txt_to_audio(("測試重新合成。", FIRST_FRAGMENT))
        self.assertEqual(edge.call_count, 2)
        self.assertEqual(parent.failures, [])
        self.assertEqual([event["media_sequence"] for event in parent.frames], list(range(len(parent.frames))))

    def test_the_last_attempt_plays_the_speech_it_holds(self):
        parent = Parent()
        tts = make_edge_tts(self, parent)
        with edge_connections(breaks_after(0.4)) as edge:
            tts.txt_to_audio(("測試最後一次。", FIRST_FRAGMENT))
        self.assertEqual(edge.call_count, 2)
        self.assertTrue(parent.frames)
        self.assertEqual(parent.failures, [])

    def test_timeout_before_first_audio_retries_without_stale_data(self):
        parent = Parent()
        tts = make_edge_tts(self, parent)
        with edge_connections(times_out, audio()) as edge:
            tts.txt_to_audio(("測試逾時重試。", {}))

        self.assertEqual(edge.call_count, 2)
        self.assertEqual([event.get("status") for event in parent.frames].count("start"), 1)

    def test_terminal_timeout_before_audio_reports_fragment_failure(self):
        parent = Parent()
        metadata = {"turn_id": "turn-1", "generation": 3, "fragment_sequence": 4}
        tts = make_edge_tts(self, parent)
        with edge_connections(times_out):
            tts.txt_to_audio(("測試最終失敗。", metadata))

        self.assertEqual(parent.frames, [])
        self.assertEqual(parent.failures, [(metadata, "tts_exhausted_before_audio")])

    def test_timeout_after_partial_audio_does_not_sample_splice(self):
        parent = Parent()
        tts = make_edge_tts(self, parent)
        with edge_connections(breaks_after_part_of_the_audio, audio()) as edge:
            tts.txt_to_audio(("測試中斷不接續。", {}))

        self.assertEqual(edge.call_count, 1)
        self.assertTrue(parent.frames)
        self.assertGreater(tts.retry_after_pcm_count, 0)
        self.assertEqual(tts.retry_after_playback_commit_count, 0)

    def test_timeout_after_playback_commit_does_not_retry(self):
        parent = Parent()
        parent.fragment_playback_committed = lambda _eventpoint: True
        tts = make_edge_tts(self, parent)
        with edge_connections(breaks_after_part_of_the_audio) as edge:
            tts.txt_to_audio(("測試提交後不重試。", FIRST_FRAGMENT))

        self.assertEqual(edge.call_count, 1)
        self.assertTrue(parent.frames)
        self.assertEqual(tts.retry_after_playback_commit_count, 1)

    def test_turn_aware_frames_are_fenced_and_keep_20ms_media_sequences(self):
        from nova_tts.base import State
        from nova_tts.engines.edge import _EdgePCMEmitter

        frames = []
        owner = SimpleNamespace(
            state=State.RUNNING, sample_rate=16000, chunk=320,
            sink=SimpleNamespace(
                put_audio_frame=lambda frame, eventpoint: frames.append((frame, eventpoint)),
            ),
        )
        emitter = _EdgePCMEmitter(
            owner,
            "測試輪次音訊。",
            {"turn_id": "turn-1", "generation": 7, "fragment_sequence": 3},
            chunk_guard=lambda media_sequence: media_sequence < 2,
        )

        emitter.feed_mp3(_mp3_fixture())
        emitter.finish()

        self.assertTrue(emitter.cancelled)
        self.assertEqual(len(frames), 2)
        self.assertTrue(all(frame.shape == (320,) for frame, _ in frames))
        self.assertEqual([event["media_sequence"] for _, event in frames], [0, 1])
        self.assertTrue(
            all(
                event["turn_id"] == "turn-1"
                and event["generation"] == 7
                and event["fragment_sequence"] == 3
                for _, event in frames
            )
        )

    def _timeouts_of_attempts_that_never_answer(self, message):
        timeouts = []

        async def immediate_timeout(awaitable, *, timeout):
            timeouts.append(timeout)
            awaitable.close()
            raise asyncio.TimeoutError

        parent = Parent()
        tts = make_edge_tts(self, parent)
        with edge_connections(never_answers), patch(
                "nova_tts.engines.edge.asyncio.wait_for", new=immediate_timeout):
            tts.txt_to_audio(message)
        self.assertEqual(parent.frames, [], "timed out attempts must not emit audio")
        return timeouts

    def test_fragment_retry_uses_the_turn_wait(self):
        from nova_tts.engines.edge import (
            EDGE_INITIAL_STREAM_TIMEOUT_SECONDS,
            EDGE_TURN_RETRY_WAIT_SECONDS,
        )

        self.assertEqual(
            self._timeouts_of_attempts_that_never_answer(("測試重試預算。", FIRST_FRAGMENT)),
            [EDGE_INITIAL_STREAM_TIMEOUT_SECONDS, EDGE_TURN_RETRY_WAIT_SECONDS],
        )

    def test_default_retry_allows_a_slow_edge_first_byte(self):
        from nova_tts.engines.edge import (
            EDGE_INITIAL_STREAM_TIMEOUT_SECONDS,
            EDGE_RETRY_STREAM_TIMEOUT_SECONDS,
        )

        self.assertEqual(
            self._timeouts_of_attempts_that_never_answer(("測試慢速首包。", {})),
            [EDGE_INITIAL_STREAM_TIMEOUT_SECONDS, EDGE_RETRY_STREAM_TIMEOUT_SECONDS],
        )
        self.assertGreaterEqual(EDGE_RETRY_STREAM_TIMEOUT_SECONDS, 15.0)

    def test_first_attempt_switches_to_continuation_timeout_after_audio(self):
        from nova_tts.engines.edge import (
            EDGE_CONTINUATION_STREAM_TIMEOUT_SECONDS,
            EDGE_INITIAL_STREAM_TIMEOUT_SECONDS,
        )

        timeouts = []
        real_wait_for = asyncio.wait_for

        async def recording_wait_for(awaitable, *, timeout):
            timeouts.append(timeout)
            return await real_wait_for(awaitable, timeout=timeout)

        parent = Parent()
        tts = make_edge_tts(self, parent)
        with edge_connections(audio()), patch(
                "nova_tts.engines.edge.asyncio.wait_for", new=recording_wait_for):
            tts.txt_to_audio(("測試串流續包逾時。", {}))

        self.assertTrue(parent.frames)
        self.assertEqual(
            timeouts, [EDGE_INITIAL_STREAM_TIMEOUT_SECONDS, EDGE_CONTINUATION_STREAM_TIMEOUT_SECONDS])

    def test_edge_prewarm_stops_after_first_audio_packet(self):
        from nova_tts.engines.edge import prewarm_edge_tts

        calls = []

        async def warmup():
            calls.append("metadata")
            yield {"type": "WordBoundary", "text": "預熱"}
            calls.append("audio")
            yield {"type": "audio", "data": b"warm"}
            calls.append("too-far")
            yield {"type": "audio", "data": b"unused"}

        with edge_connections(warmup):
            ready = prewarm_edge_tts("zh-TW-YunJheNeural", timeout_seconds=0.5)

        self.assertTrue(ready)
        self.assertEqual(calls, ["metadata", "audio"])
