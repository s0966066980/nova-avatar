# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for Chatterbox & BlueMagpie-TTS settings, preview, unload, and conversations."""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

from src.config import overrides
from src.config.schema import Config
from src.server import conversations
from src.server.runtime_settings import SettingsError, apply_tts_settings, speech_snapshot
from src.server.server import create_app
from src.server.state import state
from src.tts import google_auth, voice_store


def _make_wav_bytes(duration_s: float = 4.0, sample_rate: int = 24000) -> bytes:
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


def test_speech_snapshot_registers_chatterbox_bluemagpie_and_custom_voices(
    tmp_path: Path, monkeypatch
) -> None:
    voices_dir = tmp_path / "voices"
    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else voices_dir)
    voice_store.save_voice("alice", _make_wav_bytes(), label="Alice", root=voices_dir)

    cfg = Config()
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }
    cfg.conversation.voice_zh_tw = "alice"

    with patch.object(google_auth, "credentials_status", return_value={"ready": False}), patch(
        "src.tts.engines.chatterbox.resolve_chatterbox_python", return_value=tmp_path / "cb-python"
    ), patch(
        "src.tts.engines.bluemagpie.resolve_bluemagpie_python", return_value=None
    ):
        snap = speech_snapshot(cfg)["tts"]

    engines = {item["id"]: item for item in snap["engines"]}
    assert {"edgetts", "googletts", "melotts", "chatterbox", "bluemagpie"} <= set(engines)
    assert engines["chatterbox"]["available"] is True
    assert engines["chatterbox"]["override_only"] is False
    assert engines["bluemagpie"]["available"] is False
    assert engines["bluemagpie"]["override_only"] is True
    assert engines["bluemagpie"]["locales"] == ["zh-TW"]

    assert snap["variant"] == "multilingual"
    assert snap["locale_overrides"] == {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }
    assert [v["voice_id"] for v in snap["custom_voices"]] == ["alice"]
    assert snap["voice_zh_tw"] == "alice"
    assert snap["voice_en_us"] == ""


def test_apply_tts_settings_rejects_invalid_main_engine_overrides_and_unready_workers(
    tmp_path: Path, monkeypatch
) -> None:
    voices_dir = tmp_path / "voices"
    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else voices_dir)

    cfg = Config()
    with pytest.raises(SettingsError) as exc_main_bm:
        apply_tts_settings(cfg, {"type": "bluemagpie"}, session_count=0)
    assert exc_main_bm.value.status == 400

    with pytest.raises(SettingsError) as exc_main_turbo:
        apply_tts_settings(cfg, {"type": "chatterbox", "variant": "turbo"}, session_count=0)
    assert exc_main_turbo.value.status == 400

    with patch("src.tts.engines.chatterbox.resolve_chatterbox_python", return_value=tmp_path / "cb"), patch(
        "src.tts.engines.bluemagpie.resolve_bluemagpie_python", return_value=tmp_path / "bm"
    ):
        for bad_overrides in (
            {"en-US": {"type": "bluemagpie", "variant": "v1"}},
            {"zh-TW": {"type": "chatterbox", "variant": "turbo"}},
            {"zh-TW": {"type": "bluemagpie", "variant": "v3"}},
        ):
            with pytest.raises(SettingsError) as exc_ov:
                apply_tts_settings(
                    cfg,
                    {"type": "edgetts", "locale_overrides": bad_overrides},
                    session_count=0,
                )
            assert exc_ov.value.status == 400

    # Missing worker python for main chatterbox must fail before preview/commit.
    with patch("src.tts.engines.chatterbox.resolve_chatterbox_python", return_value=None):
        with pytest.raises(SettingsError) as exc_cb_missing:
            apply_tts_settings(cfg, {"type": "chatterbox", "variant": "multilingual"}, session_count=0)
        assert exc_cb_missing.value.status == 400

    # Missing worker python for bluemagpie override must fail before preview/commit.
    with patch("src.tts.engines.bluemagpie.resolve_bluemagpie_python", return_value=None):
        with pytest.raises(SettingsError) as exc_bm_missing:
            apply_tts_settings(
                cfg,
                {
                    "type": "edgetts",
                    "locale_overrides": {"zh-TW": {"type": "bluemagpie", "variant": "v1"}},
                },
                session_count=0,
            )
        assert exc_bm_missing.value.status == 400

    # Reserved or unknown custom voice must fail cleanly.
    with patch("src.tts.engines.chatterbox.resolve_chatterbox_python", return_value=tmp_path / "cb"):
        with pytest.raises(SettingsError):
            apply_tts_settings(
                cfg,
                {"type": "chatterbox", "variant": "multilingual", "voice_zh_tw": "hung_yi_lee"},
                session_count=0,
            )
        with pytest.raises(SettingsError):
            apply_tts_settings(
                cfg,
                {"type": "chatterbox", "variant": "multilingual", "voice_zh_tw": "missing_voice"},
                session_count=0,
            )

    assert cfg.tts.type == "edgetts"
    assert cfg.tts.locale_overrides == {}


def test_preview_tts_supports_chatterbox_bluemagpie_and_custom_voices(
    tmp_path: Path, monkeypatch
) -> None:
    voices_dir = tmp_path / "voices"
    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else voices_dir)
    voice_store.save_voice("alice", _make_wav_bytes(), label="Alice", root=voices_dir)

    fake_wav = _make_wav_bytes(duration_s=0.5, sample_rate=16000)
    cb_calls: list[dict] = []
    bm_calls: list[dict] = []

    def _fake_cb_wav(text: str, **kwargs) -> bytes:
        cb_calls.append({"text": text, **kwargs})
        return fake_wav

    def _fake_bm_wav(text: str, **kwargs) -> bytes:
        bm_calls.append({"text": text, **kwargs})
        return fake_wav

    cfg = Config()
    with patch("src.tts.engines.chatterbox.resolve_chatterbox_python", return_value=tmp_path / "cb"), patch(
        "src.tts.engines.bluemagpie.resolve_bluemagpie_python", return_value=tmp_path / "bm"
    ), patch("src.tts.engines.chatterbox.synthesize_wav_bytes", side_effect=_fake_cb_wav), patch(
        "src.tts.engines.bluemagpie.synthesize_wav_bytes", side_effect=_fake_bm_wav
    ):
        res_cb = apply_tts_settings(
            cfg,
            {
                "type": "chatterbox",
                "variant": "multilingual",
                "preview_locale": "ja-JP",
                "ref_file": "alice",
                "preview_only": True,
            },
            session_count=0,
        )
        res_bm = apply_tts_settings(
            cfg,
            {
                "type": "edgetts",
                "locale_overrides": {"zh-TW": {"type": "bluemagpie", "variant": "v2"}},
                "preview_locale": "zh-TW",
                "ref_file": "alice",
                "preview_only": True,
            },
            session_count=0,
        )
        res_turbo = apply_tts_settings(
            cfg,
            {
                "type": "edgetts",
                "locale_overrides": {"en-US": {"type": "chatterbox", "variant": "turbo"}},
                "preview_locale": "en-US",
                "ref_file": "",
                "preview_only": True,
            },
            session_count=0,
        )

    assert res_cb["preview_audio"].startswith("data:audio/wav;base64,")
    assert res_bm["preview_audio"].startswith("data:audio/wav;base64,")
    assert res_turbo["preview_audio"].startswith("data:audio/wav;base64,")
    assert cb_calls[0]["variant"] == "multilingual"
    assert cb_calls[0]["locale"] == "ja-JP"
    assert cb_calls[0]["voice"] == "alice"
    assert bm_calls[0]["variant"] == "v2"
    assert bm_calls[0]["locale"] == "zh-TW"
    assert bm_calls[0]["voice"] == "alice"
    assert cb_calls[1]["variant"] == "turbo"
    assert cb_calls[1]["locale"] == "en-US"
    assert cb_calls[1]["voice"] == ""
    assert cfg.tts.type == "edgetts"
    assert cfg.tts.locale_overrides == {}


def test_apply_tts_settings_persists_variant_overrides_and_unloads_deactivated_neural_engines(
    tmp_path: Path, monkeypatch
) -> None:
    voices_dir = tmp_path / "voices"
    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else voices_dir)
    voice_store.save_voice("alice", _make_wav_bytes(), label="Alice", root=voices_dir)
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")

    cfg = Config()
    with patch("src.tts.engines.chatterbox.resolve_chatterbox_python", return_value=tmp_path / "cb"), patch(
        "src.tts.engines.bluemagpie.resolve_bluemagpie_python", return_value=tmp_path / "bm"
    ), patch(
        "src.server.runtime_settings._preview_tts", return_value="data:audio/wav;base64,AA=="
    ), patch(
        "src.tts.engines.chatterbox.unload_chatterbox_tts", return_value=True
    ) as unload_cb, patch(
        "src.tts.engines.bluemagpie.unload_bluemagpie_tts", return_value=True
    ) as unload_bm:
        # 1. Switch from edgetts -> chatterbox + bluemagpie override + turbo override
        res1 = apply_tts_settings(
            cfg,
            {
                "type": "chatterbox",
                "variant": "multilingual",
                "locale_overrides": {
                    "zh-TW": {"type": "bluemagpie", "variant": "v1"},
                    "en-US": {"type": "chatterbox", "variant": "turbo"},
                },
                "voice_zh_tw": "alice",
                "voice_en_us": "",
                "voice_ja_jp": "alice",
                "voice_ko_kr": "",
            },
            session_count=0,
        )
        assert res1["type"] == "chatterbox"
        assert res1["variant"] == "multilingual"
        assert res1["locale_overrides"] == {
            "zh-TW": {"type": "bluemagpie", "variant": "v1"},
            "en-US": {"type": "chatterbox", "variant": "turbo"},
        }
        assert cfg.tts.variant == "multilingual"
        assert cfg.conversation.voice_zh_tw == "alice"
        loaded = overrides.load_runtime_overrides()
        assert loaded["tts"]["variant"] == "multilingual"
        assert loaded["tts"]["locale_overrides"] == {
            "zh-TW": {"type": "bluemagpie", "variant": "v1"},
            "en-US": {"type": "chatterbox", "variant": "turbo"},
        }
        unload_cb.assert_not_called()
        unload_bm.assert_not_called()

        # 2. Switch to edgetts keeping chatterbox turbo override -> bluemagpie unloaded, chatterbox stays
        apply_tts_settings(
            cfg,
            {
                "type": "edgetts",
                "variant": "",
                "locale_overrides": {"en-US": {"type": "chatterbox", "variant": "turbo"}},
                "voice_zh_tw": "zh-TW-HsiaoChenNeural",
                "voice_en_us": "",
                "voice_ja_jp": "ja-JP-NanamiNeural",
                "voice_ko_kr": "ko-KR-SunHiNeural",
            },
            session_count=0,
        )
        unload_bm.assert_called_once()
        unload_cb.assert_not_called()
        unload_bm.reset_mock()

        # 3. Remove en-US override -> chatterbox unloaded, bluemagpie not called
        apply_tts_settings(
            cfg,
            {
                "type": "edgetts",
                "variant": "",
                "locale_overrides": {},
                "voice_zh_tw": "zh-TW-HsiaoChenNeural",
                "voice_en_us": "en-US-JennyNeural",
                "voice_ja_jp": "ja-JP-NanamiNeural",
                "voice_ko_kr": "ko-KR-SunHiNeural",
            },
            session_count=0,
        )
        unload_cb.assert_called_once()
        unload_bm.assert_not_called()


def test_conversations_and_http_routes_support_chatterbox_bluemagpie_overrides_and_custom_voices(
    tmp_path: Path, monkeypatch
) -> None:
    voices_dir = tmp_path / "voices"
    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else voices_dir)
    voice_store.save_voice("alice", _make_wav_bytes(), label="Alice", root=voices_dir)
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")

    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }
    cfg.conversation.voice_zh_tw = "alice"

    defs = conversations.defaults(cfg)
    assert defs["variant"] == ""
    assert defs["locale_overrides"] == {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }
    assert [v["voice_id"] for v in defs["custom_voices"]] == ["alice"]
    assert defs["voice_zh_tw"] == "alice"
    assert defs["voice_en_us"] == ""

    cb_voices = conversations.voices_for_tts("chatterbox")
    assert [v["id"] for v in cb_voices["zh-TW"]] == ["", "alice"]
    assert [v["id"] for v in cb_voices["ko-KR"]] == ["", "alice"]

    bm_voices = conversations.voices_for_tts("bluemagpie")
    assert [v["id"] for v in bm_voices["zh-TW"]] == ["", "alice"]
    assert bm_voices["en-US"] == []

    routed_voices = conversations.voices_for_tts("edgetts", config=cfg)
    assert [v["id"] for v in routed_voices["zh-TW"]] == ["", "alice"]
    assert [v["id"] for v in routed_voices["en-US"]] == ["", "alice"]
    assert any(v["id"] == "ja-JP-NanamiNeural" for v in routed_voices["ja-JP"])

    validated = conversations.validate(
        {"locale": "en-US", "voice_zh_tw": "alice", "voice_en_us": ""},
        defs,
        config=cfg,
    )
    assert validated["locale"] == "en-US"
    assert validated["voice_zh_tw"] == "alice"
    assert set(validated) == {
        "locale",
        "history_max_messages",
        "voice_zh_tw",
        "voice_en_us",
        "voice_ja_jp",
        "voice_ko_kr",
    }

    with pytest.raises(ValueError, match="聲音與語系不符"):
        conversations.validate({"voice_zh_tw": "nonexistent_voice"}, defs, config=cfg)

    avatar = SimpleNamespace(config=cfg)
    conversations.configure_avatar(avatar, validated)
    assert avatar.config.conversation.locale == "en-US"

    cb_cfg = Config()
    cb_cfg.tts.type = "chatterbox"
    cb_cfg.tts.variant = "multilingual"
    conversations.check_language_support(cb_cfg, "ja-JP")

    with patch("src.tts.engines.bluemagpie.resolve_bluemagpie_python", return_value=None):
        with pytest.raises(RuntimeError, match="voice_unavailable"):
            asyncio.run(conversations.warm_voice(cfg, {"locale": "zh-TW", "voice_zh_tw": "alice"}))

    with patch("src.tts.engines.chatterbox.resolve_chatterbox_python", return_value=tmp_path / "cb"), patch(
        "src.tts.engines.chatterbox.ChatterboxTTS.prewarm", return_value=True
    ) as cb_prewarm:
        asyncio.run(conversations.warm_voice(cfg, {"locale": "en-US", "voice_en_us": ""}))
        cb_prewarm.assert_called_once()

    monkeypatch.setattr(state, "config", cfg)
    monkeypatch.setattr(state, "avatar_streams", {}, raising=False)
    monkeypatch.setattr(state, "voice_sessions", {}, raising=False)

    async def run_http() -> None:
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            with patch("src.tts.engines.chatterbox.resolve_chatterbox_python", return_value=tmp_path / "cb"), patch(
                "src.tts.engines.bluemagpie.resolve_bluemagpie_python", return_value=tmp_path / "bm"
            ), patch("src.server.runtime_settings._preview_tts", return_value="data:audio/wav;base64,AA=="):
                resp_get = await client.get("/api/speech")
                assert resp_get.status == 200
                tts_data = (await resp_get.json())["data"]["tts"]
                assert [v["voice_id"] for v in tts_data["custom_voices"]] == ["alice"]

                bad_resp = await client.post("/api/speech/tts", json={"type": "bluemagpie"})
                assert bad_resp.status == 400

                ok_resp = await client.post(
                    "/api/speech/tts",
                    json={
                        "type": "chatterbox",
                        "variant": "multilingual",
                        "locale_overrides": {"zh-TW": {"type": "bluemagpie", "variant": "v2"}},
                        "voice_zh_tw": "alice",
                    },
                )
                assert ok_resp.status == 200
                ok_data = (await ok_resp.json())["data"]
                assert ok_data["type"] == "chatterbox"
                assert ok_data["variant"] == "multilingual"
                assert ok_data["locale_overrides"] == {"zh-TW": {"type": "bluemagpie", "variant": "v2"}}

    asyncio.run(run_http())


def test_apply_tts_settings_infers_preview_locale_for_override_and_warm_voice_passes_locale_and_explicit_empty_voice(
    tmp_path: Path, monkeypatch
) -> None:
    voices_dir = tmp_path / "voices"
    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else voices_dir)
    voice_store.save_voice("alice", _make_wav_bytes(), label="Alice", root=voices_dir)
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")

    fake_wav = _make_wav_bytes(duration_s=0.5, sample_rate=16000)

    # 1. Editing en-US override (chatterbox:turbo + custom voice) while conversation.locale == zh-TW
    #    must infer preview_locale == "en-US" across all engines (e.g. edgetts main).
    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.conversation.locale = "zh-TW"
    cfg.conversation.voice_zh_tw = "zh-TW-HsiaoChenNeural"
    cfg.conversation.voice_en_us = "en-US-JennyNeural"
    cfg.conversation.voice_ja_jp = "ja-JP-NanamiNeural"
    cfg.conversation.voice_ko_kr = "ko-KR-SunHiNeural"

    cb_preview_calls: list[dict] = []
    with patch("src.tts.engines.chatterbox.resolve_chatterbox_python", return_value=tmp_path / "cb"), patch(
        "src.tts.engines.chatterbox.synthesize_wav_bytes",
        side_effect=lambda text, **kw: cb_preview_calls.append({"text": text, **kw}) or fake_wav,
    ):
        res = apply_tts_settings(
            cfg,
            {
                "type": "edgetts",
                "locale_overrides": {"en-US": {"type": "chatterbox", "variant": "turbo"}},
                "voice_zh_tw": "zh-TW-HsiaoChenNeural",
                "voice_en_us": "alice",
                "voice_ja_jp": "ja-JP-NanamiNeural",
                "voice_ko_kr": "ko-KR-SunHiNeural",
            },
            session_count=0,
        )
    assert res["preview_audio"].startswith("data:audio/wav;base64,")
    assert len(cb_preview_calls) == 1
    assert cb_preview_calls[0]["locale"] == "en-US"
    assert cb_preview_calls[0]["variant"] == "turbo"
    assert cb_preview_calls[0]["voice"] == "alice"

    # 2. warm_voice switching from en-US to zh-TW passes locale="zh-TW" to BlueMagpieTTS.prewarm
    from src.tts.engines.bluemagpie import BlueMagpieTTS, synthesize_wav_bytes as bm_synth_wav
    from src.tts.engines.chatterbox import resolve_chatterbox_reference_wav, synthesize_wav_bytes as cb_synth_wav

    bm_cfg = Config()
    bm_cfg.tts.type = "edgetts"
    bm_cfg.tts.locale_overrides = {"zh-TW": {"type": "bluemagpie", "variant": "v1"}}
    bm_cfg.conversation.locale = "en-US"

    bm_worker_reqs: list[dict] = []

    class _FakeWorker:
        def request(self, payload: dict):
            bm_worker_reqs.append(dict(payload))
            pcm = np.full(2400, 0.2, dtype=np.float32).astype("<f4").tobytes()
            return {"ok": True, "sample_rate": 24000, "num_samples": 2400}, pcm

    bm_engine = BlueMagpieTTS(bm_cfg, None, worker=_FakeWorker())
    assert bm_engine.prewarm(voice="alice", variant="v1", locale="zh-TW") is True
    assert bm_worker_reqs[-1]["locale"] == "zh-TW"
    assert bm_worker_reqs[-1]["voice"] == "alice"

    with patch("src.tts.engines.bluemagpie.resolve_bluemagpie_python", return_value=tmp_path / "bm"), patch(
        "src.tts.engines.bluemagpie.BlueMagpieTTS.prewarm", return_value=True
    ) as bm_prewarm:
        asyncio.run(conversations.warm_voice(bm_cfg, {"locale": "zh-TW", "voice_zh_tw": "alice"}))
        bm_prewarm.assert_called_once_with(voice="alice", variant="v1", locale="zh-TW")

    # 3. Explicit voice="" uses default speaker (never falls back to config.tts.ref_file); voice=None uses config.
    ref_cfg = Config()
    ref_cfg.tts.type = "chatterbox"
    ref_cfg.tts.ref_file = "alice"
    ref_cfg.conversation.locale = "zh-TW"

    assert resolve_chatterbox_reference_wav(ref_cfg, locale="zh-TW", voice="") is None
    assert resolve_chatterbox_reference_wav(ref_cfg, locale="zh-TW", voice=None) == str(
        voices_dir / "alice" / "reference.wav"
    )

    cb_worker = _FakeWorker()
    cb_synth_wav("hello", config=ref_cfg, locale="en-US", voice="", worker=cb_worker)
    assert "reference_wav_path" not in bm_worker_reqs[-1]
    cb_synth_wav("hello", config=ref_cfg, locale="en-US", voice=None, worker=cb_worker)
    assert bm_worker_reqs[-1]["reference_wav_path"] == str(voices_dir / "alice" / "reference.wav")

    bm_synth_wav("你好", config=ref_cfg, locale="zh-TW", voice="", worker=cb_worker)
    assert bm_worker_reqs[-1]["voice"] == ""
    assert bm_worker_reqs[-1]["ref_wav"] is None
    bm_synth_wav("你好", config=ref_cfg, locale="zh-TW", voice=None, worker=cb_worker)
    assert bm_worker_reqs[-1]["voice"] == "alice"
    assert bm_worker_reqs[-1]["ref_wav"] == str(voices_dir / "alice" / "reference.wav")
