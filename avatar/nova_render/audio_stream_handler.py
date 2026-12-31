# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""The reply PCM waiting for inference, padded with silence while nobody speaks."""
from __future__ import annotations

import queue
import time
from threading import Event
from typing import Any, Optional

import numpy as np

from nova_render.media_queue import SAMPLE_RATE, drain_media_queue

SPEECH, IDLE = 0, 1
# How long a batch waits for its first PCM frame before it is filled with silence.
FIRST_FRAME_WAIT_SECONDS = 0.01
QUEUE_RETRY_SECONDS = 0.01
# Audio kept queued whatever the A/V offset, so the track cannot starve between steps.
MIN_RUNWAY_FRAMES = 2


class BaseAudioStreamHandler:
    """Queues 20 ms frames as ``(samples, kind, event)`` and pairs them with features.

    An engine implements ``run_step``: read a batch, extract its features into
    ``feat_queue`` and pass the audio on. Everything runs on threads of this
    process, so the queues hand arrays over without copying them.
    """

    def __init__(self, config, parent: Any = None):
        self.config = config
        self.parent = parent
        self.fps = config.audio.fps
        self.sample_rate = SAMPLE_RATE
        self.chunk = SAMPLE_RATE // self.fps
        self.batch_size = config.model.batch_size
        # Context frames before and after a batch that the features look at.
        self.stride_left_size = config.audio.l
        self.stride_right_size = config.audio.r
        self.frames: list[np.ndarray] = []
        self.queue: queue.Queue = queue.Queue()
        self.output_queue: queue.Queue = queue.Queue()
        self.feat_queue: queue.Queue = queue.Queue(maxsize=2)
        # Set whenever reply PCM is queued, so an idle wait ends at once.
        self._audio_queued = Event()

    def run_step(self):
        """Process one batch; engines implement it."""
        raise NotImplementedError

    def flush_talk(self) -> None:
        for waiting in (self.queue, self.output_queue, self.feat_queue):
            drain_media_queue(waiting)
        self.frames.clear()

    def put_audio_frame(self, audio_chunk, datainfo: dict) -> bool:
        """Queue one frame, waiting for room only while its reply is still current."""
        while self._accepts_media(datainfo, "avatar_audio_enqueue"):
            try:
                self.queue.put_nowait((audio_chunk, datainfo))
            except queue.Full:
                # Not a blocking put: an interrupt frees the queue and ends this
                # reply at once, so its currency is checked again before every try.
                time.sleep(QUEUE_RETRY_SECONDS)
                continue
            self._audio_queued.set()
            return True
        return False

    def wait_for_audio(self, timeout: float) -> bool:
        """Idle-throttle wait that ends as soon as reply PCM is queued."""
        self._audio_queued.clear()
        return not self.queue.empty() or self._audio_queued.wait(timeout)

    def _accepts_media(self, eventpoint, stage: str) -> bool:
        """Ask the renderer whether the frame's reply is current; note it when not."""
        accepts = getattr(self.parent, "accepts_media", None)
        if accepts is None or not (isinstance(eventpoint, dict) and eventpoint.get("turn_id")):
            return True
        if accepts(eventpoint, stage):
            return True
        note = getattr(self.parent, "record_stale_drop", None)
        if note is not None:
            note(stage, "stale_generation")
        return False

    def _silence(self) -> np.ndarray:
        return np.zeros(self.chunk, dtype=np.float32)

    def _next_frame(self, wait: float) -> tuple[np.ndarray, int, Optional[dict]]:
        """The next current frame, or silence when none arrives within ``wait`` seconds."""
        while True:
            try:
                samples, eventpoint = self.queue.get(block=wait > 0, timeout=wait or None)
            except queue.Empty:
                return self._silence(), IDLE, None
            if self._accepts_media(eventpoint, "avatar_audio_consume"):
                return samples, SPEECH, eventpoint

    def get_audio_frames(self, count: int) -> list[tuple[np.ndarray, int, Optional[dict]]]:
        """One batch. Only its first frame may wait: a wait each would delay the start."""
        return [self._next_frame(0 if position else FIRST_FRAME_WAIT_SECONDS)
                for position in range(max(0, int(count)))]

    def av_offset_frames(self) -> int:
        """``av_offset_ms`` in audio frames, limited to what the context can give."""
        offset_ms = int(getattr(self.config.audio, "av_offset_ms", 0) or 0)
        frames = round(offset_ms * self.fps / 1000)
        # A positive offset uses up the right context. Taking all of it leaves
        # the audio track to starve, and a starved track stays late for good.
        latest = max(0, self.stride_right_size - MIN_RUNWAY_FRAMES)
        return max(-self.stride_left_size, min(frames, latest))
