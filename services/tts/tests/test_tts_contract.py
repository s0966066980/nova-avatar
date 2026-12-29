# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The TTS layer's contract: its DTOs and the in-process adapter behind TtsService."""
from __future__ import annotations

import threading

import numpy as np
import pytest
from pydantic import ValidationError

from nova_contracts import CONTRACT_VERSION
from nova_contracts.tts import (
    FragmentEnvelope,
    PlayableFragment,
    SynthesisRequest,
    TtsEngineSettings,
    TtsError,
    TtsService,
    TtsVoice,
    strip_visual_markup,
)

pytestmark = pytest.mark.speech

SETTINGS = TtsEngineSettings(frames_per_second=50)


class FakeEngine:
    """A TTS engine that turns each character into one 20 ms frame of 0.5."""

    def __init__(self, config, sink):
        self.config = config
        self.sink = sink
        self.queued = []
        self.flushed = 0
        self.rendered = None

    def txt_to_audio(self, msg):
        text, eventpoint = msg
        if text == "fail":
            raise RuntimeError("no connection")
        for _ in text:
            self.sink.put_audio_frame(np.full(320, 0.5, dtype=np.float32), eventpoint)

    def put_msg_txt(self, text, eventpoint=None):
        self.queued.append((text, eventpoint))

    def flush_talk(self):
        self.flushed += 1

    def has_pending_work(self):
        return bool(self.queued)

    def render(self, quit_event):
        self.rendered = quit_event


def service(**kwargs):
    from nova_tts.adapter import InProcessTtsService

    created = []

    def create_engine(engine, config, sink):
        created.append(FakeEngine(config, sink))
        created[-1].engine_type = engine
        return created[-1]

    return InProcessTtsService(SETTINGS, create_engine=create_engine, **kwargs), created


def fragment(text="你好。"):
    return PlayableFragment(envelope=FragmentEnvelope(turn_id="t", generation=0, sequence=0),
                            text=text, estimated_seconds=0.5)


def test_a_voice_names_a_known_engine_and_nothing_else():
    assert TtsVoice(engine="edgetts", voice="my-voice").voice == "my-voice"
    with pytest.raises(ValidationError):
        TtsVoice(engine="xtts")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        TtsVoice(engine="edgetts", ref_path="/etc/passwd")  # type: ignore[call-arg]


def test_a_voice_speaking_rate_has_default_and_bounds():
    assert TtsVoice(engine="googletts").speaking_rate == 1.0
    assert TtsVoice(engine="googletts", speaking_rate=0.25).speaking_rate == 0.25
    assert TtsVoice(engine="googletts", speaking_rate=4.0).speaking_rate == 4.0
    with pytest.raises(ValidationError):
        TtsVoice(engine="googletts", speaking_rate=0.24)
    with pytest.raises(ValidationError):
        TtsVoice(engine="googletts", speaking_rate=4.01)


def test_engine_settings_refuse_impossible_values():
    with pytest.raises(ValidationError):
        TtsEngineSettings(frames_per_second=0)


def test_visual_markup_is_not_spoken():
    assert strip_visual_markup("**你好** 😀\n[官網](https://x.example)") == "你好，官網"
    assert strip_visual_markup("😀") == ""


def test_the_in_process_service_is_a_tts_service_reporting_the_contract_version():
    tts, _ = service()

    assert isinstance(tts, TtsService)
    health = tts.health()
    assert (health.contract_version, health.ready) == (CONTRACT_VERSION, True)


def test_synthesize_returns_the_fragment_as_16_bit_pcm():
    tts, created = service()

    pcm = b"".join(tts.synthesize(SynthesisRequest(fragment=fragment("你好"), voice=TtsVoice(engine="edgetts",
                                                                                              voice="zh-TW-HsiaoYuNeural"))))

    samples = np.frombuffer(pcm, dtype="<i2")
    assert samples.size == 2 * 320
    assert samples[0] == round(0.5 * 32767)
    engine = created[0]
    assert (engine.engine_type, engine.config.tts.ref_file, engine.config.audio.fps) == (
        "edgetts", "zh-TW-HsiaoYuNeural", 50)


def test_synthesize_stops_returning_audio_after_max_seconds():
    tts, _ = service()

    request = SynthesisRequest(fragment=fragment("一二三四五六"), voice=TtsVoice(engine="edgetts"),
                               max_seconds=0.04)
    pcm = b"".join(tts.synthesize(request))

    assert len(pcm) == 2 * 640


def test_a_failed_synthesis_is_a_tts_error():
    tts, _ = service()

    with pytest.raises(TtsError) as raised:
        b"".join(tts.synthesize(SynthesisRequest(fragment=fragment("fail"), voice=TtsVoice(engine="edgetts"))))
    assert "no connection" in raised.value.message


def test_a_speech_channel_feeds_the_sink_through_the_engine_and_switches_voice():
    tts, created = service()
    sink = object()
    voice = TtsVoice(engine="edgetts", voice="zh-TW-HsiaoChenNeural")

    channel = tts.open_channel(voice, sink)
    engine = created[0]
    channel.speak("你好", {"turn_id": "t"})
    quit_event = threading.Event()
    channel.run(quit_event)
    channel.flush()

    assert engine.sink is sink
    assert engine.queued == [("你好", {"turn_id": "t"})]
    assert channel.has_pending_work()
    assert engine.rendered is quit_event
    assert engine.flushed == 1
    assert channel.voice == voice

    channel.set_voice(TtsVoice(engine="edgetts", voice="zh-TW-YunJheNeural"))

    assert engine.config.tts.ref_file == "zh-TW-YunJheNeural"
    assert channel.voice.voice == "zh-TW-YunJheNeural"



def test_a_running_channel_uses_each_roles_engine_and_voice():
    tts, engines = service()
    first_voice = TtsVoice(engine="edgetts", voice="en-US-JennyNeural")
    other_voice = TtsVoice(engine="googletts", voice="en-US-Neural2-C")
    channel = tts.open_channel(first_voice, object())
    quit_event = threading.Event()
    channel.run(quit_event)
    channel.speak("Our specialist will help next.", {"turn_id": "announcement"})

    channel.set_voice(other_voice)
    channel.speak("Here is the answer.", {"turn_id": "answer"})

    assert [(engine.engine_type, engine.config.tts.ref_file, engine.queued) for engine in engines] == [
        ("edgetts", "en-US-JennyNeural", [("Our specialist will help next.", {"turn_id": "announcement"})]),
        ("googletts", "en-US-Neural2-C", [("Here is the answer.", {"turn_id": "answer"})]),
    ]
    assert engines[1].rendered is quit_event

    channel.set_voice(first_voice)
    channel.speak("I will help again.", {"turn_id": "return"})

    assert channel.voice == first_voice
    assert len(engines) == 2
    assert engines[0].queued[-1] == ("I will help again.", {"turn_id": "return"})
    assert engines[1].flushed == 1


@pytest.mark.parametrize("keep_source", [False, True])
def test_flush_can_cancel_old_audio_while_the_new_engine_starts(keep_source):
    from nova_tts.adapter import InProcessTtsService

    starting = threading.Event()
    release = threading.Event()
    flushed = threading.Event()

    class DelayedEngine(FakeEngine):
        def render(self, quit_event):
            starting.set()
            assert release.wait(3)
            super().render(quit_event)

    def factory(engine, config, sink):
        return (FakeEngine if engine == "googletts" else DelayedEngine)(config, sink)

    tts = InProcessTtsService(SETTINGS, create_engine=factory)
    source = TtsVoice(engine="googletts", voice="cmn-TW-Standard-A")
    target = TtsVoice(engine="edgetts", voice="zh-TW-HsiaoYuNeural")
    channel = tts.open_channel(source, object())
    channel.run(threading.Event())
    switch = threading.Thread(target=channel.set_voice, args=(target,))

    def flush():
        channel.flush()
        flushed.set()

    cancel = threading.Thread(target=flush)
    switch.start()
    try:
        assert starting.wait(2)
        cancel.start()
        assert flushed.wait(1)
        assert channel.voice == source
        if keep_source:
            channel.set_voice(source)
    finally:
        release.set()
        switch.join(3)
        if cancel.ident is not None:
            cancel.join(3)
    assert channel.voice == (source if keep_source else target)


def test_the_tts_openapi_posts_one_fragment_and_streams_pcm_back():
    from nova_contracts.http import openapi_document
    from nova_contracts.tts import HTTP_API

    document = openapi_document(HTTP_API)
    synthesize = document["paths"]["/synthesize"]["post"]

    assert synthesize["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/SynthesisRequest"}
    assert list(synthesize["responses"]["200"]["content"]) == ["audio/L16;rate=16000"]
    assert document["components"]["schemas"]["TtsVoice"]["properties"]["engine"]["enum"] == [
        "edgetts", "googletts", "magpietts", "fake"]


def test_preparing_an_edge_voice_warms_it_and_fails_when_edge_is_unreachable(monkeypatch):
    from nova_contracts.tts import VoicePreparation

    calls = []
    ready = [True, False]
    monkeypatch.setattr("nova_tts.engines.edge.prewarm_edge_tts",
                        lambda voice, **kwargs: calls.append((voice, kwargs)) or ready.pop(0))
    tts, _ = service()
    voice = TtsVoice(engine="edgetts", voice="zh-TW-HsiaoYuNeural", edge_connection_reuse=False)

    assert tts.prepare_voice(VoicePreparation(voice=voice, timeout_seconds=5)) == voice
    with pytest.raises(TtsError):
        tts.prepare_voice(VoicePreparation(voice=voice))
    assert calls[0] == ("zh-TW-HsiaoYuNeural",
                        {"decode_pcm": True, "keep_connection": False, "timeout_seconds": 5})
    assert calls[1][1]["timeout_seconds"] == 15.0


def test_closing_stops_edge_and_a_forced_close_stops_nothing(monkeypatch):
    stopped = []
    monkeypatch.setattr("nova_tts.engines.edge.shutdown_edge_tts", lambda: stopped.append("edge"))
    tts, _ = service()

    tts.close(force=True)
    assert stopped == []
    tts.close()
    assert stopped == ["edge"]
