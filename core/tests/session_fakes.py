# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Voice-session fakes shared by the conversation tests: no real ASR, segmenter or avatar."""

from __future__ import annotations

from io import BytesIO
import json
from types import SimpleNamespace

from PIL import Image

from nova_contracts.stt import SttEngineSettings
from nova_contracts.tts import strip_visual_markup
from nova_core.server.voice_session import VoiceTurnSession
from nova_stt.adapter import InProcessSttService
from llm_fakes import FakeLlm


class FakeAvatar:
    """The session avatar for core tests: its own idle renderer, recording what the core sends.

    ``put_msg_txt`` mirrors ``SpeakingAvatar``: unspeakable text never becomes a
    fragment, and only a fragment of a turn is registered with the session
    (``on_fragment_queued``). The media-fence callbacks the session attaches stay
    readable (``media_guard``, ``on_fragment_queued``, ...) so a test can play the
    part of the TTS, which reports playback to them.
    """

    direct_audio_enabled = False
    asset_epoch = 0

    def __init__(self, config=None, sessionid=0):
        self.config, self.sessionid = config, sessionid
        self.renderer = self
        self.messages = []
        self.flush_count = 0
        self.media_guard = None
        self.on_stale_drop = None
        self.on_fragment_queued = None
        self.on_fragment_failed = None

    def is_speaking(self):
        return False

    def put_msg_txt(self, text, data=None):
        text = strip_visual_markup(text)
        if not text:
            return
        eventpoint = dict(data or {})
        self.messages.append((text, eventpoint))
        if self.on_fragment_queued is not None and eventpoint.get("turn_id"):
            self.on_fragment_queued(text, eventpoint)

    def flush_talk(self):
        # Like the real avatar: text queued for synthesis and not yet played is dropped.
        self.flush_count += 1
        self.messages.clear()

    def configure_media_fence(
        self,
        *,
        media_guard=None,
        on_stale_drop=None,
        on_fragment_queued=None,
        on_fragment_failed=None,
        **_unused,
    ):
        self.media_guard = media_guard
        self.on_stale_drop = on_stale_drop
        self.on_fragment_queued = on_fragment_queued
        self.on_fragment_failed = on_fragment_failed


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


def fake_stt(text: str = "你好"):
    """The real in-process STT service on the layer's ``fake`` engine: always hears ``text``."""
    return InProcessSttService(SttEngineSettings(engine="fake", model_size=text, device="cpu"))


def make_session(segment=None, *, stage=None, **options):
    """A voice session on fakes only: returns it, its avatar and the events it sends.

    ``segment`` is the utterance its microphone delivers, ``stage`` the
    configuration's stage section; ``options`` go to ``VoiceTurnSession``.
    """
    config = SimpleNamespace(
        asr=SimpleNamespace(type="whisper", model_size="base"),
        vad=SimpleNamespace(), reply_streaming=SimpleNamespace(),
        **({} if stage is None else {"stage": stage}),
    )
    avatar = FakeAvatar()
    session = VoiceTurnSession(7, config, avatar, llm=FakeLlm(), **options)
    session._segmenter = FakeSegmenter(segment)
    session._stt = fake_stt()
    events = []
    session.attach_event_sink(lambda raw: events.append(json.loads(raw)))
    return session, avatar, events


class FakePlayer:
    """What a ``PlayerStreamTrack`` reports to; a test overrides the report it listens for."""

    def _start(self, _track):
        pass

    def _stop(self, _track):
        pass

    def notify(self, _eventpoint):
        pass

    def notify_media_timing(self, _kind, _seconds, _eventpoint=None):
        pass

    def notify_audio_activity(self, _active, _peak=None):
        pass

    def notify_audio_frame(self, _eventpoint, _active):
        pass

    def notify_video_frame(self, _eventpoint):
        pass

    def notify_audio_pacing(self, **_report):
        pass


def picture():
    output = BytesIO()
    Image.new('RGB', (32, 32), 'white').save(output, format='PNG')
    return output.getvalue()
