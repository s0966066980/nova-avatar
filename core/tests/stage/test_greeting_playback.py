# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from types import SimpleNamespace

import pytest

from nova_core.greetings.content import GreetingError
from nova_core.server.greeting_playback import GreetingPlayback

pytestmark = pytest.mark.conversation


class Tts:
    def __init__(self):
        self.voice = "base"

    def set_voice(self, voice):
        self.voice = voice


def make(*, idle=True, speak=None):
    tts, calls = Tts(), []
    playback = GreetingPlayback(
        tts=lambda: tts,
        is_idle=lambda: idle,
        begin_turn=lambda: calls.append("begin") or "t1",
        speak=speak or (lambda text, turn_id: calls.append(("speak", text, turn_id))),
        cancel=lambda: calls.append("cancel"),
    )
    return playback, tts, calls


def test_start_records_text_and_speaks_in_the_new_turn():
    playback, _, calls = make()
    assert playback.start("你好") == "t1"
    assert (playback.text, playback.started) == ("你好", False)
    assert calls == ["begin", ("speak", "你好", "t1")]


def test_unspeakable_or_busy_start_changes_nothing():
    playback, _, calls = make()
    with pytest.raises(GreetingError):
        playback.start("")
    busy, _, busy_calls = make(idle=False)
    with pytest.raises(RuntimeError):
        busy.start("你好")
    assert calls == busy_calls == [] and busy.text == ""


def test_trial_voice_is_borrowed_then_restored(monkeypatch):
    playback, tts, _ = make()
    config = SimpleNamespace(tts=SimpleNamespace())
    monkeypatch.setattr(
        "nova_core.server.greeting_playback.tts_section",
        SimpleNamespace(voice=lambda section: "trial"),
    )
    playback.start("你好", playback_config=config)
    assert tts.voice == "trial"
    playback.restore_voice()
    assert tts.voice == "base" and playback.tts_voice is None


def test_failed_speak_cancels_and_reraises():
    def boom(*_):
        raise ValueError("x")
    playback, _, calls = make(speak=boom)
    with pytest.raises(ValueError):
        playback.start("你好")
    assert calls == ["begin", "cancel"]


def test_cancel_trial_cancels_the_task_once():
    playback, _, _ = make()
    task = SimpleNamespace(cancelled=0, cancel=lambda: setattr(task, "cancelled", task.cancelled + 1))
    playback.trial_preparation = task
    playback.cancel_trial()
    playback.cancel_trial()
    assert task.cancelled == 1 and playback.trial_preparation is None
