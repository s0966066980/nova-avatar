# Derived from Kedreamix/Linly-Talker-Stream.
# Copyright [Linly-talker-stream@kedreamix].
# Licensed under the Apache License, Version 2.0.
#
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE for details.
# Originally based on LiveTalking (C) 2024 LiveTalking@lipku https://github.com/lipku/LiveTalking (Apache-2.0).

"""Hand media between the render threads and the WebRTC event loop."""
from __future__ import annotations

import asyncio
import queue
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Any

import numpy as np
from av import AudioFrame

from nova_core.utils.logging import logger

SAMPLE_RATE = 16000
# How often a blocked render thread looks at its quit event.
QUIT_POLL_SECONDS = 0.1


def to_pcm16(samples: Any) -> np.ndarray:
    """Float samples in [-1, 1] as the int16 PCM that WebRTC and recordings use."""
    return (np.asarray(samples, dtype=np.float32) * 32767).astype(np.int16)


def audio_frame(pcm: np.ndarray) -> AudioFrame:
    """One mono 16 kHz packet around int16 samples."""
    frame = AudioFrame(format="s16", layout="mono", samples=pcm.shape[0])
    frame.planes[0].update(pcm.tobytes())
    frame.sample_rate = SAMPLE_RATE
    return frame


def wait_media_coroutine(coroutine, loop, quit_event) -> bool:
    """Run ``coroutine`` on the media loop; False when it failed or the renderer must quit."""
    pending = asyncio.run_coroutine_threadsafe(coroutine, loop)
    while not quit_event.is_set():
        try:
            pending.result(timeout=QUIT_POLL_SECONDS)
        except FutureTimeoutError:
            continue
        except Exception as exc:
            logger.warning("media queue stopped: %s", exc)
            return False
        return True
    pending.cancel()
    return False


def enqueue_media_frame(track, frame, eventpoint, loop, quit_event) -> bool:
    """Queue one frame on ``track``, waiting for room there as long as it takes."""
    return wait_media_coroutine(track.enqueue(frame, eventpoint), loop, quit_event)


def put_until_quit(target, item, quit_event, poll: float = QUIT_POLL_SECONDS) -> bool:
    """Bounded put so a producer thread can stop once its consumer is gone."""
    while not quit_event.is_set():
        try:
            target.put(item, timeout=poll)
        except queue.Full:
            continue
        return True
    return False


def drain_media_queue(target: queue.Queue) -> None:
    """Empty a queue at once and let every blocked producer continue."""
    with target.mutex:
        target.queue.clear()
        target.not_full.notify_all()
