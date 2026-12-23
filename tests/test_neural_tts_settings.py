# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for MagpieTTS settings, locale overrides, preview, unload, and conversations."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import wave

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

from src.config import overrides
from src.config.schema import Config
from src.server import conversations
from src.server.runtime_settings import SettingsError, apply_tts_settings, speech_snapshot
from src.server.server import create_app
from src.server.state import state
from src.tts import google_auth


def _make_wav_bytes(duration_s: float = 0.5, sample_rate: int = 16000) -> bytes:
    n_samples = int(duration_s * sample_rate)
    t = np.linspace(0.0, duration_s, n_samples, endpoint=False, dtype=np.float32)
    pcm = np.clip(0.25 * np.sin(2.0 * np.pi * 440.0 * t) * 32767.0, -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def test_speech_snapshot_registers_magpietts_without_chatterbox_or_custom_voices() -> None:
    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.tts.locale_overrides = {"zh-TW": {"type": "magpietts"}}
    cfg.conversation.voice_zh_tw = "Aria"

    with patch.object(google_auth, "credentials_status", return_value={"ready": False}), patch(
        "src.tts.engines.magpie.resolve_magpietts_runtime", return_value=None
    ):
        snap = speech_snapshot(cfg)["tts"]

    engines = {item["id"]: item for item in snap["engines"]}
    assert set(engines) == {"edgetts", "googletts", "melotts", "magpietts"}
    assert "chatterbox" not in engines
    assert "custom_voices" not in snap
    assert engines["magpietts"]["available"] is False
    assert engines["magpietts"]["override_only"] is False
    assert snap["locale_overrides"] == {"zh-TW": {"type": "magpietts"}}
    assert snap["voice_zh_tw"] == "Aria"


def test_apply_tts_settings_rejects_removed_engines_and_unready_magpietts(tmp_path: Path) -> None:
    cfg = Config()
    for removed in ("bluemagpie", "chatterbox"):
        with pytest.raises(SettingsError) as exc_removed:
            apply_tts_settings(cfg, {"type": removed}, session_count=0)
        assert exc_removed.value.status == 400

    with patch("src.tts.engines.magpie.resolve_magpietts_runtime", return_value={"lib": tmp_path / "lib"}):
        for bad_overrides in (
            {"zh-TW": {"type": "bluemagpie", "variant": "v1"}},
            {"en-US": {"type": "chatterbox", "variant": "turbo"}},
            {"zh-TW": {"type": "magpietts", "variant": "v3"}},
        ):
            with pytest.raises(SettingsError) as exc_ov:
                apply_tts_settings(
                    cfg,
                    {"type": "edgetts", "locale_overrides": bad_overrides},
                    session_count=0,
                )
            assert exc_ov.value.status == 400

    with patch("src.tts.engines.magpie.resolve_magpietts_runtime", return_value=None):
        with pytest.raises(SettingsError) as exc_mg_missing:
            apply_tts_settings(
                cfg,
                {"type": "edgetts", "locale_overrides": {"zh-TW": {"type": "magpietts"}}},
                session_count=0,
            )
        assert exc_mg_missing.value.status == 400

    assert cfg.tts.type == "edgetts"
    assert cfg.tts.locale_overrides == {}


def test_preview_tts_supports_magpietts_override(tmp_path: Path) -> None:
    fake_wav = _make_wav_bytes()
    mg_calls: list[dict] = []

    cfg = Config()
    with patch("src.tts.engines.magpie.resolve_magpietts_runtime", return_value={"lib": tmp_path / "lib"}), patch(
        "src.tts.engines.magpie.synthesize_wav_bytes",
        side_effect=lambda text, **kw: mg_calls.append({"text": text, **kw}) or fake_wav,
    ):
        res_mg = apply_tts_settings(
            cfg,
            {
                "type": "edgetts",
                "locale_overrides": {"zh-TW": {"type": "magpietts"}},
                "preview_locale": "zh-TW",
                "ref_file": "Sofia",
                "preview_only": True,
            },
            session_count=0,
        )

    assert res_mg["preview_audio"].startswith("data:audio/wav;base64,")
    assert mg_calls[0]["locale"] == "zh-TW"
    assert mg_calls[0]["voice"] == "Sofia"
    assert cfg.tts.type == "edgetts"
    assert cfg.tts.locale_overrides == {}


def test_apply_tts_settings_persists_magpietts_and_unloads_when_deactivated(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")

    cfg = Config()
    with patch("src.tts.engines.magpie.resolve_magpietts_runtime", return_value={"lib": tmp_path / "lib"}), patch(
        "src.server.runtime_settings._preview_tts", return_value="data:audio/wav;base64,AA=="
    ), patch("src.tts.engines.magpie.unload_magpietts", return_value=True) as unload_mg:
        res1 = apply_tts_settings(
            cfg,
            {
                "type": "magpietts",
                "voice_zh_tw": "Sofia",
                "voice_en_us": "Aria",
                "voice_ja_jp": "Aria",
                "voice_ko_kr": "Aria",
            },
            session_count=0,
        )
        assert res1["type"] == "magpietts"
        assert cfg.conversation.voice_zh_tw == "Sofia"
        unload_mg.assert_not_called()

        apply_tts_settings(
            cfg,
            {
                "type": "edgetts",
                "locale_overrides": {},
                "voice_zh_tw": "zh-TW-HsiaoChenNeural",
                "voice_en_us": "en-US-JennyNeural",
                "voice_ja_jp": "ja-JP-NanamiNeural",
                "voice_ko_kr": "ko-KR-SunHiNeural",
            },
            session_count=0,
        )
        unload_mg.assert_called_once()


def test_conversations_and_http_routes_support_magpietts_without_custom_voice_routes(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")

    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.tts.locale_overrides = {"zh-TW": {"type": "magpietts"}}
    cfg.conversation.voice_zh_tw = "Sofia"

    defs = conversations.defaults(cfg)
    assert "custom_voices" not in defs
    assert defs["locale_overrides"] == {"zh-TW": {"type": "magpietts"}}
    assert defs["voice_zh_tw"] == "Sofia"

    routed_voices = conversations.voices_for_tts("edgetts", config=cfg)
    assert [v["id"] for v in routed_voices["zh-TW"]] == ["Aria", "Sofia", "Jason", "John", "Leo"]
    assert any(v["id"] == "ja-JP-NanamiNeural" for v in routed_voices["ja-JP"])

    validated = conversations.validate(
        {"locale": "zh-TW", "voice_zh_tw": "Sofia"},
        defs,
        config=cfg,
    )
    assert validated["voice_zh_tw"] == "Sofia"

    with patch("src.tts.engines.magpie.resolve_magpietts_runtime", return_value=None):
        with pytest.raises(RuntimeError, match="voice_unavailable"):
            asyncio.run(conversations.warm_voice(cfg, {"locale": "zh-TW", "voice_zh_tw": "Sofia"}))

    with patch("src.tts.engines.magpie.resolve_magpietts_runtime", return_value={"lib": tmp_path / "lib"}), patch(
        "src.tts.engines.magpie.MagpieTTS.prewarm", return_value=True
    ) as mg_prewarm:
        asyncio.run(conversations.warm_voice(cfg, {"locale": "zh-TW", "voice_zh_tw": "Sofia"}))
        mg_prewarm.assert_called_once_with(locale="zh-TW", voice="Sofia")

    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "voice_sessions", {}, raising=False)

    async def run_http() -> None:
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            with patch("src.tts.engines.magpie.resolve_magpietts_runtime", return_value={"lib": tmp_path / "lib"}), patch(
                "src.server.runtime_settings._preview_tts", return_value="data:audio/wav;base64,AA=="
            ):
                resp_get = await client.get("/api/speech")
                assert resp_get.status == 200
                tts_data = (await resp_get.json())["data"]["tts"]
                assert "custom_voices" not in tts_data

                resp_voices = await client.get("/api/settings/tts/voices")
                assert resp_voices.status == 404

                bad_resp = await client.post("/api/speech/tts", json={"type": "chatterbox"})
                assert bad_resp.status == 400

                ok_resp = await client.post(
                    "/api/speech/tts",
                    json={
                        "type": "magpietts",
                        "voice_zh_tw": "Sofia",
                    },
                )
                assert ok_resp.status == 200
                assert (await ok_resp.json())["data"]["type"] == "magpietts"

    asyncio.run(run_http())
