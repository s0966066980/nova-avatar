# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""What every synthesizer shares: the text queue and the thread that speaks from it.

An engine implements ``txt_to_audio``. It hands 20 ms PCM frames to the core's
audio sink and never to the avatar renderer directly (ADR 0027).
"""
from __future__ import annotations

import queue
import time
from enum import Enum
from threading import Event, Thread
from typing import TYPE_CHECKING, Any

from nova_contracts.tts import strip_visual_markup
from nova_core.utils.logging import logger

if TYPE_CHECKING:
    from nova_contracts.tts import AudioSink

SAMPLE_RATE = 16000
QUIT_POLL_SECONDS = 1.0
PLAYBACK_POLL_SECONDS = 0.01


class State(Enum):
    RUNNING = 0
    # Interrupted: what is being synthesized must not be heard any more.
    PAUSE = 1


class BaseTTS:
    """One channel's synthesizer; messages are ``(text, eventpoint)``."""

    def __init__(self, config: Any, sink: "AudioSink") -> None:
        self.config = config
        self.sink = sink
        self.fps = config.audio.fps
        self.sample_rate = SAMPLE_RATE
        self.chunk = SAMPLE_RATE // self.fps
        self.msgqueue: "queue.Queue[tuple[str, dict]]" = queue.Queue()
        self.state = State.RUNNING
        self._synthesis_active = Event()

    def txt_to_audio(self, msg: tuple[str, dict]) -> None:
        """Synthesize one message into ``sink``; engines implement it."""
        raise NotImplementedError

    def put_msg_txt(self, msg: str, datainfo: dict | None = None) -> None:
        """Queue a text to speak; one with nothing speakable is ignored."""
        text = strip_visual_markup(msg)
        if text:
            self.msgqueue.put((text, {} if datainfo is None else datainfo))

    def flush_talk(self) -> None:
        """Barge-in: forget the queued texts and stop the one being spoken."""
        with self.msgqueue.mutex:
            self.msgqueue.queue.clear()
        self.state = State.PAUSE

    def has_pending_work(self) -> bool:
        """Whether a text is queued or being synthesized."""
        return self._synthesis_active.is_set() or not self.msgqueue.empty()

    def render(self, quit_event) -> None:
        """Speak queued texts on a thread of their own until ``quit_event`` is set."""
        Thread(target=self.process_tts, args=(quit_event,)).start()

    def process_tts(self, quit_event) -> None:
        while not quit_event.is_set():
            try:
                message = self.msgqueue.get(timeout=QUIT_POLL_SECONDS)
            except queue.Empty:
                continue
            self.state = State.RUNNING
            self._synthesis_active.set()
            try:
                self.txt_to_audio(message)
                self._wait_for_fragment_playback_end(message[1])
            except Exception:
                logger.exception("TTS synthesis failed")
            finally:
                self._synthesis_active.clear()
        logger.info("TTS thread stopped")

    def _wait_for_fragment_playback_end(self, eventpoint: dict) -> None:
        """Hold the next fragment until this one has been heard."""
        ended = getattr(self.sink, "fragment_playback_ended", None)
        if ended is None or not eventpoint.get("turn_id"):
            return
        while self.state == State.RUNNING and not ended(eventpoint):
            time.sleep(PLAYBACK_POLL_SECONDS)

    def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
        """Tell the owning turn that this fragment will have no audio."""
        notify = getattr(self.sink, "notify_fragment_synthesis_failed", None)
        if notify is not None and eventpoint.get("turn_id"):
            notify(dict(eventpoint), str(reason))
