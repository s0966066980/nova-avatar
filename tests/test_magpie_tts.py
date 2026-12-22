# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for Phase 2 NVIDIA MagpieTTS integration (config, worker IPC, engine, settings, and conversations)."""
from __future__ import annotations

import asyncio
import importlib.util
import io
import json
from pathlib import Path
import queue
import sys
import threading
import time
import types
from unittest.mock import patch
import wave

import numpy as np
import pytest

from src.avatars.musetalk.avatar import is_audible_speech_frame
from src.config.locale import (
    DEFAULT_MAGPIETTS_VOICE,
    MAGPIETTS_SPEAKERS,
    MAGPIETTS_VOICE_IDS,
    SUPPORTED_LOCALES,
    canonical_magpietts_voice,
)
from src.config.schema import Config
from src.server import conversations
from src.server.runtime_settings import SettingsError, apply_tts_settings, speech_snapshot
from src.tts.base import State
from src.tts.engines.chatterbox import _is_builtin_non_custom_voice
from src.tts.engines.magpie import (
    MAGPIETTS_ACTIVITY_THRESHOLD,
    MAGPIETTS_ONSET_THRESHOLD,
    MAGPIETTS_TRAILING_FADE_SECONDS,
    MAGPIETTS_TRAILING_PAUSE_SECONDS,
    MagpieTTS,
    _MagpieWorkerClient,
    resolve_magpietts_locale,
    resolve_magpietts_runtime,
    resolve_magpietts_voice,
    synthesize_wav_bytes,
)
from src.tts.factory import create_tts_engine
from src.tts.pcm_emitter import DirectFrameSink, StreamingSilenceTrimmer, TurnPCMEmitter
from src.tts.router import LocaleRoutingTTS


def _load_magpie_worker_module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "workers" / "magpietts_worker.py"
    spec = importlib.util.spec_from_file_location("test_magpietts_worker", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_magpie_runtime_and_voice_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("NOVA_MAGPIETTS_LIB", "NOVA_MAGPIETTS_MODEL", "NOVA_MAGPIETTS_CODEC", "NOVA_MAGPIETTS_TOKENIZER"):
        monkeypatch.delenv(var, raising=False)

    assert resolve_magpietts_runtime(tmp_path) is None

    lib_path = tmp_path / ".local" / "jetson" / "nemo-speech-src" / "build" / "cuda-tts" / "bin" / "libnemo_speech_tts.so"
    lib_path.parent.mkdir(parents=True)
    lib_path.write_bytes(b"elf")

    model_path = tmp_path / ".local" / "jetson" / "magpie-tts" / "magpie_tts_multilingual_357m.v2607.q8_0.gguf"
    codec_path = tmp_path / ".local" / "jetson" / "magpie-tts" / "nemo_nano_codec_22khz_1.89kbps_21.5fps.decoder.f16.gguf"
    tok_dir = tmp_path / ".local" / "jetson" / "magpie-tts" / "magpie_tts_multilingual_357m" / "rev" / "tokenizer"
    model_path.parent.mkdir(parents=True)
    tok_dir.mkdir(parents=True)
    model_path.write_bytes(b"gguf")
    codec_path.write_bytes(b"gguf")
    (tok_dir / "vocab.txt").write_text("a\n", encoding="utf-8")

    resolved = resolve_magpietts_runtime(tmp_path)
    assert resolved == {
        "lib": lib_path,
        "model": model_path,
        "codec": codec_path,
        "tokenizer": tok_dir,
    }

    assert MAGPIETTS_VOICE_IDS == {"Aria", "Sofia", "Jason", "John", "Leo"}
    assert len(MAGPIETTS_SPEAKERS) == 5
    assert canonical_magpietts_voice("aria") == "Aria"
    assert canonical_magpietts_voice("JASON") == "Jason"
    assert canonical_magpietts_voice("unknown") is None

    cfg = Config()
    cfg.conversation.locale = "ja-JP"
    cfg.conversation.voice_ja_jp = "sofia"
    assert resolve_magpietts_locale(cfg) == "ja-JP"
    assert resolve_magpietts_voice(cfg, locale="ja-JP") == "Sofia"
    assert resolve_magpietts_voice(cfg, {"voice": "leo"}, locale="zh-TW") == "Leo"
    assert resolve_magpietts_voice(None, locale="zh-TW") == DEFAULT_MAGPIETTS_VOICE
    assert _is_builtin_non_custom_voice("Aria") is True


def test_magpie_worker_protocol_roundtrip_stream_cancel_and_unload(monkeypatch: pytest.MonkeyPatch) -> None:
    worker = _load_magpie_worker_module()
    assert worker.normalize_lang_and_voice("zh-TW", "aria") == ("zh", "Aria")
    assert worker.normalize_lang_and_voice("ko_KR", "LEO") == ("ko", "Leo")
    with pytest.raises(ValueError):
        worker.normalize_lang_and_voice("fr-FR", "Aria")
    with pytest.raises(ValueError):
        worker.normalize_lang_and_voice("zh-TW", "unknown_voice")

    events: list[str] = []

    class _FakeNativePool:
        def __init__(self) -> None:
            self.is_loaded = False
            self.sample_rate = 16000

        def prewarm(self, *, locale=None, voice=None) -> bool:
            was = self.is_loaded
            self.is_loaded = True
            events.append(f"prewarm:{locale}:{voice}")
            return was

        def stream_synthesize(self, text: str, *, locale=None, voice=None, on_chunk, cancel_check=None) -> bool:
            self.is_loaded = True
            events.append(f"synth:{locale}:{voice}:{text}")
            on_chunk(np.ones(320, dtype=np.float32) * 0.25)
            if callable(cancel_check) and cancel_check():
                return True
            on_chunk(np.ones(320, dtype=np.float32) * -0.25)
            return False

        def unload(self) -> bool:
            was = self.is_loaded
            self.is_loaded = False
            events.append("unload")
            return was

    monkeypatch.setattr(worker, "_MagpieNativePool", _FakeNativePool)

    lines = [
        json.dumps({"cmd": "ping"}) + "\n",
        json.dumps({"cmd": "prewarm", "locale": "zh-TW", "voice": "Aria"}) + "\n",
        json.dumps({"cmd": "synthesize", "format": "wav", "locale": "zh-TW", "voice": "Aria", "text": "你好"}) + "\n",
        json.dumps({"cmd": "synthesize_stream", "req_id": "mg-1", "locale": "en-US", "voice": "Jason", "text": "Hello"}) + "\n",
        json.dumps({"cmd": "unload"}) + "\n",
        json.dumps({"cmd": "shutdown"}) + "\n",
    ]
    out_stream = io.BytesIO()
    monkeypatch.setattr(worker, "_open_protocol_stdout", lambda: (out_stream, False))
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(lines)))

    assert worker.main() == 0

    buf = io.BytesIO(out_stream.getvalue())
    ping_hdr = json.loads(buf.readline().decode("utf-8"))
    assert ping_hdr == {"ok": True, "loaded": False, "sample_rate": 16000}

    prewarm_hdr = json.loads(buf.readline().decode("utf-8"))
    assert prewarm_hdr == {"ok": True, "cached": False, "loaded": True}

    wav_hdr = json.loads(buf.readline().decode("utf-8"))
    assert wav_hdr["ok"] is True and wav_hdr["format"] == "wav"
    wav_raw = buf.read(wav_hdr["num_bytes"])
    with wave.open(io.BytesIO(wav_raw), "rb") as wf:
        assert wf.getframerate() == 16000
        assert wf.getnframes() == 640

    chunk1_hdr = json.loads(buf.readline().decode("utf-8"))
    assert chunk1_hdr == {"ok": True, "type": "chunk", "req_id": "mg-1", "sample_rate": 16000, "num_samples": 320}
    buf.read(chunk1_hdr["num_samples"] * 4)
    chunk2_hdr = json.loads(buf.readline().decode("utf-8"))
    assert chunk2_hdr == {"ok": True, "type": "chunk", "req_id": "mg-1", "sample_rate": 16000, "num_samples": 320}
    buf.read(chunk2_hdr["num_samples"] * 4)
    done_hdr = json.loads(buf.readline().decode("utf-8"))
    assert done_hdr == {"ok": True, "type": "done", "req_id": "mg-1", "cancelled": False}

    unload_hdr = json.loads(buf.readline().decode("utf-8"))
    assert unload_hdr == {"ok": True, "unloaded": True}
    shut_hdr = json.loads(buf.readline().decode("utf-8"))
    assert shut_hdr == {"ok": True}
    assert any(e == "unload" for e in events)


def test_magpie_tts_engine_factory_router_and_prefetch_cancellation() -> None:
    class _FakeWorker:
        def __init__(self) -> None:
            self.calls: list[dict] = []
            self.cancelled_reqs: list[str] = []
            self.closed = False

        def cancel(self, req_id: str) -> None:
            self.cancelled_reqs.append(req_id)

        def request(self, payload: dict):
            self.calls.append(payload)
            return {"ok": True, "sample_rate": 16000}, (np.ones(640, dtype="<f4") * 0.1).tobytes()

        def stream_synthesize(self, text: str, *, locale: str, voice: str, cancel_event=None, on_req_id=None):
            req_id = f"fake-{len(self.calls) + 1}"
            self.calls.append({"text": text, "locale": locale, "voice": voice})
            if callable(on_req_id):
                on_req_id(req_id)
            for _ in range(3):
                if cancel_event is not None and cancel_event.is_set():
                    return
                yield np.ones(640, dtype=np.float32) * 0.2, 16000
                time.sleep(0.01)

        def close(self) -> None:
            self.closed = True

    class _RecordingParent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, dict]] = []
            self.failures: list[tuple[dict, str]] = []

        def put_audio_frame(self, chunk, datainfo=None) -> None:
            self.frames.append((np.asarray(chunk, dtype=np.float32), dict(datainfo or {})))

        def fragment_playback_ended(self, _eventpoint: dict) -> bool:
            return True

        def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
            self.failures.append((eventpoint, reason))

    cfg = Config()
    cfg.tts.type = "magpietts"
    cfg.conversation.locale = "zh-TW"
    cfg.conversation.voice_zh_tw = "Sofia"

    parent = _RecordingParent()
    assert isinstance(create_tts_engine("magpietts", cfg, parent), MagpieTTS)

    fake_worker = _FakeWorker()
    wav_bytes = synthesize_wav_bytes("試聽測試", config=cfg, locale="zh-TW", worker=fake_worker)
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getframerate() == 16000
        assert wf.getnframes() == 640

    engine = MagpieTTS(cfg, parent, worker=fake_worker)
    quit_ev = threading.Event()
    t = threading.Thread(target=engine.process_tts, args=(quit_ev,), daemon=True)
    t.start()
    engine.put_msg_txt("第一段。", {"turn_id": "t1", "fragment_sequence": 0})
    engine.put_msg_txt("第二段。", {"turn_id": "t1", "fragment_sequence": 1})
    deadline = time.monotonic() + 3.0
    while (engine.has_pending_work() or len(fake_worker.calls) < 3) and time.monotonic() < deadline:
        time.sleep(0.02)
    quit_ev.set()
    t.join(timeout=2.0)

    assert len(parent.frames) > 0
    assert parent.frames[0][1]["status"] == "start"
    assert parent.frames[-1][1]["status"] == "end"
    assert not parent.failures

    # Cancel during stream via flush_talk
    engine.state = State.RUNNING
    engine.flush_talk()
    engine.close()
    assert fake_worker.closed is True

    # Verify LocaleRoutingTTS with magpietts as main + en-US chatterbox:turbo override
    cfg.tts.locale_overrides = {"en-US": {"type": "chatterbox", "variant": "turbo"}}
    router = create_tts_engine("magpietts", cfg, parent)
    assert isinstance(router, LocaleRoutingTTS)


def test_magpie_settings_preview_unload_and_conversations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import overrides

    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")
    cfg = Config()
    cfg.tts.type = "edgetts"

    with patch("src.tts.engines.magpie.resolve_magpietts_runtime", return_value=None):
        snap_unready = speech_snapshot(cfg)["tts"]
        engines_unready = {e["id"]: e for e in snap_unready["engines"]}
        assert engines_unready["magpietts"]["available"] is False
        assert engines_unready["magpietts"]["override_only"] is False

        with pytest.raises(SettingsError):
            apply_tts_settings(cfg, {"type": "magpietts"}, session_count=0)

    fake_assets = {
        "lib": tmp_path / "libnemo_speech_tts.so",
        "model": tmp_path / "magpie.gguf",
        "codec": tmp_path / "codec.gguf",
        "tokenizer": tmp_path / "tokenizer",
    }
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(np.zeros(3200, dtype="<i2").tobytes())
    fake_wav = buf.getvalue()

    preview_calls: list[dict] = []
    unloaded_calls: list[str] = []

    def _fake_synth_wav(text: str, *, config=None, locale=None, voice=None, **_kwargs) -> bytes:
        preview_calls.append({"text": text, "locale": locale, "voice": voice})
        return fake_wav

    with patch("src.tts.engines.magpie.resolve_magpietts_runtime", return_value=fake_assets), patch(
        "src.tts.engines.magpie.synthesize_wav_bytes", side_effect=_fake_synth_wav
    ), patch("src.tts.engines.magpie.unload_magpietts", side_effect=lambda: unloaded_calls.append("magpie") or True):
        applied = apply_tts_settings(
            cfg,
            {
                "type": "magpietts",
                "voice_zh_tw": "sofia",
                "voice_en_us": "Jason",
                "voice_ja_jp": "Aria",
                "voice_ko_kr": "Leo",
            },
            session_count=0,
        )
        assert applied["type"] == "magpietts"
        assert cfg.conversation.voice_zh_tw == "Sofia"
        assert cfg.conversation.voice_en_us == "Jason"
        assert len(preview_calls) == 1
        assert preview_calls[0]["voice"] == "Sofia"

        with pytest.raises(SettingsError):
            apply_tts_settings(
                cfg,
                {"type": "magpietts", "voice_zh_tw": "not_a_speaker"},
                session_count=0,
            )

        conv_voices = conversations.voices_for_tts("magpietts", config=cfg)
        for loc in SUPPORTED_LOCALES:
            assert [v["id"] for v in conv_voices[loc]] == ["Aria", "Sofia", "Jason", "John", "Leo"]

        validated = conversations.validate(
            {
                "locale": "ja-JP",
                "history_max_messages": 20,
                "voice_zh_tw": "aria",
                "voice_en_us": "john",
                "voice_ja_jp": "sofia",
                "voice_ko_kr": "leo",
            },
            conversations.defaults(cfg),
            tts_type="magpietts",
            config=cfg,
        )
        assert validated["voice_zh_tw"] == "Aria"
        assert validated["voice_ja_jp"] == "Sofia"

        with pytest.raises(ValueError):
            conversations.validate(
                {
                    "locale": "zh-TW",
                    "history_max_messages": 20,
                    "voice_zh_tw": "invalid_speaker",
                    "voice_en_us": "Aria",
                    "voice_ja_jp": "Aria",
                    "voice_ko_kr": "Aria",
                },
                conversations.defaults(cfg),
                tts_type="magpietts",
                config=cfg,
            )

        # Switching away from magpietts to edgetts unloads resident MagpieTTS worker.
        with patch("src.server.runtime_settings._preview_tts", return_value="data:audio/wav;base64,AA=="):
            apply_tts_settings(cfg, {"type": "edgetts", "ref_file": "zh-TW-HsiaoChenNeural"}, session_count=0)
        assert unloaded_calls == ["magpie"]


def test_pcm_emitter_tail_fade_preserves_defaults_and_zeros_magpie_floor() -> None:
    sr = 16000
    speech = np.full(1600, 0.2, dtype=np.float32)  # 100 ms
    pause = np.full(1280, 0.002, dtype=np.float32)  # 80 ms mid-utterance pause
    tail_floor = np.full(3200, 0.002, dtype=np.float32)  # 200 ms residual codec floor

    default_trimmer = StreamingSilenceTrimmer(sr)
    default_out = np.concatenate(
        [default_trimmer.feed(np.concatenate([speech, tail_floor])), default_trimmer.finish()]
    )
    assert default_out.size == speech.size + tail_floor.size
    assert np.isclose(float(default_out[-1]), 0.002)

    magpie_trimmer = StreamingSilenceTrimmer(
        sr,
        activity_threshold=MAGPIETTS_ACTIVITY_THRESHOLD,
        onset_threshold=MAGPIETTS_ONSET_THRESHOLD,
        trailing_pause_seconds=MAGPIETTS_TRAILING_PAUSE_SECONDS,
        trailing_fade_seconds=MAGPIETTS_TRAILING_FADE_SECONDS,
    )
    magpie_out = np.concatenate(
        [
            magpie_trimmer.feed(np.concatenate([speech, pause, speech, tail_floor])),
            magpie_trimmer.finish(),
        ]
    )
    expected_tail = round(sr * MAGPIETTS_TRAILING_PAUSE_SECONDS)  # 640 samples (40 ms)
    assert magpie_out.size == speech.size + pause.size + speech.size + expected_tail
    # Mid-utterance pause is kept verbatim because speech resumes afterward.
    assert np.allclose(magpie_out[speech.size : speech.size + pause.size], 0.002)
    # First 20 ms of kept tail cosine-fades down toward zero; final 20 ms is exact 0.0.
    fade_samples = round(sr * MAGPIETTS_TRAILING_FADE_SECONDS)
    tail_segment = magpie_out[-expected_tail:]
    assert tail_segment[0] > tail_segment[fade_samples // 2] > 0.0
    assert float(np.max(np.abs(tail_segment[fade_samples:]))) == 0.0

    # Abrupt cutoff with zero quiet trailing blocks still fades the final chunk to 0.0.
    class _Parent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, dict]] = []

        def put_audio_frame(self, samples, eventpoint=None) -> None:
            self.frames.append((np.asarray(samples, dtype=np.float32), dict(eventpoint or {})))

    class _Owner:
        sample_rate = sr
        chunk = 320
        state = State.RUNNING

        def __init__(self) -> None:
            self.parent = _Parent()

    owner = _Owner()
    emitter = TurnPCMEmitter(
        owner,
        "短句",
        {"turn_id": "t-abrupt", "generation": 0, "fragment_sequence": 0},
        frame_sink=DirectFrameSink(owner.parent),
        activity_threshold=MAGPIETTS_ACTIVITY_THRESHOLD,
        onset_threshold=MAGPIETTS_ONSET_THRESHOLD,
        trailing_pause_seconds=MAGPIETTS_TRAILING_PAUSE_SECONDS,
        trailing_fade_seconds=MAGPIETTS_TRAILING_FADE_SECONDS,
    )
    emitter.feed_pcm(speech)
    emitter.finish_pcm()
    assert owner.parent.frames[-1][1]["status"] == "end"
    assert abs(float(owner.parent.frames[-1][0][-1])) < 1e-6


def test_magpie_stream_sink_trims_and_zeros_residual_nanocodec_tail() -> None:
    speech_frames = 8  # 160 ms
    tail_noise_frames = 10  # 200 ms residual NanoCodec floor > 1e-4

    class _TailWorker:
        def stream_synthesize(self, _text: str, *, locale: str, voice: str, cancel_event=None, on_req_id=None):
            if callable(on_req_id):
                on_req_id("mg-tail-1")
            yield np.full(speech_frames * 320, 0.2, dtype=np.float32), 16000
            yield np.full(tail_noise_frames * 320, 0.002, dtype=np.float32), 16000

    class _Parent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, dict]] = []

        def put_audio_frame(self, samples, datainfo=None) -> None:
            self.frames.append((np.asarray(samples, dtype=np.float32), dict(datainfo or {})))

        def notify_fragment_synthesis_failed(self, *_args) -> None:
            raise AssertionError("unexpected synthesis failure")

    cfg = Config()
    cfg.tts.type = "magpietts"
    parent = _Parent()
    engine = MagpieTTS(cfg, parent, worker=_TailWorker())
    engine.state = State.RUNNING
    engine.txt_to_audio(("測試結尾收口。", {"turn_id": "t-tail", "fragment_sequence": 0}))

    assert len(parent.frames) == speech_frames + 2  # <= 40 ms tail after active speech
    for frame, _ev in parent.frames[:speech_frames]:
        assert is_audible_speech_frame(frame, 0) is True
    final_frame, final_ev = parent.frames[-1]
    assert final_ev["status"] == "end"
    assert float(np.max(np.abs(final_frame))) <= 1e-4
    assert is_audible_speech_frame(final_frame, 0) is False
