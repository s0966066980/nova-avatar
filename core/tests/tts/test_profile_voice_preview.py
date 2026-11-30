# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Profile-editor preview: synthesize a short sentence with a profile's unsaved voice."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from nova_core.config.schema import Config
from nova_core.server.access import ROUTE_ACCESS, Access
from nova_contracts.tts import TtsEngineSettings
from nova_core.server.state import state
from nova_tts.adapter import InProcessTtsService
from access_helpers import access_client, same_origin

pytestmark = pytest.mark.speech

PREVIEW = "/api/speech/preview"


@pytest.fixture
def server_config(monkeypatch):
    previous = state.config
    state.config = Config()
    monkeypatch.setattr(state, "avatar_streams", {})
    yield state.config
    state.config = previous


@pytest.fixture
def synthesis(monkeypatch, server_config):
    """The in-process TTS service with an engine that records what it was asked to say."""
    calls = []

    class Engine:
        def __init__(self, engine, config, sink):
            self.engine, self.config, self.sink = engine, config, sink

        def txt_to_audio(self, msg):
            calls.append({"engine": self.engine, "text": msg[0], "ref_file": self.config.tts.ref_file})
            self.sink.put_audio_frame(np.zeros(1600, dtype=np.float32), msg[1])

    monkeypatch.setattr(state, "tts", InProcessTtsService(TtsEngineSettings(), create_engine=Engine))
    return calls


def run(coroutine):
    return asyncio.run(coroutine)


def test_preview_route_is_admin_only():
    assert ROUTE_ACCESS[("POST", PREVIEW)] is Access.ADMIN


def test_edge_preview_speaks_with_the_chosen_voice_and_changes_nothing(server_config, synthesis):
    async def scenario():
        async with access_client() as client:
            response = await client.post(PREVIEW, headers=same_origin(client), json={"tts": {
                "type": "edgetts", "ref_file": "zh-TW-YunJheNeural"}})
            assert response.status == 200, await response.text()
            data = (await response.json())["data"]
            assert data["audio"].startswith("data:audio/wav;base64,")
        async with access_client(admin=False) as client:
            assert (await client.post(PREVIEW, headers=same_origin(client), json={"tts": {}})).status == 401
    run(scenario())
    assert [(c["engine"], c["ref_file"]) for c in synthesis] == [("edgetts", "zh-TW-YunJheNeural")]
    assert synthesis[0]["text"]
    # A preview never changes the applied default voice.
    assert server_config.tts.type == Config().tts.type


@pytest.mark.parametrize("tts,message", [
    ({"type": "edgetts", "ref_file": "/etc/passwd"}, "聲線"),
    ({"type": "edgetts", "ref_file": ""}, "聲線"),
    ({"type": "matcha", "ref_file": "../escape"}, "聲線模型"),
    ({"type": "xtts", "ref_file": ""}, "TTS"),
])
def test_preview_rejects_unusable_or_unsafe_voices(server_config, synthesis, tts, message):
    async def scenario():
        async with access_client() as client:
            response = await client.post(PREVIEW, headers=same_origin(client), json={"tts": tts})
            assert response.status == 400, await response.text()
            assert message in (await response.json())["msg"]
    run(scenario())
    assert synthesis == []
