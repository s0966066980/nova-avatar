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
        "src.tts.engines.google.requests.Session.post", side_effect=_fake_post
    ):
        engine = create_tts_engine("googletts", cfg, parent)
        engine.txt_to_audio(("テスト", {"welcome": True}))

    assert captured[0]["voice"] == {"languageCode": expected_lang, "name": expected_voice}


def test_conversations_voices_validation_and_configure_avatar_for_four_locales() -> None:
    edge_voices = conversations.voices_for_tts("edgetts")
    assert set(edge_voices.keys()) == set(SUPPORTED_LOCALES)
    assert [v["id"] for v in edge_voices["ja-JP"]] == [
        "ja-JP-NanamiNeural",
        "ja-JP-KeitaNeural",
    ]
    assert [v["id"] for v in edge_voices["ko-KR"]] == [
        "ko-KR-SunHiNeural",
        "ko-KR-InJoonNeural",
        "ko-KR-HyunsuMultilingualNeural",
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
        "ja-JP-KeitaNeural",
    }
    assert {v["id"] for v in tts["edge_voices_ko_kr"]} == {
        "ko-KR-SunHiNeural",
        "ko-KR-InJoonNeural",
        "ko-KR-HyunsuMultilingualNeural",
    }
    assert set(tts["google_voices"].keys()) == set(SUPPORTED_LOCALES)
    assert {v["id"] for v in tts["google_voices_ja_jp"]} >= {"ja-JP-Standard-A"}
    assert {v["id"] for v in tts["google_voices_ko_kr"]} >= {"ko-KR-Standard-A"}

    with patch("src.server.runtime_settings._preview_tts", return_value="data:audio/wav;base64,AA=="):
        result = apply_tts_settings(
            cfg,
            {"type": "edgetts", "voice_ja_jp": "ja-JP-KeitaNeural", "voice_ko_kr": "ko-KR-InJoonNeural"},
            session_count=0,
        )
    assert result["voice_ja_jp"] == "ja-JP-KeitaNeural"
    assert result["voice_ko_kr"] == "ko-KR-InJoonNeural"
    loaded = overrides.load_runtime_overrides()
    assert loaded["conversation"]["voice_ja_jp"] == "ja-JP-KeitaNeural"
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


def test_melotts_engine_and_locale_auto_switch(monkeypatch, tmp_path) -> None:
    import numpy as np
    from src.tts.base import State
    from src.tts.engines.melo import MeloTTS

    class _FakeWorker:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def request(self, payload: dict):
            self.calls.append(payload)
            if payload.get("cmd") == "prewarm":
                return {"ok": True}, b""
            pcm = np.full(1600, 0.25, dtype=np.float32)
            return {"ok": True, "sample_rate": 16000, "num_samples": pcm.size}, pcm.tobytes()

    class _FakeParent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, object]] = []

        def put_audio_frame(self, chunk, datainfo=None) -> None:
            self.frames.append((chunk, datainfo))

    cfg = Config()
    cfg.tts.type = "melotts"
    cfg.conversation.locale = "ko-KR"
    cfg.conversation.voice_ko_kr = "KR"
    worker = _FakeWorker()
    parent = _FakeParent()
    engine = MeloTTS(cfg, parent, worker=worker)
    engine.state = State.RUNNING
    engine.txt_to_audio(("안녕하세요", {"turn_id": "t-1"}))

    assert worker.calls == [{"cmd": "synthesize", "text": "안녕하세요", "voice": "KR", "speed": 1.0}]
    assert len(parent.frames) >= 1

    melo_voices = conversations.voices_for_tts("melotts")
    assert [v["id"] for v in melo_voices["zh-TW"]] == ["ZH"]
    assert [v["id"] for v in melo_voices["ko-KR"]] == ["KR"]
    validated = conversations.validate(
        {"locale": "ja-JP", "voice_ja_jp": "JP"},
        conversations.defaults(cfg),
        tts_type="melotts",
        config=cfg,
    )
    assert validated["voice_ja_jp"] == "JP"

    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")
    with patch("src.tts.engines.melo.resolve_melotts_python", return_value=tmp_path / "python"), patch(
        "src.server.runtime_settings._preview_tts", return_value="data:audio/wav;base64,AA=="
    ):
        snap = speech_snapshot(cfg)
        assert set(snap["tts"]["melotts_voices_by_locale"].keys()) == set(SUPPORTED_LOCALES)
        res = apply_tts_settings(
            cfg,
            {"type": "melotts", "voice_zh_tw": "ZH", "voice_ko_kr": "KR", "speaking_rate": 1.15},
            session_count=0,
        )
        assert res["type"] == "melotts"
        assert res["speaking_rate"] == 1.15


def _load_melotts_worker_module():
    import importlib.util
    from pathlib import Path

    worker_path = Path(__file__).resolve().parents[1] / "scripts" / "workers" / "melotts_worker.py"
    spec = importlib.util.spec_from_file_location("melotts_worker", worker_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_melotts_worker_split_clauses_and_lru_prewarm() -> None:
    worker_mod = _load_melotts_worker_module()
    pool = worker_mod._MeloEnginePool(device="cpu", max_loaded_langs=2)

    # Short single sentence stays intact (with Traditional-to-Simplified normalization for ZH).
    assert pool.split_clauses("ZH", "今天天氣不錯，我們出門走走吧。") == ["今天天气不错，我们出门走走吧。"]

    # Multiple sentences split at strong boundaries.
    assert pool.split_clauses("JP", "こんにちは。お元気ですか？今日はいい天気ですね！") == [
        "こんにちは。",
        "お元気ですか？",
        "今日はいい天気ですね！",
    ]

    # Long CJK sentence splits on minor boundaries and merges short sub-clauses (< 8 chars).
    long_zh = "這是一段非常長的多段語音測試句子，很短，接著我們把剩下的部分一起講完，看看首音是否足夠自然。"
    clauses_zh = pool.split_clauses("ZH", long_zh)
    assert len(clauses_zh) >= 2
    assert all(len(c) >= 8 for c in clauses_zh)

    # Long English sentence (> 90 chars) splits cleanly on commas/semicolons and merges tiny pieces (< 24 chars).
    long_en = (
        "This is a rather long explanation of our streaming pipeline, ok, "
        "which keeps each clause natural while avoiding awkward pauses."
    )
    clauses_en = pool.split_clauses("EN", long_en)
    assert len(clauses_en) >= 2
    assert all(len(c) >= 24 for c in clauses_en)

    # Punctuation-only input produces no clauses.
    assert pool.split_clauses("ZH", "   ... 。！？ ") == []

    # Verify LRU eviction and cached prewarm behavior without loading real checkpoints.
    synthesized_calls: list[tuple[str, str, str]] = []
    created_langs: list[str] = []

    class _FakeHps:
        data = SimpleNamespace(sampling_rate=16000, spk2id={"ZH": 0, "EN-US": 1, "JP": 0})

    class _FakeModel:
        def __init__(self, lang: str) -> None:
            self.lang = lang
            self.hps = _FakeHps()

    def _fake_get_model(lang: str):
        if lang in pool._models:
            pool._models.move_to_end(lang)
            return pool._models[lang]
        created_langs.append(lang)
        pool._models[lang] = _FakeModel(lang)
        pool._models.move_to_end(lang)
        pool._evict_if_needed()
        return pool._models[lang]

    def _fake_synth_clause(lang: str, speaker: str, clause_text: str, speed: float) -> np.ndarray:
        synthesized_calls.append((lang, speaker, clause_text))
        return np.ones(160, dtype=np.float32)

    pool._get_model = _fake_get_model
    pool.synthesize_clause = _fake_synth_clause

    assert pool.prewarm("ZH") is False
    assert pool.prewarm("ZH") is True  # Already warmed & resident
    assert pool.prewarm("EN-US") is False
    assert list(pool._models.keys()) == ["ZH", "EN"]

    # Adding JP must evict the LRU language ("ZH").
    assert pool.prewarm("JP") is False
    assert list(pool._models.keys()) == ["EN", "JP"]
    assert "ZH" not in pool._warmed_langs

    # Re-prewarming evicted ZH must run warmup inference again.
    assert pool.prewarm("ZH") is False
    assert list(pool._models.keys()) == ["JP", "ZH"]
    assert len(synthesized_calls) == 4


def test_melotts_streaming_mid_fragment_cancellation() -> None:
    import threading
    from src.tts.base import State
    from src.tts.engines.melo import MeloTTS

    cancel_event = threading.Event()
    yielded_clauses: list[int] = []

    class _StreamingWorker:
        def stream_synthesize(self, text: str, voice: str, speed: float, *, cancel_event=None):
            for idx in range(4):
                if cancel_event is not None and cancel_event.is_set():
                    return
                yielded_clauses.append(idx)
                yield np.full(640, 0.2, dtype=np.float32)
                if idx == 1 and cancel_event is not None:
                    cancel_event.set()

    class _FakeParent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, dict]] = []

        def put_audio_frame(self, chunk, datainfo=None) -> None:
            self.frames.append((chunk, datainfo or {}))

    cfg = Config()
    cfg.tts.type = "melotts"
    cfg.conversation.locale = "zh-TW"
    parent = _FakeParent()
    engine = MeloTTS(cfg, parent, worker=_StreamingWorker())
    engine.state = State.RUNNING

    from src.tts.pcm_emitter import DirectFrameSink

    engine._synthesize_to_sink(
        ("第一句。第二句。第三句。第四句。", {"turn_id": "turn-cancel", "generation": 1, "fragment_sequence": 0}),
        DirectFrameSink(parent),
        cancel_event,
    )

    assert yielded_clauses == [0, 1]
    assert not any(ev.get("fragment_end") for _, ev in parent.frames)

    # Also verify flush_talk() cancels active and prefetched jobs.
    active_cancel = threading.Event()
    prefetch_cancel = threading.Event()
    engine._current_job = {"cancel_event": active_cancel, "sink": SimpleNamespace(cancel=lambda: None)}
    engine._prefetch_jobs.append({"cancel_event": prefetch_cancel, "sink": SimpleNamespace(cancel=lambda: None)})
    engine.flush_talk()
    assert active_cancel.is_set()
    assert prefetch_cancel.is_set()


def test_melotts_process_tts_lookahead_prefetch_and_playback_barrier() -> None:
    import threading
    import time
    from src.tts.base import State
    from src.tts.engines.melo import MeloTTS, _MeloGatedFrameSink

    # Direct verification of _MeloGatedFrameSink holding frames until release(), and cancel() dropping them.
    sink_parent_frames: list[tuple[np.ndarray, dict]] = []
    sink_parent = SimpleNamespace(
        put_audio_frame=lambda chunk, info=None: sink_parent_frames.append((chunk, dict(info or {})))
    )
    gated = _MeloGatedFrameSink(sink_parent)
    gated.emit(np.ones(4, dtype=np.float32), {"fragment_sequence": 1, "media_sequence": 0})
    gated.emit(np.ones(4, dtype=np.float32), {"fragment_sequence": 1, "media_sequence": 1})
    assert sink_parent_frames == []
    assert not gated.first_pcm.is_set()
    gated.release()
    assert gated.first_pcm.is_set()
    assert [ev["media_sequence"] for _, ev in sink_parent_frames] == [0, 1]

    cancel_gated = _MeloGatedFrameSink(sink_parent)
    cancel_gated.emit(np.ones(4, dtype=np.float32), {"fragment_sequence": 2})
    cancel_gated.cancel()
    cancel_gated.release()
    assert len(sink_parent_frames) == 2

    frag0_synthesized = threading.Event()
    frag1_synthesized = threading.Event()
    frag2_synthesized = threading.Event()
    allow_frag2_playback_end = threading.Event()

    class _PrefetchWorker:
        def __init__(self) -> None:
            self.seen_texts: list[str] = []

        def stream_synthesize(self, text: str, voice: str, speed: float, *, cancel_event=None):
            self.seen_texts.append(text)
            if "第0段" in text:
                frag0_synthesized.set()
            elif "第1段" in text:
                frag1_synthesized.set()
            elif "第2段" in text:
                frag2_synthesized.set()
            yield np.full(1280, 0.25, dtype=np.float32)

    class _BarrierParent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, dict]] = []
            self._lock = threading.Lock()

        def put_audio_frame(self, chunk, datainfo=None) -> None:
            with self._lock:
                self.frames.append((chunk, dict(datainfo or {})))

        def fragment_playback_ended(self, eventpoint: dict) -> bool:
            if eventpoint.get("fragment_sequence") == 2:
                return allow_frag2_playback_end.is_set()
            return True

    cfg = Config()
    cfg.tts.type = "melotts"
    cfg.conversation.locale = "zh-TW"
    cfg.conversation.voice_zh_tw = "ZH"
    worker = _PrefetchWorker()
    parent = _BarrierParent()
    engine = MeloTTS(cfg, parent, worker=worker)
    engine.state = State.RUNNING

    quit_event = threading.Event()
    thread = threading.Thread(target=engine.process_tts, args=(quit_event,), daemon=True)
    thread.start()

    try:
        for seq in range(3):
            engine.put_msg_txt(
                f"這是第{seq}段的回覆內容。",
                {"turn_id": "turn-prefetch", "generation": 1, "fragment_sequence": seq},
            )

        assert frag0_synthesized.wait(timeout=3.0)
        assert frag1_synthesized.wait(timeout=3.0)
        assert frag2_synthesized.wait(timeout=3.0)

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            with parent._lock:
                seqs_done = {ev.get("fragment_sequence") for _, ev in parent.frames if ev.get("fragment_end")}
            if seqs_done == {0, 1, 2}:
                break
            time.sleep(0.02)

        # Last fragment is still active at the playback barrier until playback ends.
        assert engine._synthesis_active.is_set()
        allow_frag2_playback_end.set()
        barrier_deadline = time.monotonic() + 2.0
        while time.monotonic() < barrier_deadline and engine._synthesis_active.is_set():
            time.sleep(0.02)
        assert not engine._synthesis_active.is_set()

        with parent._lock:
            emitted_seqs = [ev.get("fragment_sequence") for _, ev in parent.frames]
            end_seqs = [ev.get("fragment_sequence") for _, ev in parent.frames if ev.get("fragment_end")]

        assert emitted_seqs == sorted(emitted_seqs)
        assert end_seqs == [0, 1, 2]
        assert worker.seen_texts == [
            "這是第0段的回覆內容。",
            "這是第1段的回覆內容。",
            "這是第2段的回覆內容。",
        ]
    finally:
        quit_event.set()
        thread.join(timeout=3.0)


def test_prewarm_melotts_and_conversations_warm_voice() -> None:
    from src.config.locale import prewarm_text_for_voice
    from src.tts.engines.melo import prewarm_melotts

    seen_requests: list[dict] = []

    class _WarmWorker:
        def request(self, payload: dict):
            seen_requests.append(payload)
            return {"ok": True, "cached": False, "device": "cuda:0"}, b""

    cfg = Config()
    cfg.tts.type = "melotts"
    cfg.conversation.locale = "ja-JP"
    cfg.conversation.voice_ja_jp = "JP"

    assert prewarm_melotts(config=cfg, worker=_WarmWorker()) is True
    assert seen_requests == [
        {"cmd": "prewarm", "voice": "JP", "text": prewarm_text_for_voice("JP")}
    ]

    with patch("src.tts.engines.melo.prewarm_melotts", return_value=True) as mock_prewarm:
        asyncio.run(conversations.warm_voice(cfg, {"locale": "ja-JP", "voice_ja_jp": "JP"}))
    mock_prewarm.assert_called_once_with("JP", config=cfg)


def test_melotts_script_mismatch_voice_router_and_playback() -> None:
    import threading
    from src.tts.base import State
    from src.tts.engines.melo import MeloTTS, select_melotts_voice_for_text
    from src.tts.pcm_emitter import DirectFrameSink

    cfg = Config()
    cfg.tts.type = "melotts"

    assert select_melotts_voice_for_text("안녕하세요, 무엇을 도와드릴까요?", "ZH", cfg) == "KR"
    assert select_melotts_voice_for_text("안녕하세요, 무엇을 도와드릴까요?", "JP", cfg) == "KR"
    assert select_melotts_voice_for_text("こんにちは、今日はいい天気ですね。", "ZH", cfg) == "JP"
    assert select_melotts_voice_for_text("こんにちは、今日はいい天気ですね。", "KR", cfg) == "JP"
    assert select_melotts_voice_for_text("今天台北天氣晴朗，適合出門散步。", "EN-US", cfg) == "ZH"
    assert select_melotts_voice_for_text("今天台北天氣晴朗，適合出門散步。", "KR", cfg) == "ZH"
    assert select_melotts_voice_for_text("Hello, how can I help you today?", "ZH", cfg) == "EN-US"
    assert select_melotts_voice_for_text("Hello, how can I help you today?", "JP", cfg) == "EN-US"
    assert select_melotts_voice_for_text("Hello, how can I help you today?", "KR", cfg) == "EN-US"

    # Kanji-only Japanese stays JP; Chinese containing short English terms stays ZH.
    assert select_melotts_voice_for_text("東京大学", "JP", cfg) == "JP"
    assert select_melotts_voice_for_text("請幫我連上 Wi-Fi 熱點。", "ZH", cfg) == "ZH"

    seen_voices: list[str] = []

    class _StreamWorker:
        def stream_synthesize(self, text: str, voice: str, speed: float, *, cancel_event=None):
            seen_voices.append(voice)
            yield np.full(640, 0.2, dtype=np.float32)

    parent = SimpleNamespace(frames=[], put_audio_frame=lambda chunk, info=None: parent.frames.append((chunk, info)))
    cfg.conversation.locale = "ja-JP"
    cfg.conversation.voice_ja_jp = "JP"
    engine = MeloTTS(cfg, parent, worker=_StreamWorker())
    engine.state = State.RUNNING

    engine._synthesize_to_sink(
        ("안녕하세요, 무엇을 도와드릴까요?", {"turn_id": "turn-ko-fallback", "generation": 0, "fragment_sequence": 0}),
        DirectFrameSink(parent),
        threading.Event(),
    )
    assert seen_voices == ["KR"]
    assert len(parent.frames) >= 1


def test_melotts_worker_transliterates_embedded_english_for_jp_and_kr() -> None:
    import re

    worker_mod = _load_melotts_worker_module()
    fake_lexicon = {
        "Google": ["G", "UW1", "G", "AH0", "L"],
        "Cloud": ["K", "L", "AW1", "D"],
        "Nova": ["N", "OW1", "V", "AH0"],
        "Avatar": ["AE1", "V", "AH0", "T", "AA2", "R"],
        "Docker": ["D", "AA1", "K", "ER0"],
        "Edge": ["EH1", "JH"],
    }
    pool = worker_mod._MeloEnginePool(device="cpu")
    pool._g2p_en = lambda word: fake_lexicon.get(word, [])

    jp_input = "Wi-Fi、OK、AIとPDFやAPI、Google CloudとNova AvatarのDockerやEdge TTSです。"
    jp_out = pool._normalize_text("JP", jp_input)
    assert not re.search(r"[A-Za-z]", jp_out), f"Unexpected ASCII leftover in JP output: {jp_out}"
    assert "ワイファイ" in jp_out
    assert "オーケー" in jp_out
    assert "エーアイ" in jp_out
    assert "ピーディーエフ" in jp_out
    assert "ティーティーエス" in jp_out

    kr_input = "Wi-Fi와 OK, AI, PDF, API, Google Cloud, Nova Avatar, Docker, Edge TTS를 지원합니다."
    kr_out = pool._normalize_text("KR", kr_input)
    assert not re.search(r"[A-Za-z]", kr_out), f"Unexpected ASCII leftover in KR output: {kr_out}"
    assert "와이파이" in kr_out
    assert "오케이" in kr_out
    assert "에이아이" in kr_out
    assert "피디에프" in kr_out
    assert "티티에스" in kr_out

    # ZH keeps embedded English intact (handled natively by ZH_MIX_EN); EN stays unchanged.
    zh_out = pool._normalize_text("ZH", "請連上 Wi-Fi。")
    assert "Wi-Fi" in zh_out
    assert pool._normalize_text("EN", "Hello world.") == "Hello world."
