# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Pronunciation rules: matching, validation, and where the adapter applies them."""
from __future__ import annotations

import pytest

from nova_contracts.tts import PronunciationRule, SynthesisRequest, TtsEngineSettings, TtsVoice
from nova_tts.adapter import InProcessTtsService
from nova_tts.config_section import validate_pronunciations
from nova_tts.pronunciation import spoken_text
from test_tts_contract import FakeEngine, fragment

pytestmark = pytest.mark.speech

ZH = TtsVoice(engine="edgetts", voice="zh-TW-HsiaoChenNeural")


def rules(**pairs):
    return tuple(PronunciationRule(source=source, spoken=spoken) for source, spoken in pairs.items())


@pytest.mark.parametrize("text, pairs, expected", [
    ("主播請連署，主播。", {"主播": "主擘", "連署": "連樹"}, "主擘請連樹，主擘。"),
    # The longest rule wins, even when a shorter one starts earlier.
    ("重慶市", {"重慶": "蟲慶", "重慶市": "蟲慶是"}, "蟲慶是"),
    ("甲乙丙丁", {"甲乙": "一", "乙丙丁": "二"}, "甲二"),
    # A replacement is not replaced again.
    ("甲乙", {"甲": "乙", "乙": "甲"}, "乙甲"),
    # English: any case, whole words only, next to Chinese or not.
    ("用ai介紹 MAIN AI2 Ai", {"AI": "欸愛"}, "用欸愛介紹 MAIN AI2 欸愛"),
    # Rules are literal, on both sides.
    ("C++ 與 Cxx", {"C++": r"C\1加加"}, r"C\1加加 與 Cxx"),
])
def test_rules_rewrite_the_spoken_text(text, pairs, expected):
    assert spoken_text(text, rules(**pairs), ZH) == expected


@pytest.mark.parametrize("engine, voice, spoken", [
    ("googletts", "cmn-TW-Wavenet-A", "諾瓦"), ("edgetts", "en-US-GuyNeural", "Nova"),
    ("googletts", "en-US-Neural2-C", "Nova"),
])
def test_only_chinese_voices_use_the_rules(engine, voice, spoken):
    assert spoken_text("Nova", rules(Nova="諾瓦"), TtsVoice(engine=engine, voice=voice)) == spoken


def test_validation_trims_rules_and_refuses_unusable_ones():
    assert validate_pronunciations([{"source": " 主播 ", "spoken": "主擘"}]) == [{"source": "主播", "spoken": "主擘"}]
    for bad, message in [
        (None, "格式"), ([{"source": "主播"}], "格式"), ([{"source": "主播", "spoken": 1}], "格式"),
        ([{"source": "a\ud800", "spoken": "b"}], "格式"), ([{"source": "a", "spoken": "b\udfff"}], "格式"),
        ([{"source": " ", "spoken": "主擘"}], "可唸"), ([{"source": "主播", "spoken": "**"}], "可唸"),
        ([{"source": "主播", "spoken": "主播"}], "相同"),
        ([{"source": "AI", "spoken": "欸"}, {"source": "ai", "spoken": "愛"}], "重複"),
        ([{"source": "主" * 51, "spoken": "主擘"}], "50"),
        ([{"source": f"詞{n}", "spoken": "詞"} for n in range(201)], "200"),
    ]:
        with pytest.raises(ValueError, match=message):
            validate_pronunciations(bad)


def test_a_turn_keeps_its_rules_and_the_next_turn_uses_the_saved_ones():
    engines = []

    def create(_engine, config, sink):
        engines.append(FakeEngine(config, sink))
        return engines[-1]

    tts = InProcessTtsService(TtsEngineSettings(), create_engine=create)
    channel = tts.open_channel(ZH, object())
    channel.speak("主播一", {"turn_id": "a"})
    tts.apply_engine(TtsEngineSettings(pronunciations=rules(主播="主擘")))
    channel.speak("主播二", {"turn_id": "a"})
    channel.speak("主播三", {"turn_id": "b"})

    assert [text for text, _ in engines[0].queued] == ["主播一", "主播二", "主擘三"]


def test_synthesis_uses_the_rules_unless_asked_for_the_text_as_written():
    spoken = []

    class Recorder(FakeEngine):
        def txt_to_audio(self, msg):
            spoken.append(msg[0])
            super().txt_to_audio(msg)

    tts = InProcessTtsService(TtsEngineSettings(pronunciations=rules(主播="主擘")),
                              create_engine=lambda _engine, config, sink: Recorder(config, sink))
    list(tts.synthesize(SynthesisRequest(fragment=fragment("主播"), voice=ZH)))
    list(tts.synthesize(SynthesisRequest(fragment=fragment("主播"), voice=ZH, apply_pronunciations=False)))

    assert spoken == ["主擘", "主播"]
