# Derived from Kedreamix/Linly-Talker-Stream.
# Copyright [Linly-talker-stream@kedreamix].
# Licensed under the Apache License, Version 2.0.
#
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE for details.
# Originally based on LiveTalking (C) 2024 LiveTalking@lipku https://github.com/lipku/LiveTalking (Apache-2.0).

"""Play a renderer's media on one peer's audio and video tracks.

The renderer runs on its own thread and queues frames on two tracks; aiortc
pulls them with ``recv``. Audio is the clock the visitor hears, so both tracks
share one wall-clock origin and only audio may move it. Every queued frame can
carry an event saying which reply it belongs to; ``media_guard`` decides, up to
the moment of release, whether that reply is still the current one.
"""
from __future__ import annotations

import asyncio
import fractions
import math
import threading
import time
from typing import Any, Callable, NamedTuple, Optional

import numpy as np
from aiortc import MediaStreamTrack
from av import AudioFrame

from nova_core.utils.logging import logger

AUDIO_PTIME = 0.020
VIDEO_PTIME = 0.040
SAMPLE_RATE = 16000
VIDEO_CLOCK_RATE = 90000
AUDIO_TIME_BASE = fractions.Fraction(1, SAMPLE_RATE)
VIDEO_TIME_BASE = fractions.Fraction(1, VIDEO_CLOCK_RATE)
# Video may skip late frames after this stall. Audio does not use this
# threshold to catch up: any overdue audio frame rebases the wall clock.
MAX_PACING_LAG = 0.100
# Ignore tiny clock noise so every frame does not rebase, but never large
# enough to swallow a full 20 ms audio packet.
AUDIO_PACING_JITTER = 0.002
MAX_MEDIA_BUFFER_SECONDS = 0.240
# Keep one paired video frame of idle runway. A larger runway makes the first
# spoken PCM packet wait behind silence; zero runway risks an audio underrun
# while the matching video frame is pasted back.
SPEECH_START_RUNWAY_SECONDS = VIDEO_PTIME
# Audio and video released this close together describe the same moment.
COINCIDENT_RELEASE_SECONDS = 0.05
DRIFT_LOG_SECONDS = 5.0
FPS_LOG_FRAMES = 100
# Upper bound for waiting on a renderer after its quit event is set. The wait
# runs off the event loop, so a slow or wedged renderer only delays cleanup.
RENDER_THREAD_JOIN_TIMEOUT = 5.0

# Renderer-only markers that idle frames carry; they do not make a frame part
# of a reply.
IDLE_MEDIA_MARKER_KEYS = frozenset({"avatar_epoch"})


def _is_reply_metadata(eventpoint: Any) -> bool:
    """Whether queued media carries reply metadata, not only idle markers."""
    if isinstance(eventpoint, dict):
        return not eventpoint.keys() <= IDLE_MEDIA_MARKER_KEYS
    return eventpoint is not None


# --------------------------------------------------------------------- pacing


class _MediaPacingClock:
    """The wall-clock origin one player's audio and video share."""

    def __init__(self) -> None:
        self._start: Optional[float] = None
        self.rebase_count = 0

    def ensure_started(self, now: float) -> None:
        if self._start is None:
            self._start = now

    @property
    def start(self) -> float:
        if self._start is None:
            raise RuntimeError("media pacing clock has not started")
        return self._start

    def rebase(self, lag: float) -> None:
        self._start = self.start + lag
        self.rebase_count += 1


class _Pacer:
    """Release one track's packets on time; ``pts`` is the last one's RTP timestamp."""

    kind: str
    packet_time: float
    clock_rate: int
    time_base: fractions.Fraction

    def __init__(self, clock: _MediaPacingClock) -> None:
        self.clock = clock
        self.started = False
        self.pts = 0
        self.packet_ticks = round(self.packet_time * self.clock_rate)
        self._released_at = 0.0

    def due(self, pts: int) -> float:
        return self.clock.start + pts / self.clock_rate

    @property
    def next_due(self) -> Optional[float]:
        return self.due(self.pts + self.packet_ticks) if self.started else None

    async def advance(self) -> int:
        """Wait until the next packet is due and return its timestamp."""
        now = time.monotonic()
        first = not self.started
        if first:
            self.clock.ensure_started(now)
            self.started = True
            logger.info("%s start:%f", self.kind, self.clock.start)
        else:
            self.pts += self.packet_ticks
            wait = self._release_time(now) - now
            if wait > 0:
                await asyncio.sleep(wait)
        released = time.monotonic()
        self._on_release(released, None if first else released - self._released_at)
        self._released_at = released
        return self.pts

    def _release_time(self, now: float) -> float:
        raise NotImplementedError

    def _on_release(self, now: float, interval: Optional[float]) -> None:
        """Note a release at ``now``, ``interval`` seconds after the previous one."""
        raise NotImplementedError


class _AudioPacer(_Pacer):
    """Never skips: late audio plays at once and moves the shared clock instead."""

    kind, packet_time, clock_rate, time_base = "audio", AUDIO_PTIME, SAMPLE_RATE, AUDIO_TIME_BASE

    def __init__(self, clock: _MediaPacingClock) -> None:
        super().__init__(clock)
        self.lag_seconds = 0.0
        self.min_interval_seconds: Optional[float] = None
        self.catch_up_burst_count = 0
        self._late = self._previous_late = False

    def _release_time(self, now: float) -> float:
        due = self.due(self.pts)
        self.lag_seconds = now - due
        self._late = self.lag_seconds > AUDIO_PACING_JITTER
        if not self._late:
            return due
        # The next frame is then due 20 ms after this one. Timestamps stay
        # monotonic; video must never do this.
        self.clock.rebase(self.lag_seconds)
        if self.lag_seconds > MAX_PACING_LAG:
            logger.warning("[AVSync] audio pacing stalled %.0fms; rebased audio clock", self.lag_seconds * 1000)
        return now

    def _on_release(self, now: float, interval: Optional[float]) -> None:
        if interval is not None:
            if self.min_interval_seconds is None or interval < self.min_interval_seconds:
                self.min_interval_seconds = interval
            if self._previous_late and interval < AUDIO_PACING_JITTER:
                self.catch_up_burst_count += 1
        self._previous_late = self._late

    def report(self) -> dict[str, Any]:
        return {
            "lag_seconds": self.lag_seconds,
            "rebase_count": self.clock.rebase_count,
            "min_release_interval_seconds": self.min_interval_seconds,
            "catch_up_burst_count": self.catch_up_burst_count,
        }


class _VideoPacer(_Pacer):
    """Follows the shared clock, skipping timestamps after a long stall."""

    kind, packet_time, clock_rate, time_base = "video", VIDEO_PTIME, VIDEO_CLOCK_RATE, VIDEO_TIME_BASE

    def _release_time(self, now: float) -> float:
        lag = now - self.due(self.pts)
        if lag > MAX_PACING_LAG:
            skipped = max(1, math.ceil(lag / self.packet_time))
            self.pts += skipped * self.packet_ticks
            logger.warning("[AVSync] video pacing stalled %.0fms; skipped %d late frames", lag * 1000, skipped)
        # Late frames released back to back look like a speed-up or a shake, so
        # pictures stay a full interval apart even while timestamps catch up.
        return max(self.due(self.pts), self._released_at + self.packet_time)

    def _on_release(self, now: float, interval: Optional[float]) -> None:
        # Keep real release jitter in the timestamp instead of letting it add
        # up against an ideal counter and skip RTP slots now and then.
        self.pts = max(self.pts, round((now - self.clock.start) * self.clock_rate))


# --------------------------------------------------------------------- tracks


def _silence_frame() -> AudioFrame:
    frame = AudioFrame(format="s16", layout="mono", samples=round(AUDIO_PTIME * SAMPLE_RATE))
    frame.planes[0].update(bytes(frame.planes[0].buffer_size))
    frame.sample_rate = SAMPLE_RATE
    return frame


def _peak(frame: Any) -> float:
    """The largest int16 magnitude in an audio frame."""
    samples = frame.to_ndarray()
    return float(max(int(samples.max()), -int(samples.min()))) if samples.size else 0.0


class PlayerStreamTrack(MediaStreamTrack):
    """One of the player's two tracks: a bounded queue released at a steady pace."""

    def __init__(self, player, kind, pacing_clock=None, media_guard=None, on_stale_drop=None):
        super().__init__()
        self.kind = kind
        self._player = player
        self._pacing_clock = pacing_clock or _MediaPacingClock()
        self._pacer = (_VideoPacer if kind == "video" else _AudioPacer)(self._pacing_clock)
        self._media_guard = media_guard
        self._on_stale_drop = on_stale_drop
        self._queue: asyncio.Queue = asyncio.Queue(
            maxsize=max(1, round(MAX_MEDIA_BUFFER_SECONDS / self._pacer.packet_time)))
        # Shown again when the renderer has no newer picture.
        self._last_video_item: Optional[tuple] = None
        self._drift_logged_at = 0.0
        self._fps_since: Optional[float] = None
        self._fps_frames = 0

    # Queue state.

    @property
    def queued_frames(self) -> int:
        return self._queue.qsize()

    @property
    def max_buffer_frames(self) -> int:
        return self._queue.maxsize

    @property
    def max_buffer_duration(self) -> float:
        return self.max_buffer_frames * self._pacer.packet_time

    @property
    def buffered_duration(self) -> float:
        return self.queued_frames * self._pacer.packet_time

    @property
    def catch_up_burst_count(self) -> int:
        return self._pacer.catch_up_burst_count

    # Which reply a frame belongs to.

    def _event_is_current(self, eventpoint, stage: str) -> bool:
        if self._media_guard is None or not isinstance(eventpoint, dict):
            return True
        if not eventpoint.get("turn_id") and "avatar_epoch" not in eventpoint:
            return True
        try:
            return bool(self._media_guard(eventpoint, stage))
        except Exception:
            logger.exception("media generation guard failed closed")
            return False

    def _record_stale_drop(self, reason: str = "stale_generation") -> None:
        if self._on_stale_drop is not None:
            self._on_stale_drop(f"webrtc_{self.kind}", reason)

    # In: the renderer's side.

    async def enqueue(self, frame, eventpoint=None) -> bool:
        """Queue a frame. Audio waits for room; video replaces the oldest picture."""
        if not self._event_is_current(eventpoint, f"webrtc_{self.kind}_enqueue"):
            self._record_stale_drop()
            return False
        if self.kind == "video" and self._queue.full():
            self._queue.get_nowait()
            self._record_stale_drop("late_video")
        await self._queue.put((frame, eventpoint))
        return True

    async def prepare_speech_start(self) -> None:
        if self._player is not None:
            await self._player.prepare_speech_start()

    def discard_stale_media(self) -> int:
        """Drop queued frames of cancelled replies, keeping the rest in order."""
        queued = [self._queue.get_nowait() for _ in range(self.queued_frames)]
        discarded = 0
        for item in queued:
            if self._event_is_current(item[1], f"webrtc_{self.kind}_interrupt_drain"):
                self._queue.put_nowait(item)
            else:
                discarded += 1
                self._record_stale_drop()
        if self._last_video_item is not None and not self._event_is_current(
                self._last_video_item[1], "webrtc_video_repeat"):
            self._last_video_item = None
        return discarded

    # Out: aiortc's side.

    async def next_timestamp(self) -> tuple[int, fractions.Fraction]:
        """Wait for the next packet's turn; its timestamp and time base."""
        if self.readyState != "live":
            raise RuntimeError(f"{self.kind} track has ended")
        pts = await self._pacer.advance()
        if self.kind == "audio" and self._player is not None:
            self._player.notify_audio_pacing(**self._pacer.report())
        return pts, self._pacer.time_base

    async def _dequeue(self, timeout: float) -> Optional[tuple]:
        """The next queued item, or None once ``timeout`` has passed."""
        if self.queued_frames:
            return self._queue.get_nowait()
        # Own the queue task explicitly: wait_for can lose a cancellation that
        # races with the queue completing on Python 3.10/3.11.
        pending = asyncio.create_task(self._queue.get())
        try:
            done, _ = await asyncio.wait({pending}, timeout=timeout)
            return pending.result() if done else None
        finally:
            if not pending.done():
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)

    async def _next_item(self) -> tuple:
        """What to play next: the queue, or a stand-in when the renderer is late."""
        if self.kind == "video":
            if self._last_video_item is None:
                return await self._queue.get()
            # An interrupt can drop the last picture during the wait.
            return (await self._dequeue(self._pacer.packet_time) or self._last_video_item
                    or await self._queue.get())
        # Opus encoding already used part of this packet's 20 ms. Silence keeps
        # the clock moving; queued speech is never dropped or reordered.
        due = self._pacer.next_due
        timeout = AUDIO_PTIME if due is None else max(0.0, due - time.monotonic())
        return await self._dequeue(timeout) or (_silence_frame(), None)

    def _still_current(self, item: tuple) -> bool:
        if self._event_is_current(item[1], f"webrtc_{self.kind}_commit"):
            return True
        self._record_stale_drop()
        if item is self._last_video_item:
            self._last_video_item = None
        return False

    async def recv(self):
        self._player._start(self)
        while True:
            item = await self._next_item()
            if not self._still_current(item):
                continue
            frame, eventpoint = item
            if frame is None:
                self.stop()
                raise RuntimeError(f"{self.kind} source has ended")
            frame.pts, frame.time_base = await self.next_timestamp()
            # Pacing waits, and an interrupt can arrive meanwhile.
            if self._still_current(item):
                break
        if self.kind == "video":
            self._last_video_item = item
        self._log_drift(frame.pts)
        if self._player is not None:
            self._report(frame, eventpoint)
        return frame

    def _report(self, frame, eventpoint) -> None:
        """Tell the player what was just released."""
        player = self._player
        if eventpoint:
            player.notify(eventpoint)
        player.notify_media_timing(self.kind, frame.pts / self._pacer.clock_rate, eventpoint)
        if self.kind == "video":
            player.notify_video_frame(eventpoint)
            self._log_fps()
            return
        peak = _peak(frame)
        player.notify_audio_frame(eventpoint, peak > 0)
        player.notify_audio_activity(peak > 0, peak)

    def _log_drift(self, pts: int) -> None:
        """Media time against the wall clock, now and then.

        A track starved by the renderer stops counting while the clock runs on,
        so the difference between the two tracks' drifts is the real A/V offset.
        """
        now = time.monotonic()
        if now - self._drift_logged_at < DRIFT_LOG_SECONDS:
            return
        self._drift_logged_at = now
        media = pts / self._pacer.clock_rate
        elapsed = now - self._pacing_clock.start
        logger.info("[AVSync] %-5s media=%8.3fs wall=%8.3fs drift=%+7.0fms qsize=%d",
                    self.kind, media, elapsed, (elapsed - media) * 1000, self.queued_frames)

    def _log_fps(self) -> None:
        now = time.monotonic()
        if self._fps_since is None:
            self._fps_since = now
            return
        self._fps_frames += 1
        if self._fps_frames == FPS_LOG_FRAMES:
            logger.info("[AVSync] video output fps:%.4f", self._fps_frames / max(now - self._fps_since, 1e-9))
            self._fps_since, self._fps_frames = now, 0

    def stop(self):
        super().stop()
        while not self._queue.empty():
            self._queue.get_nowait()
        self._last_video_item = None
        if self._player is not None:
            self._player._stop(self)
            self._player = None


# --------------------------------------------------------------------- player


_render_joins: set["asyncio.Task[None]"] = set()


def _join_render_thread(thread: threading.Thread) -> "Optional[asyncio.Task[None]]":
    """Join a stopped renderer without blocking the event loop."""
    timeout = RENDER_THREAD_JOIN_TIMEOUT

    def join() -> None:
        thread.join(timeout)
        if thread.is_alive():
            logger.warning("render thread %s still running %.1fs after stop; abandoning it", thread.name, timeout)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        join()
        return None
    task = loop.create_task(asyncio.to_thread(join))
    # The loop keeps only weak references to tasks.
    _render_joins.add(task)
    task.add_done_callback(_render_joins.discard)
    return task


class _Release(NamedTuple):
    """The last frame a track released."""

    media_seconds: float
    at: float
    key: Optional[tuple[str, int, int]]


def _media_event_key(eventpoint) -> Optional[tuple[str, int, int]]:
    """The identity a reply's audio and video frame share, never the event itself."""
    if not isinstance(eventpoint, dict) or not eventpoint.get("turn_id"):
        return None
    try:
        return str(eventpoint["turn_id"]), int(eventpoint["generation"]), int(eventpoint["media_sequence"])
    except (KeyError, TypeError, ValueError):
        return None


def _ignore(*_args: Any, **_kwargs: Any) -> None:
    """Stands in for a report nobody asked for."""


class HumanPlayer:
    """One peer's audio and video, rendered by ``avatar_stream`` on its own thread.

    The thread starts when aiortc first pulls a frame and stops with the last track.
    """

    def __init__(
        self,
        avatar_stream,
        *,
        on_audio_activity: Optional[Callable] = None,
        on_audio_frame: Optional[Callable] = None,
        on_video_frame: Optional[Callable] = None,
        on_media_timing: Optional[Callable] = None,
        on_audio_pacing: Optional[Callable] = None,
        media_guard: Optional[Callable] = None,
        on_stale_drop: Optional[Callable] = None,
    ):
        self._avatar_stream = avatar_stream
        self.notify_audio_activity = on_audio_activity or _ignore
        self.notify_audio_frame = on_audio_frame or _ignore
        self.notify_video_frame = on_video_frame or _ignore
        self.notify_audio_pacing = on_audio_pacing or _ignore
        self._on_media_timing = on_media_timing
        self._releases: dict[str, _Release] = {}

        clock = _MediaPacingClock()
        self.audio, self.video = (
            PlayerStreamTrack(self, kind=kind, pacing_clock=clock,
                              media_guard=media_guard, on_stale_drop=on_stale_drop)
            for kind in ("audio", "video"))
        self._playing: set[PlayerStreamTrack] = set()
        self._thread: Optional[threading.Thread] = None
        self._thread_quit = threading.Event()
        # Completes once the stopped renderer thread has exited (or was abandoned).
        self.render_stopped: "Optional[asyncio.Task[None]]" = None

    def notify(self, eventpoint) -> None:
        if self._avatar_stream is not None:
            self._avatar_stream.notify(eventpoint)

    def notify_media_timing(self, kind: str, media_seconds: float, eventpoint=None) -> None:
        """Report queued audio, and the A/V offset when both tracks played the same unit."""
        self._releases[kind] = _Release(media_seconds, time.monotonic(), _media_event_key(eventpoint))
        if self._on_media_timing is None:
            return
        audio, video = self._releases.get("audio"), self._releases.get("video")
        offset = None
        if (audio and video and audio.key is not None and audio.key == video.key
                and abs(audio.at - video.at) <= COINCIDENT_RELEASE_SECONDS):
            offset = round(video.media_seconds - audio.media_seconds, 6)
        self._on_media_timing(
            media_debt_seconds=round(self.audio.buffered_duration, 6), av_offset_seconds=offset)

    async def prepare_speech_start(self) -> None:
        """Drop idle media queued ahead of a new reply, always one picture with its two audio frames."""
        audio, video = self.audio, self.video
        trimmed = 0
        while min(audio.buffered_duration, video.buffered_duration) > SPEECH_START_RUNWAY_SECONDS:
            if any(_is_reply_metadata(event) for _frame, event in list(audio._queue._queue)[:2]):
                break
            for queued in (audio._queue, audio._queue, video._queue):
                queued.get_nowait()
            trimmed += 1
        logger.info("[AVSync] speech start trimmed %d paired idle frames; audio=%.0fms video=%.0fms",
                    trimmed, audio.buffered_duration * 1000, video.buffered_duration * 1000)

    def discard_stale_media(self) -> dict[str, int]:
        return {"audio": self.audio.discard_stale_media(), "video": self.video.discard_stale_media()}

    def _start(self, track: PlayerStreamTrack) -> None:
        self._playing.add(track)
        if self._thread is None:
            self._thread_quit = threading.Event()
            self._thread = threading.Thread(
                name="media-player", target=self._avatar_stream.render,
                args=(self._thread_quit, asyncio.get_running_loop(), self.audio, self.video))
            self._thread.start()

    def _stop(self, track: PlayerStreamTrack) -> None:
        self._playing.discard(track)
        if self._playing:
            return
        if self._thread is not None:
            thread, self._thread = self._thread, None
            self._thread_quit.set()
            self.render_stopped = _join_render_thread(thread)
        self._avatar_stream = None
