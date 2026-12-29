# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""MagpieTTS's child process and engine, with a stand-in for the native library."""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from nova_contracts.tts import TtsEngineSettings, TtsError, TtsVoice, VoicePreparation
from nova_tts import magpie_runtime, magpie_worker
from nova_tts.adapter import InProcessTtsService
from nova_tts.engines.magpie import MagpieTTS, silence_tail
from nova_tts.magpie_runtime import MagpieRuntime, MagpieTtsError
from nova_tts.voice_catalog import MAGPIE_VOICES, magpie_speaker

pytestmark = pytest.mark.speech

# The real worker with its native synthesizer replaced: "die" ends the process,
# "refuse" fails, "long" speaks until it is cancelled.
CHILD = """
import importlib.util, os, sys, time
spec = importlib.util.spec_from_file_location("worker", sys.argv[1])
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)

class Synthesizer:
    def __init__(self, mode):
        if mode == "broken":
            raise RuntimeError("no GPU")

    def speak(self, language, voice, text, on_pcm):
        if text == "die":
            os._exit(1)
        if text == "refuse":
            raise RuntimeError("bad text")
        for _ in range(10_000 if text == "long" else 2):
            if not on_pcm(b"\\x00\\x40" * 160):
                return
            time.sleep(0.001)

worker._Synthesizer = Synthesizer
worker.main([sys.argv[2]])
"""


def child(mode="ok"):
    return subprocess.Popen([sys.executable, "-c", CHILD, magpie_worker.__file__, mode],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)


@pytest.fixture
def runtime():
    started = []

    def start():
        started.append(child())
        return started[-1]

    runtime = MagpieRuntime(start)
    runtime.started = started
    yield runtime
    runtime.keep(False)
    assert all(process.poll() is not None for process in started)


def say(runtime, text, **options):
    return runtime.synthesize(text, language="zh", voice="Aria", **options)


def wait_until(condition):
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_the_process_answers_several_requests(runtime):
    with runtime.in_use():
        assert np.array_equal(say(runtime, "你好"), np.full(320, 0.5, dtype=np.float32))
        assert say(runtime, "再見").size == 320
        assert len(runtime.started) == 1


def test_a_cancelled_request_stops_early_and_the_next_one_works(runtime):
    polls = iter([True] * 5)
    with runtime.in_use():
        assert say(runtime, "long", alive=lambda: next(polls, False)).size == 0
        assert say(runtime, "你好").size == 320
        assert len(runtime.started) == 1


def test_a_refused_text_fails_without_losing_the_process(runtime):
    with runtime.in_use():
        with pytest.raises(MagpieTtsError, match="bad text"):
            say(runtime, "refuse")
        assert say(runtime, "你好").size == 320
        assert len(runtime.started) == 1


def test_a_process_that_dies_fails_its_fragment_and_is_started_again(runtime):
    with runtime.in_use():
        with pytest.raises(MagpieTtsError, match="重新啟動"):
            say(runtime, "die")
        # Restarted without waiting for the next request.
        wait_until(lambda: len(runtime.started) == 2)
        assert say(runtime, "你好").size == 320
        assert len(runtime.started) == 2


def test_a_hung_process_is_killed(runtime, monkeypatch):
    monkeypatch.setattr(magpie_runtime, "REQUEST_TIMEOUT_SECONDS", 0.2)
    with runtime.in_use(), pytest.raises(MagpieTtsError):
        say(runtime, "long")


def test_the_process_runs_only_while_a_role_or_a_conversation_needs_it(runtime):
    runtime.keep(True)
    wait_until(lambda: runtime._process is not None)
    with runtime.in_use():
        runtime.keep(False)
        assert runtime.started[0].poll() is None, "a conversation still speaks with it"
    assert runtime.started[0].poll() is not None
    assert len(runtime.started) == 1


def test_a_model_that_cannot_load_says_why():
    runtime = MagpieRuntime(lambda: child("broken"))
    with pytest.raises(MagpieTtsError, match="no GPU"):
        runtime.ensure_ready()
    assert runtime._process is None


def test_preparing_a_voice_reports_a_missing_installation(monkeypatch, tmp_path):
    monkeypatch.setattr(magpie_runtime, "get_project_root", lambda: tmp_path)
    monkeypatch.setattr(magpie_runtime, "get_models_dir", lambda: tmp_path)
    with pytest.raises(TtsError, match="setup-magpie-tts.sh") as error:
        InProcessTtsService(TtsEngineSettings()).prepare_voice(
            VoicePreparation(voice=TtsVoice(engine="magpietts", voice="zh-TW-Magpie-Aria")))
    assert error.value.status == 503


def test_every_voice_names_its_language_and_speaker():
    assert magpie_speaker("ja-JP-Magpie-Leo") == ("ja", "Leo")
    assert {len(voices) for voices in MAGPIE_VOICES.values()} == {5}
    with pytest.raises(ValueError):
        magpie_speaker("ja-JP-NanamiNeural")


def test_a_speaker_is_chosen_by_the_checkpoint_s_own_number(tmp_path):
    (tmp_path / "x.speakers.json").write_text('{"Aria": 0, "Jason": 1, "John": 2, "Leo": 3, "Sofia": 4}')
    assert set(magpie_worker.speaker_numbers(str(tmp_path))) == {voice["name"] for voice in MAGPIE_VOICES["zh-TW"]}
    assert magpie_worker.speaker_numbers(str(tmp_path))["Sofia"] == 4


def test_the_noise_after_the_last_word_becomes_silence():
    speech, noise = np.full(1600, 0.2, dtype=np.float32), np.full(4800, 0.003, dtype=np.float32)
    result = silence_tail(np.concatenate((speech, noise)))
    assert np.array_equal(result[:1600], speech)
    assert result.size == 6400 and not result[1600 + 640:].any()
    assert not silence_tail(np.empty(0, dtype=np.float32)).size


def test_the_engine_spells_numbers_and_holds_the_process_for_its_conversation():
    requests, users = [], []

    class Runtime:
        def in_use(self):
            return MagpieRuntime.in_use(self)

        _demand, _users, _kept = threading.Lock(), 0, False

        def _release_if_unused(self):
            users.append(self._users)

        def synthesize(self, text, **options):
            requests.append((text, options["language"], options["voice"], self._users))
            return np.full(1600, 0.2, dtype=np.float32)

    frames = []
    sink = SimpleNamespace(put_audio_frame=lambda samples, event: frames.append(samples))
    config = SimpleNamespace(audio=SimpleNamespace(fps=50), tts=SimpleNamespace(ref_file="ko-KR-Magpie-John"))
    engine = MagpieTTS(config, sink, runtime=Runtime())
    quit_event = threading.Event()
    thread = threading.Thread(target=engine.process_tts, args=(quit_event,))
    thread.start()
    engine.put_msg_txt("3개", {})
    wait_until(lambda: frames)
    quit_event.set()
    thread.join(timeout=10)

    assert requests == [("세 개", "ko", "John", 1)]
    assert users == [0]
