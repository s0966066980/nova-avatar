# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Pronunciation rules through the console's API, the saved overrides and the captions."""
from __future__ import annotations

import asyncio
from unittest.mock import Mock

import pytest

from access_helpers import access_client, same_origin
from nova_core.config import overrides
from nova_core.config.loader import load_config
from nova_core.config.schema import Config
from nova_core.server.speaking_avatar import SpeakingAvatar
from nova_core.server.state import state

pytestmark = pytest.mark.runtime

RULES = [{"source": "主播", "spoken": "主擘"}]


def test_rules_are_saved_applied_at_once_and_loaded_at_the_next_start(tmp_path, monkeypatch):
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")
    config, tts = Config(), Mock()
    monkeypatch.setattr(state, "config", config)
    monkeypatch.setattr(state, "tts", tts)

    async def run():
        async with access_client() as client:
            put = lambda body: client.put("/api/speech/pronunciations", headers=same_origin(client), json=body)
            saved = await put({"pronunciations": RULES})
            assert (saved.status, (await saved.json())["data"]) == (200, {"pronunciations": RULES})
            for body in ({}, [], {"pronunciations": [{"source": "a\ud800", "spoken": "b"}]}, {"pronunciations": [{"source": "主播", "spoken": "主播"}]}):
                assert (await put(body)).status == 400

    asyncio.run(run())

    assert config.pronunciations == RULES
    tts.apply_engine.assert_called_once()
    assert tts.apply_engine.call_args.args[0].pronunciations[0].spoken == "主擘"
    empty = tmp_path / "config.yaml"
    empty.write_text("{}")
    assert load_config(str(empty)).pronunciations == RULES


def test_a_failed_save_keeps_the_previous_rules(monkeypatch):
    config, tts = Config(), Mock()
    monkeypatch.setattr(state, "config", config)
    monkeypatch.setattr(state, "tts", tts)
    monkeypatch.setattr("nova_core.server.runtime_settings.shared.persist_runtime_overrides", Mock(side_effect=OSError))

    async def run():
        async with access_client() as client:
            response = await client.put("/api/speech/pronunciations", headers=same_origin(client),
                                        json={"pronunciations": RULES})
            assert response.status == 500

    asyncio.run(run())
    assert config.pronunciations == []
    tts.apply_engine.assert_not_called()


def test_a_word_preview_is_spoken_as_written(monkeypatch):
    tts = Mock()
    tts.synthesize.return_value = iter([b"\0\0" * 320])
    monkeypatch.setattr(state, "config", Config())
    monkeypatch.setattr(state, "tts", tts)
    voice = {"type": "edgetts", "ref_file": "zh-TW-HsiaoChenNeural"}

    async def run():
        async with access_client() as client:
            post = lambda body: client.post("/api/speech/preview", headers=same_origin(client), json=body)
            assert (await post({"tts": voice, "word": "主播"})).status == 200
            for word in ("", "，", 3, "主" * 51):
                assert (await post({"tts": voice, "word": word})).status == 400

    asyncio.run(run())
    tts.synthesize.assert_called_once()
    request = tts.synthesize.call_args.args[0]
    assert "主播" in request.fragment.text
    assert request.apply_pronunciations is False


def test_captions_keep_the_original_text():
    from nova_contracts.tts import PronunciationRule, TtsEngineSettings
    from nova_tts.adapter import InProcessTtsService

    engine = Mock()
    speech = InProcessTtsService(TtsEngineSettings(pronunciations=(PronunciationRule(**RULES[0]),)),
                                 create_engine=lambda *_: engine)
    avatar = SpeakingAvatar(Mock(config=Config()), speech=speech)
    captions = []
    avatar.configure_media_fence(
        media_guard=None, on_stale_drop=None,
        on_fragment_queued=lambda text, _event: captions.append(text))
    avatar.put_msg_txt("主播您好", {"turn_id": "t"})

    assert captions == ["主播您好"]
    assert engine.put_msg_txt.call_args.args[0] == "主擘您好"
