# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for the canonical 4-locale registry and multilingual Edge/Google TTS."""

from __future__ import annotations

import asyncio
import base64
import io
import wave
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from src.config import overrides
from src.config.locale import (
    DEFAULT_LOCALE,
    SUPPORTED_LOCALES,
    get_locale_spec,
    is_supported_locale,
    normalize_locale,
    validate_locale,
)
from src.config.schema import Config
from src.server import conversations
from src.server.runtime_settings import apply_tts_settings, speech_snapshot
from src.tts import google_auth
from src.tts.engines.edge import _prewarm_edge_tts
from src.tts.engines.google import (
    DEFAULT_VOICE_JA_JP,
    DEFAULT_VOICE_KO_KR,
    STATIC_GOOGLE_VOICES,
    clear_google_voices_cache,
    list_google_voices,
)
from src.tts.factory import create_tts_engine


def test_locale_registry_exposes_four_locales_and_validates_inputs() -> None:
    assert SUPPORTED_LOCALES == ("zh-TW", "en-US", "ja-JP", "ko-KR")
    assert DEFAULT_LOCALE == "zh-TW"

    assert normalize_locale("ja_jp") == "ja-JP"
    assert normalize_locale(" KO-kr ") == "ko-KR"
    assert normalize_locale("fr-FR") == "zh-TW"
    assert is_supported_locale("ja-JP") is True
    assert is_supported_locale("fr-FR") is False
    assert validate_locale("ko-KR") == "ko-KR"
    with pytest.raises(ValueError, match="不支援的語系"):
        validate_locale("fr-FR")

    ja_spec = get_locale_spec("ja-JP")
    assert ja_spec.whisper_language == "ja"
    assert ja_spec.voice_field == "voice_ja_jp"
    assert ja_spec.google_prefix == "ja-JP-"
    assert ja_spec.default_edge_voice == "ja-JP-NanamiNeural"
    assert ja_spec.default_google_voice == "ja-JP-Standard-A"

    ko_spec = get_locale_spec("ko-KR")
    assert ko_spec.whisper_language == "ko"
    assert ko_spec.voice_field == "voice_ko_kr"
    assert ko_spec.google_prefix == "ko-KR-"
    assert ko_spec.default_edge_voice == "ko-KR-SunHiNeural"
    assert ko_spec.default_google_voice == "ko-KR-Standard-A"


def test_conversation_config_and_overrides_persist_all_four_voices(tmp_path, monkeypatch) -> None:
    overrides_path = tmp_path / "runtime_overrides.yaml"
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", overrides_path)

    cfg = Config()
    assert cfg.conversation.voice_ja_jp == "ja-JP-NanamiNeural"
    assert cfg.conversation.voice_ko_kr == "ko-KR-SunHiNeural"

    cfg.conversation.locale = "ja-JP"
    cfg.conversation.voice_ja_jp = "ja-JP-KeitaNeural"
    cfg.conversation.voice_ko_kr = "ko-KR-InJoonNeural"
    overrides.persist_runtime_overrides(cfg)

    loaded = overrides.load_runtime_overrides()
    assert loaded["conversation"] == {
        "locale": "ja-JP",
        "history_max_messages": 20,
        "voice_zh_tw": "zh-TW-HsiaoChenNeural",
        "voice_en_us": "en-US-JennyNeural",
        "voice_ja_jp": "ja-JP-KeitaNeural",
        "voice_ko_kr": "ko-KR-InJoonNeural",
    }


def _sine_wav_b64(duration_s: float = 0.16, sample_rate: int = 16000) -> str:
    n_samples = int(duration_s * sample_rate)
    t = np.linspace(0.0, duration_s, n_samples, endpoint=False, dtype=np.float32)
    pcm_i16 = np.clip(0.3 * np.sin(2.0 * np.pi * 440.0 * t) * 32767.0, -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_i16.tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_google_voices_static_fallback_and_remote_grouping_include_ja_and_ko() -> None:
    clear_google_voices_cache()
    assert DEFAULT_VOICE_JA_JP == "ja-JP-Standard-A"
    assert DEFAULT_VOICE_KO_KR == "ko-KR-Standard-A"
    assert {item["name"] for item in STATIC_GOOGLE_VOICES["ja-JP"]} >= {
        "ja-JP-Standard-A", "ja-JP-Standard-B", "ja-JP-Standard-C", "ja-JP-Standard-D",
        "ja-JP-Wavenet-A", "ja-JP-Wavenet-B", "ja-JP-Wavenet-C", "ja-JP-Wavenet-D",
        "ja-JP-Neural2-B", "ja-JP-Neural2-C", "ja-JP-Neural2-D",
    }
    assert {item["name"] for item in STATIC_GOOGLE_VOICES["ko-KR"]} >= {
        "ko-KR-Standard-A", "ko-KR-Standard-B", "ko-KR-Standard-C", "ko-KR-Standard-D",
        "ko-KR-Wavenet-A", "ko-KR-Wavenet-B", "ko-KR-Wavenet-C", "ko-KR-Wavenet-D",
        "ko-KR-Neural2-A", "ko-KR-Neural2-B", "ko-KR-Neural2-C",
    }

    with patch.object(google_auth, "credentials_status", return_value={"ready": False}):
        fallback = list_google_voices(refresh=True)
    assert fallback["source"] == "fallback"
    assert {v["id"] for v in fallback["ja-JP"]} >= {"ja-JP-Standard-A", "ja-JP-Neural2-D"}
    assert {v["id"] for v in fallback["ko-KR"]} >= {"ko-KR-Standard-A", "ko-KR-Neural2-C"}

    clear_google_voices_cache()
    remote_payload = {
        "voices": [
            {"name": "cmn-TW-Standard-A", "ssmlGender": "FEMALE"},
            {"name": "en-US-Standard-C", "ssmlGender": "FEMALE"},
            {"name": "ja-JP-Neural2-B", "ssmlGender": "FEMALE"},
            {"name": "ko-KR-Wavenet-C", "ssmlGender": "MALE"},
            {"name": "ko-KR-SunHiNeural", "ssmlGender": "FEMALE"},
        ]
    }
    fake_resp = SimpleNamespace(status_code=200, json=lambda: remote_payload)
    with patch.object(google_auth, "credentials_status", return_value={"ready": True}), patch.object(
        google_auth, "get_access_token", return_value="tok"
    ), patch("src.tts.engines.google.requests.get", return_value=fake_resp):
        remote = list_google_voices(refresh=True)

    assert remote["source"] == "api"
    assert [v["id"] for v in remote["ja-JP"]] == ["ja-JP-Neural2-B"]
    assert [v["id"] for v in remote["ko-KR"]] == ["ko-KR-Wavenet-C"]


@pytest.mark.parametrize(
    ("locale", "voice_attr", "configured_voice", "expected_lang", "expected_voice"),
    [
        ("ja-JP", "voice_ja_jp", "ja-JP-NanamiNeural", "ja-JP", "ja-JP-Standard-A"),
        ("ja-JP", "voice_ja_jp", "ja-JP-Neural2-B", "ja-JP", "ja-JP-Neural2-B"),
        ("ko-KR", "voice_ko_kr", "ko-KR-SunHiNeural", "ko-KR", "ko-KR-Standard-A"),
        ("ko-KR", "voice_ko_kr", "ko-KR-Wavenet-A", "ko-KR", "ko-KR-Wavenet-A"),
    ],
)
def test_google_tts_engine_auto_switches_voice_for_ja_and_ko(
    locale: str,
    voice_attr: str,
    configured_voice: str,
    expected_lang: str,
    expected_voice: str,
) -> None:
    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = "zh-TW-HsiaoChenNeural"
    cfg.conversation.locale = locale
    setattr(cfg.conversation, voice_attr, configured_voice)
    parent = SimpleNamespace(frames=[], failures=[], put_audio_frame=lambda *a, **kw: None)
    captured: list[dict] = []
    audio_b64 = _sine_wav_b64()

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        captured.append(json)
        return SimpleNamespace(status_code=200, json=lambda: {"audioContent": audio_b64})

    with patch.object(google_auth, "get_access_token", return_value="tok"), patch(
        "src.tts.engines.google.requests.post", side_effect=_fake_post
    ):
        engine = create_tts_engine("googletts", cfg, parent)
        engine.txt_to_audio(("テスト", {"welcome": True}))

    assert captured[0]["voice"] == {"languageCode": expected_lang, "name": expected_voice}


def test_conversations_voices_validation_and_configure_avatar_for_four_locales() -> None:
    edge_voices = conversations.voices_for_tts("edgetts")
    assert set(edge_voices.keys()) == set(SUPPORTED_LOCALES)
    assert [v["id"] for v in edge_voices["ja-JP"]] == [
        "ja-JP-NanamiNeural",
        "ja-JP-AoiNeural",
        "ja-JP-KeitaNeural",
    ]
    assert [v["id"] for v in edge_voices["ko-KR"]] == [
        "ko-KR-SunHiNeural",
        "ko-KR-JiMinNeural",
        "ko-KR-InJoonNeural",
    ]

    with patch.object(google_auth, "credentials_status", return_value={"ready": False}):
        google_voices = conversations.voices_for_tts("googletts")
    assert set(google_voices.keys()) == set(SUPPORTED_LOCALES)

    cfg = Config()
    current = conversations.defaults(cfg)
    validated = conversations.validate({"locale": "ja-JP", "voice_ja_jp": "ja-JP-KeitaNeural"}, current, config=cfg)
    assert validated["locale"] == "ja-JP"
    assert validated["voice_ja_jp"] == "ja-JP-KeitaNeural"

    with pytest.raises(ValueError, match="不支援的語系"):
        conversations.validate({"locale": "fr-FR"}, current, config=cfg)

    with pytest.raises(ValueError, match="聲音與語系不符"):
        conversations.validate({"voice_ko_kr": "ja-JP-NanamiNeural"}, current, config=cfg)

    avatar = SimpleNamespace(config=deepcopy(cfg))
    conversations.configure_avatar(avatar, validated)
    assert avatar.config.tts.ref_file == "ja-JP-KeitaNeural"
    assert avatar.config.llm.assistant_profile.output_locale == "ja-JP"


def test_runtime_settings_speech_snapshot_and_apply_tts_for_ja_and_ko(tmp_path, monkeypatch) -> None:
    clear_google_voices_cache()
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")

    cfg = Config()
    with patch.object(google_auth, "credentials_status", return_value={"ready": False}):
        snap = speech_snapshot(cfg)

    tts = snap["tts"]
    assert [item["code"] for item in tts["supported_locales"]] == list(SUPPORTED_LOCALES)
    assert tts["voice_ja_jp"] == "ja-JP-NanamiNeural"
    assert tts["voice_ko_kr"] == "ko-KR-SunHiNeural"
    assert {v["id"] for v in tts["edge_voices_ja_jp"]} == {
        "ja-JP-NanamiNeural",
        "ja-JP-AoiNeural",
        "ja-JP-KeitaNeural",
    }
    assert {v["id"] for v in tts["edge_voices_ko_kr"]} == {
        "ko-KR-SunHiNeural",
        "ko-KR-JiMinNeural",
        "ko-KR-InJoonNeural",
    }
    assert set(tts["google_voices"].keys()) == set(SUPPORTED_LOCALES)
    assert {v["id"] for v in tts["google_voices_ja_jp"]} >= {"ja-JP-Standard-A"}
    assert {v["id"] for v in tts["google_voices_ko_kr"]} >= {"ko-KR-Standard-A"}

    with patch("src.server.runtime_settings._preview_tts", return_value="data:audio/wav;base64,AA=="):
        result = apply_tts_settings(
            cfg,
            {"type": "edgetts", "voice_ja_jp": "ja-JP-AoiNeural", "voice_ko_kr": "ko-KR-InJoonNeural"},
            session_count=0,
        )
    assert result["voice_ja_jp"] == "ja-JP-AoiNeural"
    assert result["voice_ko_kr"] == "ko-KR-InJoonNeural"
    loaded = overrides.load_runtime_overrides()
    assert loaded["conversation"]["voice_ja_jp"] == "ja-JP-AoiNeural"
    assert loaded["conversation"]["voice_ko_kr"] == "ko-KR-InJoonNeural"


def test_edge_tts_synthesizes_and_prewarms_ja_and_ko_voices() -> None:
    seen_prewarm: list[tuple[str, str]] = []

    def _fake_stream(text: str, voicename: str):
        seen_prewarm.append((text, voicename))

        async def _gen():
            yield {"type": "audio", "data": b"fake-mp3"}

        return _gen()

    assert asyncio.run(_prewarm_edge_tts("ja-JP-NanamiNeural", stream_factory=_fake_stream)) is True
    assert asyncio.run(_prewarm_edge_tts("ko-KR-SunHiNeural", stream_factory=_fake_stream)) is True
    assert seen_prewarm[0][1] == "ja-JP-NanamiNeural"
    assert seen_prewarm[0][0] == get_locale_spec("ja-JP").prewarm_text
    assert seen_prewarm[1][1] == "ko-KR-SunHiNeural"
    assert seen_prewarm[1][0] == get_locale_spec("ko-KR").prewarm_text

    cfg = Config()
    avatar = SimpleNamespace(config=deepcopy(cfg))
    validated = conversations.validate(
        {"locale": "ko-KR", "voice_ko_kr": "ko-KR-InJoonNeural"},
        conversations.defaults(cfg),
        config=cfg,
    )
    conversations.configure_avatar(avatar, validated)
    edge = create_tts_engine("edgetts", avatar.config, SimpleNamespace(put_audio_frame=lambda *a, **kw: None))
    seen_synth: list[tuple[str, str]] = []

    async def _fake_stream_with_retry(voicename, text, *args, **kwargs):
        seen_synth.append((voicename, text))

    with patch.object(edge, "_stream_with_retry", side_effect=_fake_stream_with_retry):
        edge.txt_to_audio(("안녕하세요", {"welcome": True}))

    assert seen_synth == [("ko-KR-InJoonNeural", "안녕하세요")]


def test_apply_tts_settings_preview_only_preserves_conversation_locale(monkeypatch, tmp_path) -> None:
    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.tts.ref_file = "zh-TW-HsiaoChenNeural"
    cfg.conversation.locale = "zh-TW"
    cfg.conversation.voice_ja_jp = "ja-JP-NanamiNeural"
    cfg.llm.assistant_profile.output_locale = "zh-TW"
    monkeypatch.setenv("NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED", "1")
    monkeypatch.setenv("NOVA_AVATAR_RUNTIME_OVERRIDES_PATH", str(tmp_path / "overrides.json"))

    with patch("src.server.runtime_settings._preview_tts", return_value="data:audio/wav;base64,PREVIEW") as preview_mock:
        result = apply_tts_settings(
            cfg,
            {
                "type": "edgetts",
                "ref_file": "ja-JP-KeitaNeural",
                "preview_only": True,
            },
            session_count=0,
        )

    assert result["preview_audio"] == "data:audio/wav;base64,PREVIEW"
    assert preview_mock.call_args.kwargs["ref_file"] == "ja-JP-KeitaNeural"
    assert cfg.conversation.locale == "zh-TW"
    assert cfg.llm.assistant_profile.output_locale == "zh-TW"
    assert cfg.tts.ref_file == "zh-TW-HsiaoChenNeural"
    assert cfg.conversation.voice_ja_jp == "ja-JP-NanamiNeural"
    assert not (tmp_path / "overrides.json").exists()
