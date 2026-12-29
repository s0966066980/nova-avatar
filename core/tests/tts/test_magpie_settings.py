# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Choosing MagpieTTS for a role: validation, loading before publishing, and switching languages."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest

from nova_contracts.locales import LOCALES
from nova_contracts.tts import TtsError
from nova_core.config.schema import Config
from nova_core.profiles.store import ProfileError, validate_profile
from nova_core.server.conversations import configure_avatar, validate, voices_for_tts, warm_voice
from nova_core.server.runtime_settings import SettingsError, speech_snapshot, validate_role_tts_settings
from nova_core.server.runtime_settings.speech import preview_profile_voice
from nova_tts import magpie_runtime
from nova_tts.config_section import TTSConfig, conversation_voices
from role_fakes import field  # noqa: F401
from tts_fakes import in_process_tts

pytestmark = pytest.mark.speech

VOICES = {item.tts_field: f"{code}-Magpie-Aria" for code, item in LOCALES.items()}


@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(magpie_runtime, "worker_arguments", lambda: [])


def role(field, **tts):  # noqa: F811
    library = deepcopy(field.library)
    library["composition"]["enabled"] = False
    library["profiles"][0]["tts"] = {"type": "magpietts", **tts}
    library["profiles"][0] = validate_profile(library["profiles"][0])
    return library


def test_a_profile_gets_the_default_voice_of_every_language(field):  # noqa: F811
    tts = role(field)["profiles"][0]["tts"]
    assert {key: tts[key] for key in VOICES} == VOICES
    assert role(field, voice_ja_jp="ja-JP-Magpie-Leo")["profiles"][0]["tts"]["voice_ja_jp"] == "ja-JP-Magpie-Leo"
    with pytest.raises(ProfileError, match="MagpieTTS"):
        role(field, voice_ja_jp="ja-JP-NanamiNeural")


def test_an_engine_that_is_not_installed_says_how_to_install_it(monkeypatch, tmp_path):
    monkeypatch.setattr(magpie_runtime, "worker_arguments", lambda: [tmp_path / "missing"])
    config = Config()
    engine = next(item for item in speech_snapshot(config, tts=in_process_tts())["tts"]["engines"]
                  if item["id"] == "magpietts")
    assert engine["available"] is False and "setup-magpie-tts.sh" in engine["message"]
    for refused in (lambda: validate_role_tts_settings(config, {"type": "magpietts", **VOICES}),
                    lambda: preview_profile_voice(config, {"type": "magpietts", "ref_file": "ko-KR-Magpie-Leo"},
                                                  tts=in_process_tts())):
        with pytest.raises(SettingsError, match="setup-magpie-tts.sh"):
            refused()


def test_a_role_needs_a_magpie_voice_for_every_language(installed):
    validate_role_tts_settings(Config(), {"type": "magpietts", **VOICES})
    with pytest.raises(SettingsError, match="韓語"):
        validate_role_tts_settings(Config(), {"type": "magpietts", **VOICES, "voice_ko_kr": "ko-KR-SunHiNeural"})


@pytest.mark.anyio
async def test_a_role_is_published_only_once_its_model_is_loaded(field, installed, monkeypatch):  # noqa: F811
    calls = []

    class Tts:
        ready = False

        def prepare_voice(self, request):
            calls.append(request.voice.voice)
            if not self.ready:
                raise TtsError("MagpieTTS 載入失敗：no GPU", status=503)
            return request.voice

    field.state.tts = Tts()
    field.state.tts_runtime = SimpleNamespace(keep_engines=calls.append)
    monkeypatch.setattr("nova_render.adapter.InProcessAvatarService.bootable",
                        lambda *_: SimpleNamespace(bootable=True, reason=""))
    library = role(field)

    with pytest.raises(ProfileError, match="no GPU"):
        await field.apply(library)
    assert calls == ["zh-TW-Magpie-Aria", {"edgetts"}], "the roles in service keep their engines"

    calls.clear()
    Tts.ready = True
    await field.apply(library)
    assert calls == ["zh-TW-Magpie-Aria", {"magpietts"}]
    assert field.state.config.conversation.voice_ko_kr == "ko-KR-Magpie-Aria"


@pytest.mark.anyio
async def test_a_conversation_speaks_the_chosen_language_with_its_magpie_voice():
    config = Config()
    config.tts = TTSConfig(type="magpietts", **VOICES)
    current = {"locale": "zh-TW", "history_max_messages": 20, **conversation_voices(config.tts)}
    prepared, spoken = [], []
    tts = SimpleNamespace(prepare_voice=lambda request: prepared.append(request.voice.voice))
    avatar = SimpleNamespace(config=config, tts=SimpleNamespace(set_voice=lambda voice: spoken.append(voice.voice)))

    values = validate({"locale": "ko-KR"}, current, "magpietts")
    await warm_voice(config, values, tts)
    configure_avatar(avatar, values)

    assert prepared == ["ko-KR-Magpie-Aria"]
    assert config.tts.ref_file == "ko-KR-Magpie-Aria"
    assert [voice["name"] for voice in voices_for_tts("magpietts")["ko-KR"]] == ["Aria", "Sofia", "Jason", "John", "Leo"]
    with pytest.raises(ValueError):
        validate({"voice_ko_kr": "ko-KR-SunHiNeural"}, current, "magpietts")
