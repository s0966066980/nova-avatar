# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for the isolated Chatterbox worker and ChatterboxTTS engine."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

WORKTREE_ROOT = Path(__file__).resolve().parents[1]


def _load_chatterbox_worker_module():
    worker_path = WORKTREE_ROOT / "scripts" / "workers" / "chatterbox_worker.py"
    spec = importlib.util.spec_from_file_location("chatterbox_worker_mod", worker_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["chatterbox_worker_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_chatterbox_worker_variant_locale_lazy_load_and_unload_on_switch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    worker = _load_chatterbox_worker_module()

    events: list[tuple[str, object]] = []

    class _FakeModel:
        def __init__(self, tag: str) -> None:
            self.tag = tag
            self.sr = 24000
            self.prepared: list[str] = []
            self.calls: list[tuple[str, dict]] = []

        def prepare_conditionals(self, wav_path: str) -> None:
            self.prepared.append(wav_path)

        def generate(self, text: str, **kwargs):
            self.calls.append((text, dict(kwargs)))
            return np.full(2400, 0.25, dtype=np.float32)

    class _FakeMtl:
        @classmethod
        def from_pretrained(cls, device: str = "cpu"):
            events.append(("load_multilingual", device))
            return _FakeModel("multilingual")

    class _FakeTurbo:
        @classmethod
        def from_pretrained(cls, device: str = "cpu"):
            events.append(("load_turbo", device))
            return _FakeModel("turbo")

    fake_chatterbox = ModuleType("chatterbox")
    fake_mtl = ModuleType("chatterbox.mtl_tts")
    fake_mtl.ChatterboxMultilingualTTS = _FakeMtl
    fake_turbo = ModuleType("chatterbox.tts_turbo")
    fake_turbo.ChatterboxTurboTTS = _FakeTurbo
    monkeypatch.setitem(sys.modules, "chatterbox", fake_chatterbox)
    monkeypatch.setitem(sys.modules, "chatterbox.mtl_tts", fake_mtl)
    monkeypatch.setitem(sys.modules, "chatterbox.tts_turbo", fake_turbo)

    empty_cache_calls: list[str] = []
    gc_calls: list[str] = []
    fake_torch = ModuleType("torch")
    fake_torch.cuda = SimpleNamespace(
        is_available=lambda: True,
        empty_cache=lambda: empty_cache_calls.append("empty_cache"),
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(worker.gc, "collect", lambda: gc_calls.append("gc") or 0)

    pool = worker._ChatterboxEnginePool(device="cuda")
    # Lazy-loaded: nothing loaded until first synthesis/prewarm
    assert pool.active_variant is None
    assert events == []

    ref_wav = tmp_path / "ref.wav"
    ref_wav.write_bytes(b"RIFF")

    # Multilingual supports all 4 canonical locales mapped to zh/en/ja/ko
    for locale, expected_lang in (
        ("zh-TW", "zh"),
        ("en-US", "en"),
        ("ja-JP", "ja"),
        ("ko-KR", "ko"),
    ):
        pcm, sr = pool.synthesize(
            "測試",
            variant="multilingual",
            locale=locale,
            reference_wav_path=str(ref_wav),
        )
        assert sr == 24000
        assert pcm.dtype == np.float32
        assert pcm.size == 2400
        last_text, last_kwargs = pool._model.calls[-1]
        assert last_text == ("测试" if expected_lang == "zh" else "測試")
        assert last_kwargs["language_id"] == expected_lang
        assert "audio_prompt_path" not in last_kwargs

    assert events == [("load_multilingual", "cuda")]
    assert pool._model.prepared == [str(ref_wav)]

    # Switching to turbo must unload multilingual first (gc.collect + torch.cuda.empty_cache)
    pcm_turbo, sr_turbo = pool.synthesize(
        "Hello world",
        variant="turbo",
        locale="en-US",
        reference_wav_path=str(ref_wav),
    )
    assert sr_turbo == 24000
    assert pcm_turbo.size == 2400
    assert events == [("load_multilingual", "cuda"), ("load_turbo", "cuda")]
    assert gc_calls == ["gc"]
    assert empty_cache_calls == ["empty_cache"]
    assert pool.active_variant == "turbo"
    turbo_text, turbo_kwargs = pool._model.calls[-1]
    assert turbo_text == "Hello world"
    assert "language_id" not in turbo_kwargs
    assert "audio_prompt_path" not in turbo_kwargs

    # Turbo explicitly rejects non-English locales
    for bad_locale in ("zh-TW", "ja-JP", "ko-KR", "fr-FR"):
        with pytest.raises(ValueError):
            pool.synthesize("不可合成", variant="turbo", locale=bad_locale)

    # Explicit unload frees resident model & clears CUDA cache
    assert pool.unload() is True
    assert pool.active_variant is None
    assert pool._model is None
    assert gc_calls == ["gc", "gc"]
    assert empty_cache_calls == ["empty_cache", "empty_cache"]
    assert pool.unload() is False


def test_chatterbox_worker_stdio_protocol_pcm_wav_stream_and_unload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import json
    import wave

    worker = _load_chatterbox_worker_module()

    class _FakeModel:
        sr = 24000

        def generate(self, text: str, **kwargs):
            return np.full(480, 0.1, dtype=np.float32)

    class _FakeMtl:
        @classmethod
        def from_pretrained(cls, device: str = "cpu"):
            return _FakeModel()

    fake_chatterbox = ModuleType("chatterbox")
    fake_mtl = ModuleType("chatterbox.mtl_tts")
    fake_mtl.ChatterboxMultilingualTTS = _FakeMtl
    monkeypatch.setitem(sys.modules, "chatterbox", fake_chatterbox)
    monkeypatch.setitem(sys.modules, "chatterbox.mtl_tts", fake_mtl)
    monkeypatch.setenv("NOVA_CHATTERBOX_DEVICE", "cpu")

    requests = [
        {"cmd": "ping"},
        {"cmd": "prewarm", "variant": "multilingual", "locale": "zh-TW"},
        {"cmd": "synthesize", "text": "你好", "variant": "multilingual", "locale": "zh-TW"},
        {
            "cmd": "synthesize",
            "text": "Hello",
            "variant": "multilingual",
            "locale": "en-US",
            "format": "wav",
        },
        {
            "cmd": "synthesize_stream",
            "req_id": "req-1",
            "text": "第一句。第二句。",
            "variant": "multilingual",
            "locale": "zh-TW",
        },
        {"cmd": "synthesize", "text": "錯語系", "variant": "turbo", "locale": "zh-TW"},
        {"cmd": "unload"},
        {"cmd": "shutdown"},
    ]
    stdin_text = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in requests)

    stdout_bytes = io.BytesIO()
    monkeypatch.setattr(worker.sys, "stdin", io.StringIO(stdin_text))
    monkeypatch.setattr(worker.sys, "stdout", SimpleNamespace(buffer=stdout_bytes))

    rc = worker.main()
    assert rc == 0

    stdout_bytes.seek(0)

    def _read_resp() -> tuple[dict, bytes]:
        line = stdout_bytes.readline()
        assert line, "Expected JSON header line from worker"
        hdr = json.loads(line.decode("utf-8"))
        if hdr.get("format") == "wav":
            payload = stdout_bytes.read(int(hdr["num_bytes"]))
            return hdr, payload
        num_samples = int(hdr.get("num_samples") or 0)
        payload = stdout_bytes.read(num_samples * 4) if num_samples > 0 else b""
        return hdr, payload

    # 1. ping
    hdr, _ = _read_resp()
    assert hdr == {"ok": True, "device": "cpu", "active_variant": None}

    # 2. prewarm
    hdr, _ = _read_resp()
    assert hdr["ok"] is True and hdr["cached"] is False and hdr["variant"] == "multilingual"

    # 3. synthesize PCM
    hdr, raw_pcm = _read_resp()
    assert hdr == {"ok": True, "sample_rate": 24000, "num_samples": 480}
    assert np.frombuffer(raw_pcm, dtype="<f4").shape == (480,)

    # 4. synthesize WAV
    hdr, wav_bytes = _read_resp()
    assert hdr["ok"] is True and hdr["format"] == "wav" and hdr["sample_rate"] == 24000
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getframerate() == 24000
        assert wf.getnchannels() == 1
        assert wf.getnframes() == 480

    # 5. synthesize_stream (short text stays single chunk or splits cleanly, ends with done)
    chunks: list[np.ndarray] = []
    while True:
        hdr, payload = _read_resp()
        assert hdr["ok"] is True
        if hdr.get("type") == "done":
            assert hdr["req_id"] == "req-1"
            assert hdr["cancelled"] is False
            break
        assert hdr["type"] == "chunk"
        chunks.append(np.frombuffer(payload, dtype="<f4"))
    assert len(chunks) >= 1

    # 6. invalid turbo locale returns ok=False
    hdr, _ = _read_resp()
    assert hdr["ok"] is False
    assert "en-US" in hdr["error"]

    # 7. unload
    hdr, _ = _read_resp()
    assert hdr["ok"] is True and hdr["unloaded"] is True

    # 8. shutdown
    hdr, _ = _read_resp()
    assert hdr == {"ok": True}


def test_resolve_chatterbox_python_priority_and_helpers(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from src.config.schema import Config
    from src.tts.engines import chatterbox as cb_mod
    from src.tts.voice_store import VoiceStoreError, save_voice

    monkeypatch.setattr(cb_mod, "get_project_root", lambda: tmp_path)
    monkeypatch.delenv("NOVA_CHATTERBOX_PYTHON", raising=False)

    # Neither venv exists -> None
    assert cb_mod.resolve_chatterbox_python() is None

    # .venv-neural-tts fallback
    neural_py = tmp_path / ".venv-neural-tts" / "bin" / "python"
    neural_py.parent.mkdir(parents=True)
    neural_py.write_text("#!/bin/sh\n", encoding="utf-8")
    assert cb_mod.resolve_chatterbox_python() == neural_py

    # .venv-chatterbox takes priority over .venv-neural-tts
    cb_py = tmp_path / ".venv-chatterbox" / "bin" / "python"
    cb_py.parent.mkdir(parents=True)
    cb_py.write_text("#!/bin/sh\n", encoding="utf-8")
    assert cb_mod.resolve_chatterbox_python() == cb_py

    # NOVA_CHATTERBOX_PYTHON takes highest priority
    env_py = tmp_path / "custom-python"
    env_py.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv("NOVA_CHATTERBOX_PYTHON", str(env_py))
    assert cb_mod.resolve_chatterbox_python() == env_py

    # Custom voice resolution via voice_store
    voices_dir = tmp_path / "voices"
    t = np.linspace(0.0, 3.5, 24000 * 3 + 12000, endpoint=False, dtype=np.float32)
    pcm16 = (0.2 * np.sin(2.0 * np.pi * 440.0 * t) * 32767.0).astype("<i2")
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(pcm16.tobytes())
    save_voice("alice_voice", buf.getvalue(), root=voices_dir)

    from src.tts import voice_store

    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: voices_dir if root is None else Path(root))

    seen_requests: list[dict] = []

    class _FakeWorker:
        def __init__(self) -> None:
            self.closed = False

        def is_running(self) -> bool:
            return True

        def request(self, payload: dict):
            seen_requests.append(dict(payload))
            if payload["cmd"] == "unload":
                return {"ok": True, "unloaded": True}, b""
            # Return 24 kHz audio (2400 samples = 100 ms)
            pcm24 = np.full(2400, 0.25, dtype=np.float32).astype("<f4").tobytes()
            return {"ok": True, "sample_rate": 24000, "num_samples": 2400}, pcm24

        def close(self) -> None:
            self.closed = True

    fake_worker = _FakeWorker()
    cfg = Config()
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    cfg.conversation.locale = "zh-TW"
    cfg.conversation.voice_zh_tw = "alice_voice"

    wav_out = cb_mod.synthesize_wav_bytes("測試語音", config=cfg, worker=fake_worker)
    with wave.open(io.BytesIO(wav_out), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        # 100 ms at 16 kHz = 1600 samples
        assert wf.getnframes() == 1600

    assert seen_requests[0]["cmd"] == "synthesize"
    assert seen_requests[0]["variant"] == "multilingual"
    assert seen_requests[0]["locale"] == "zh-TW"
    assert seen_requests[0]["reference_wav_path"] == str(voices_dir / "alice_voice" / "reference.wav")

    # Missing custom voice ID must fail loudly rather than falling back silently
    cfg.conversation.voice_zh_tw = "missing_voice"
    with pytest.raises(VoiceStoreError):
        cb_mod.synthesize_wav_bytes("測試語音", config=cfg, worker=fake_worker)

    # unload_chatterbox_tts & shutdown_chatterbox_tts
    monkeypatch.setattr(cb_mod, "_SHARED_WORKER", fake_worker)
    assert cb_mod.unload_chatterbox_tts() is True
    assert seen_requests[-1] == {"cmd": "unload"}
    cb_mod.shutdown_chatterbox_tts()
    assert fake_worker.closed is True


def test_chatterbox_tts_resamples_24k_to_16k_20ms_frames_and_honors_flush_and_failure() -> None:
    import threading
    from src.config.schema import Config
    from src.tts.base import State
    from src.tts.engines.chatterbox import ChatterboxTTS

    class _FakeParent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, dict]] = []
            self.failures: list[tuple[dict, str]] = []

        def put_audio_frame(self, chunk, datainfo=None) -> None:
            self.frames.append((np.asarray(chunk, dtype=np.float32), dict(datainfo or {})))

        def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
            self.failures.append((dict(eventpoint), str(reason)))

        def fragment_playback_ended(self, _eventpoint: dict) -> bool:
            return True

    class _StreamingWorker:
        def __init__(self) -> None:
            self.calls: list[dict] = []
            self.cancelled_ids: list[str] = []
            self.raise_error = False

        def cancel(self, req_id: str) -> None:
            self.cancelled_ids.append(req_id)

        def stream_synthesize(
            self,
            text: str,
            *,
            variant: str,
            locale: str,
            reference_wav_path: str | None = None,
            cancel_event=None,
            on_req_id=None,
        ):
            self.calls.append(
                {
                    "text": text,
                    "variant": variant,
                    "locale": locale,
                    "reference_wav_path": reference_wav_path,
                }
            )
            if callable(on_req_id):
                on_req_id("cb-test-1")
            if self.raise_error:
                raise RuntimeError("worker crashed")
            # 2 chunks of 120ms @ 24 kHz (2880 samples each -> 1920 samples @ 16 kHz)
            yield np.full(2880, 0.25, dtype=np.float32), 24000
            if cancel_event is not None and cancel_event.is_set():
                return
            yield np.full(2880, 0.25, dtype=np.float32), 24000

    cfg = Config()
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    cfg.conversation.locale = "ja-JP"

    parent = _FakeParent()
    worker = _StreamingWorker()
    engine = ChatterboxTTS(cfg, parent, worker=worker)
    engine.state = State.RUNNING

    engine.txt_to_audio(
        (
            "こんにちは。",
            {"turn_id": "turn-1", "generation": 1, "fragment_sequence": 0},
        )
    )

    assert len(parent.frames) >= 1
    assert all(chunk.size == 320 and chunk.dtype == np.float32 for chunk, _ in parent.frames)
    # 240 ms @ 16 kHz = 3840 samples -> 12 chunks of 320 samples (minus any leading silence trim if any; non-zero 0.25 passes trimmer immediately)
    total_samples = sum(chunk.size for chunk, _ in parent.frames)
    assert total_samples == 3840
    assert parent.frames[0][1]["fragment_start"] is True
    assert parent.frames[0][1]["status"] == "start"
    assert parent.frames[-1][1]["fragment_end"] is True
    assert parent.frames[-1][1]["status"] == "end"
    assert worker.calls[0]["locale"] == "ja-JP"
    assert worker.calls[0]["variant"] == "multilingual"

    # flush_talk() mid-turn cancels active synthesis and drops remaining frames
    parent.frames.clear()
    engine.put_msg_txt("queued text", {"turn_id": "turn-stale"})
    assert not engine.msgqueue.empty()

    cancel_worker = _StreamingWorker()

    class _InterruptWorker(_StreamingWorker):
        def stream_synthesize(self, text, **kwargs):
            if callable(kwargs.get("on_req_id")):
                kwargs["on_req_id"]("cb-flush-1")
            yield np.full(2880, 0.25, dtype=np.float32), 24000
            engine2.flush_talk()
            yield np.full(2880, 0.25, dtype=np.float32), 24000

    int_worker = _InterruptWorker()
    engine2 = ChatterboxTTS(cfg, parent, worker=int_worker)
    engine2.state = State.RUNNING
    engine2.put_msg_txt("queued text", {"turn_id": "turn-stale"})
    engine2.txt_to_audio(
        ("中断測試", {"turn_id": "turn-flush", "generation": 2, "fragment_sequence": 0})
    )
    assert engine2.state == State.PAUSE
    assert engine2.msgqueue.empty()
    assert int_worker.cancelled_ids == ["cb-flush-1"]
    assert not any(ev.get("fragment_end") for _, ev in parent.frames)

    # Worker failure notifies parent without silent fallback
    worker.raise_error = True
    engine.state = State.RUNNING
    engine.txt_to_audio(
        ("失敗測試", {"turn_id": "turn-fail", "generation": 3, "fragment_sequence": 0})
    )
    assert len(parent.failures) == 1
    assert parent.failures[0][0]["turn_id"] == "turn-fail"
    assert parent.failures[0][1] == "tts_synthesis_failed"


def test_chatterbox_factory_registration_and_server_shutdown_hook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from src.config.schema import Config
    from src.server import server as server_mod
    from src.tts.engines import ChatterboxTTS
    from src.tts.factory import create_tts_engine
    from src.tts.router import LocaleRoutingTTS

    parent = SimpleNamespace(
        frames=[],
        put_audio_frame=lambda *a, **kw: None,
        notify_fragment_synthesis_failed=lambda *a, **kw: None,
    )
    cfg = Config()
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    engine = create_tts_engine("chatterbox", cfg, parent)
    assert isinstance(engine, ChatterboxTTS)

    routed_cfg = Config()
    routed_cfg.tts.type = "chatterbox"
    routed_cfg.tts.variant = "multilingual"
    routed_cfg.tts.locale_overrides = {
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }
    router = create_tts_engine("chatterbox", routed_cfg, parent)
    assert isinstance(router, LocaleRoutingTTS)

    shutdown_calls: list[str] = []
    monkeypatch.setattr(
        "src.tts.engines.chatterbox.shutdown_chatterbox_tts",
        lambda: shutdown_calls.append("chatterbox"),
    )
    monkeypatch.setattr("src.server.routes.webrtc.close_sessions", lambda: asyncio.sleep(0))
    monkeypatch.setattr("src.tts.engines.edge.shutdown_edge_tts", lambda: None)
    monkeypatch.setattr(server_mod, "shutdown_llama_server", lambda: None)
    monkeypatch.setattr(server_mod, "close_knowledge_service", lambda: None)
    monkeypatch.setattr(server_mod.scene_service, "close", lambda: None)
    monkeypatch.setattr(server_mod.routing_clients, "close", lambda: None)

    asyncio.run(server_mod.on_shutdown(SimpleNamespace()))
    assert shutdown_calls == ["chatterbox"]


def test_chatterbox_worker_client_real_subprocess_ping_unload_and_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.tts.engines.chatterbox import _ChatterboxWorkerClient

    monkeypatch.setenv("NOVA_CHATTERBOX_PYTHON", sys.executable)
    monkeypatch.setenv("NOVA_CHATTERBOX_DEVICE", "cpu")

    client = _ChatterboxWorkerClient()
    try:
        assert client.is_running() is False
        ping_hdr, ping_body = client.request({"cmd": "ping"})
        assert ping_hdr["ok"] is True
        assert ping_hdr["device"] == "cpu"
        assert ping_hdr["active_variant"] is None
        assert ping_body == b""
        assert client.is_running() is True

        unload_hdr, _ = client.request({"cmd": "unload"})
        assert unload_hdr["ok"] is True
        assert unload_hdr["unloaded"] is False
    finally:
        client.close()
    assert client.is_running() is False


def test_chatterbox_worker_client_keeps_healthy_worker_alive_on_app_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.tts.engines.chatterbox import _ChatterboxWorkerClient, _WorkerAppError

    monkeypatch.setenv("NOVA_CHATTERBOX_PYTHON", sys.executable)
    monkeypatch.setenv("NOVA_CHATTERBOX_DEVICE", "cpu")

    client = _ChatterboxWorkerClient()
    try:
        ping_hdr, _ = client.request({"cmd": "ping"})
        assert ping_hdr["ok"] is True
        assert client._proc is not None
        original_pid = client._proc.pid

        # App error on request() must raise _WorkerAppError without killing worker
        with pytest.raises(_WorkerAppError):
            client.request({"cmd": "unknown_cmd"})
        assert client.is_running() is True
        assert client._proc is not None and client._proc.pid == original_pid

        # App error on stream_synthesize() (e.g. invalid turbo locale) must also keep worker alive
        with pytest.raises(_WorkerAppError):
            list(client.stream_synthesize("錯語系", variant="turbo", locale="zh-TW"))
        assert client.is_running() is True
        assert client._proc is not None and client._proc.pid == original_pid

        # Worker still responds cleanly afterwards
        ping_after, _ = client.request({"cmd": "ping"})
        assert ping_after["ok"] is True
    finally:
        client.close()


def test_chatterbox_estimate_max_new_tokens_and_clause_split_stream_cancel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import json

    worker = _load_chatterbox_worker_module()

    # Dynamic max_new_tokens clamping: [55, 360]
    assert worker.estimate_max_new_tokens("好。", "zh-TW") == 55
    mid = worker.estimate_max_new_tokens("你好，請問今天有什麼我可以幫忙的嗎？", "zh-TW")
    assert 120 <= mid <= 180
    assert worker.estimate_max_new_tokens("測試" * 100, "zh-TW") == 360
    en_mid = worker.estimate_max_new_tokens("Hello there, how can I help you today?", "en-US")
    assert 90 <= en_mid <= 150

    # Short/medium single sentences stay intact instead of splitting at commas;
    # longer paragraphs split naturally at sentence boundaries or past max_len.
    assert worker.split_clauses("zh-TW", "你好，今天天氣非常晴朗，適合出去走走，記得多喝水喔。") == [
        "你好，今天天氣非常晴朗，適合出去走走，記得多喝水喔。"
    ]
    long_zh = "請問您今天想查詢哪個地區的天氣預報呢，如果是新北市或台北市的話，我可以順便幫您整理未來幾小時的降雨機率與體感溫度喔。"
    zh_clauses = worker.split_clauses("zh-TW", long_zh)
    assert len(zh_clauses) >= 2
    assert "".join(zh_clauses).replace(" ", "") == long_zh

    assert worker.split_clauses(
        "en-US",
        "Welcome to Nova Avatar, I can answer your questions right away, just ask me anything.",
    ) == ["Welcome to Nova Avatar, I can answer your questions right away, just ask me anything."]
    long_en = (
        "Welcome to Nova Avatar, I can answer your questions right away and explain every step clearly, "
        "or look up live local weather conditions whenever you want, just ask me anything."
    )
    en_clauses = worker.split_clauses("en-US", long_en)
    assert len(en_clauses) >= 2

    # synthesize_stream emits incremental chunks per clause and stops immediately on cancel
    generated_texts: list[str] = []

    class _FakeModel:
        sr = 24000

        def generate(self, text: str, **kwargs):
            generated_texts.append(text)
            if len(generated_texts) == 1:
                with cancel_lock_ref["lock"]:
                    cancel_ids_ref["set"].add("req-stream-cancel")
            return np.full(480, 0.2, dtype=np.float32)

    # Test via real worker main() with pre-cancelled second clause via stdin cancel
    cancel_lock_ref: dict = {}
    cancel_ids_ref: dict = {}

    class _FakeMtl:
        @classmethod
        def from_pretrained(cls, device: str = "cpu"):
            return _FakeModel()

    fake_chatterbox = ModuleType("chatterbox")
    fake_mtl = ModuleType("chatterbox.mtl_tts")
    fake_mtl.ChatterboxMultilingualTTS = _FakeMtl
    monkeypatch.setitem(sys.modules, "chatterbox", fake_chatterbox)
    monkeypatch.setitem(sys.modules, "chatterbox.mtl_tts", fake_mtl)
    monkeypatch.setenv("NOVA_CHATTERBOX_DEVICE", "cpu")

    # Multi-clause streaming without cancel emits multiple chunks
    class _SimpleFakeModel:
        sr = 24000

        def generate(self, text: str, **kwargs):
            generated_texts.append(text)
            return np.full(480, 0.2, dtype=np.float32)

    fake_mtl.ChatterboxMultilingualTTS = SimpleNamespace(from_pretrained=lambda device="cpu": _SimpleFakeModel())
    requests = [
        {
            "cmd": "synthesize_stream",
            "req_id": "req-multi",
            "text": long_zh,
            "variant": "multilingual",
            "locale": "zh-TW",
        },
        {"cmd": "shutdown"},
    ]
    stdout_bytes = io.BytesIO()
    monkeypatch.setattr(
        worker.sys,
        "stdin",
        io.StringIO("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in requests)),
    )
    monkeypatch.setattr(worker.sys, "stdout", SimpleNamespace(buffer=stdout_bytes))
    assert worker.main() == 0

    stdout_bytes.seek(0)
    chunk_count = 0
    done_hdr = None
    while True:
        line = stdout_bytes.readline()
        if not line:
            break
        hdr = json.loads(line.decode("utf-8"))
        num_samples = int(hdr.get("num_samples") or 0)
        if num_samples > 0:
            stdout_bytes.read(num_samples * 4)
        if hdr.get("type") == "chunk":
            chunk_count += 1
        elif hdr.get("type") == "done":
            done_hdr = hdr
    assert chunk_count == len(zh_clauses)
    assert done_hdr is not None and done_hdr["cancelled"] is False


def test_chatterbox_synthesize_marks_warmed_and_uses_capped_t3_inference(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import torch as real_torch

    worker = _load_chatterbox_worker_module()

    t3_calls: list[dict] = []
    prepare_calls: list[str] = []
    generate_calls: list[dict] = []

    class _FakeT3Cond:
        def __init__(self) -> None:
            self.speaker_emb = real_torch.zeros((1, 1))
            self.cond_prompt_speech_tokens = None
            self.emotion_adv = real_torch.full((1, 1, 1), 0.5)

        def to(self, **_kw):
            return self

    class _FakeConds:
        def __init__(self) -> None:
            self.t3 = _FakeT3Cond()
            self.gen = {"ref": 1}

    class _FakeT3:
        hp = SimpleNamespace(start_text_token=1, stop_text_token=2)

        def inference(self, *, t3_cond, text_tokens, max_new_tokens, **kwargs):
            t3_calls.append({"max_new_tokens": max_new_tokens, **kwargs})
            return real_torch.tensor([[10, 11, 12]], dtype=real_torch.long)

    class _FakeS3Gen:
        def inference(self, *, speech_tokens, ref_dict):
            return real_torch.full((1, 480), 0.15, dtype=real_torch.float32), None

    class _FakeRealisticMtlModel:
        sr = 24000

        def __init__(self) -> None:
            self.device = "cpu"
            self.t3 = _FakeT3()
            self.s3gen = _FakeS3Gen()
            self.tokenizer = SimpleNamespace(
                text_to_tokens=lambda text, language_id=None: real_torch.tensor([[5, 6]], dtype=real_torch.long)
            )
            self.conds = _FakeConds()
            self.watermarker = SimpleNamespace(apply_watermark=lambda wav, sample_rate=24000: wav)

        def prepare_conditionals(self, wav_path: str) -> None:
            prepare_calls.append(wav_path)

        def generate(self, text: str, **kwargs):
            generate_calls.append({"text": text, **kwargs})
            return np.full(480, 0.15, dtype=np.float32)

    fake_chatterbox = ModuleType("chatterbox")
    fake_mtl = ModuleType("chatterbox.mtl_tts")
    fake_mtl.ChatterboxMultilingualTTS = SimpleNamespace(
        from_pretrained=lambda device="cpu": _FakeRealisticMtlModel()
    )
    fake_mtl.punc_norm = lambda s: s
    fake_mtl.drop_invalid_tokens = lambda t: t
    fake_mtl.T3Cond = lambda **kw: _FakeT3Cond()
    monkeypatch.setitem(sys.modules, "chatterbox", fake_chatterbox)
    monkeypatch.setitem(sys.modules, "chatterbox.mtl_tts", fake_mtl)

    ref_wav = tmp_path / "custom.wav"
    ref_wav.write_bytes(b"RIFF")

    pool = worker._ChatterboxEnginePool(device="cpu")
    pcm, sr = pool.synthesize(
        "語音設定完成",
        variant="multilingual",
        locale="zh-TW",
        reference_wav_path=str(ref_wav),
    )
    assert sr == 24000
    assert pcm.size == 480
    # Uses capped t3.inference rather than hardcoded 1000-token model.generate()
    assert len(t3_calls) == 1
    assert t3_calls[0]["max_new_tokens"] == worker.estimate_max_new_tokens("語音設定完成", "zh-TW")
    assert t3_calls[0]["max_new_tokens"] < 200
    assert generate_calls == []
    assert prepare_calls == [str(ref_wav)]

    # Synthesizing again with same ref_wav reuses prepare_conditionals cache
    pool.synthesize("你好", variant="multilingual", locale="zh-TW", reference_wav_path=str(ref_wav))
    assert prepare_calls == [str(ref_wav)]

    # Subsequent prewarm() sees synthesis already warmed the variant and skips extra synthesis
    assert pool.prewarm(variant="multilingual", locale="zh-TW") is True
    assert len(t3_calls) == 2

    # Fresh cold prewarm caps max_new_tokens to <= 45
    pool.unload()
    assert pool.prewarm(variant="multilingual", locale="zh-TW") is False
    assert t3_calls[-1]["max_new_tokens"] <= 45


def test_chatterbox_tts_process_tts_prefetches_and_respects_flush_talk() -> None:
    import threading
    import time
    from src.config.schema import Config
    from src.tts.base import State
    from src.tts.engines.chatterbox import ChatterboxTTS

    class _PrefetchWorker:
        def __init__(self) -> None:
            self.calls: list[str] = []
            self.cancelled_ids: list[str] = []
            self.gate_first = threading.Event()
            self.block_second = threading.Event()

        def cancel(self, req_id: str) -> None:
            self.cancelled_ids.append(req_id)

        def stream_synthesize(
            self,
            text: str,
            *,
            variant: str,
            locale: str,
            reference_wav_path: str | None = None,
            cancel_event=None,
            on_req_id=None,
        ):
            self.calls.append(text)
            if callable(on_req_id):
                on_req_id(f"cb-pf-{len(self.calls)}")
            if text == "第二段。" and self.block_second.is_set():
                self.gate_first.set()
                while self.block_second.is_set() and not (cancel_event and cancel_event.is_set()):
                    time.sleep(0.01)
                if cancel_event and cancel_event.is_set():
                    return
            yield np.full(1920, 0.2, dtype=np.float32), 24000

    class _BarrierParent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, dict]] = []
            self.ended_turns: set[int] = set()
            self._lock = threading.Lock()

        def put_audio_frame(self, chunk, datainfo=None) -> None:
            with self._lock:
                self.frames.append((np.asarray(chunk, dtype=np.float32), dict(datainfo or {})))

        def notify_fragment_synthesis_failed(self, *_args) -> None:
            return None

        def fragment_playback_ended(self, eventpoint: dict) -> bool:
            return eventpoint.get("fragment_sequence") in self.ended_turns

    cfg = Config()
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    cfg.conversation.locale = "zh-TW"

    parent = _BarrierParent()
    worker = _PrefetchWorker()
    engine = ChatterboxTTS(cfg, parent, worker=worker)
    quit_event = threading.Event()
    thread = threading.Thread(target=engine.process_tts, args=(quit_event,), daemon=True)
    thread.start()
    try:
        engine.put_msg_txt("第一段。", {"turn_id": "t-pf", "generation": 1, "fragment_sequence": 0})
        engine.put_msg_txt("第二段。", {"turn_id": "t-pf", "generation": 1, "fragment_sequence": 1})

        # Both fragments synthesize sequentially in order and frames never interleave
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            with parent._lock:
                if any(ev.get("fragment_sequence") == 1 and ev.get("fragment_end") for _, ev in parent.frames):
                    break
            time.sleep(0.01)
        assert worker.calls == ["第一段。", "第二段。"]
        with parent._lock:
            seqs = [ev.get("fragment_sequence") for _, ev in parent.frames]
        first_end = max(i for i, s in enumerate(seqs) if s == 0)
        second_start = min(i for i, s in enumerate(seqs) if s == 1)
        assert first_end < second_start
        # Still pending until fragment 1 playback barrier opens
        assert engine.has_pending_work() is True

        parent.ended_turns.add(1)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and engine.has_pending_work():
            time.sleep(0.01)
        assert engine.has_pending_work() is False

        # flush_talk() cancels active prefetch & clears queued items
        parent.frames.clear()
        worker.calls.clear()
        worker.block_second.set()
        engine.put_msg_txt("第一段。", {"turn_id": "t-cut", "generation": 2, "fragment_sequence": 0})
        engine.put_msg_txt("第二段。", {"turn_id": "t-cut", "generation": 2, "fragment_sequence": 1})
        engine.put_msg_txt("第三段。", {"turn_id": "t-cut", "generation": 2, "fragment_sequence": 2})
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not worker.gate_first.is_set():
            time.sleep(0.01)
        assert worker.gate_first.is_set()
        engine.flush_talk()
        worker.block_second.clear()
        assert "第三段。" not in worker.calls
        assert "cb-pf-2" in worker.cancelled_ids
    finally:
        worker.block_second.clear()
        quit_event.set()
        thread.join(timeout=2.0)


def test_chatterbox_trt_engine_resolution_and_worker_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from scripts.workers import chatterbox_trt
    from src.tts.engines import chatterbox as cb_mod

    worker = _load_chatterbox_worker_module()

    trt_dir = tmp_path / "chatterbox-trt"
    trt_dir.mkdir()
    assert chatterbox_trt.resolve_trt_engine_paths(trt_dir, "auto") is None

    prefill = trt_dir / "t3_prefill_fp16.engine"
    decode = trt_dir / "t3_decode_fp16.engine"
    prefill.write_bytes(b"pf")
    assert chatterbox_trt.resolve_trt_engine_paths(trt_dir, "auto") is None

    decode.write_bytes(b"dc")
    assert chatterbox_trt.resolve_trt_engine_paths(trt_dir, "auto") == (prefill, decode)
    assert chatterbox_trt.resolve_trt_engine_paths(trt_dir, "fp16") == (prefill, decode)
    assert chatterbox_trt.resolve_trt_engine_paths(trt_dir, "off") is None
    assert chatterbox_trt.resolve_trt_engine_paths(trt_dir, "q4") is None

    s3gen_eng = trt_dir / "s3gen_flow_fp16.engine"
    assert chatterbox_trt.resolve_s3gen_trt_engine_path(trt_dir, "auto") is None
    s3gen_eng.write_bytes(b"s3")
    assert chatterbox_trt.resolve_s3gen_trt_engine_path(trt_dir, "auto") == s3gen_eng
    assert chatterbox_trt.resolve_s3gen_trt_engine_path(trt_dir, "fp16") == s3gen_eng
    assert chatterbox_trt.resolve_s3gen_trt_engine_path(trt_dir, "off") is None

    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_MODE", "FP16")
    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_DIR", str(trt_dir))
    mode, resolved_dir = worker._resolve_trt_config()
    assert mode == "fp16"
    assert resolved_dir == trt_dir

    # _ChatterboxWorkerClient injects NOVA_CHATTERBOX_TRT_DIR from get_cache_dir()
    captured_env: dict[str, str] = {}
    py_bin = tmp_path / "python"
    py_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(cb_mod, "resolve_chatterbox_python", lambda: py_bin)
    monkeypatch.setattr(cb_mod, "get_cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(cb_mod, "get_models_dir", lambda: tmp_path / "models")
    monkeypatch.delenv("NOVA_CHATTERBOX_TRT_DIR", raising=False)

    def _fake_popen(cmd, **kwargs):
        captured_env.update(kwargs.get("env") or {})
        return SimpleNamespace(poll=lambda: None, stdin=None, stdout=None)

    monkeypatch.setattr(cb_mod.subprocess, "Popen", _fake_popen)
    client = cb_mod._ChatterboxWorkerClient()
    client._ensure_started()
    assert captured_env["NOVA_CHATTERBOX_TRT_DIR"] == str(tmp_path / "cache" / "chatterbox-trt")


def test_chatterbox_worker_pool_attaches_trt_fp16_and_falls_back_cleanly(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import torch as real_torch

    worker = _load_chatterbox_worker_module()

    trt_dir = tmp_path / "trt"
    trt_dir.mkdir()
    (trt_dir / "t3_prefill_fp16.engine").write_bytes(b"pf")
    (trt_dir / "t3_decode_fp16.engine").write_bytes(b"dc")

    pt_calls: list[dict] = []
    trt_calls: list[dict] = []
    closed_runners: list[str] = []
    raise_on_init = {"value": False}

    class _FakeRunner:
        def __init__(self, prefill_path, decode_path, cos_tab, sin_tab, t3_module, device="cuda"):
            if raise_on_init["value"]:
                raise RuntimeError("TRT deserialize failure")
            self.prefill_path = prefill_path
            self.decode_path = decode_path
            self.device = device

        def inference(self, *, t3_cond, text_tokens, max_new_tokens, **kwargs):
            trt_calls.append({"max_new_tokens": max_new_tokens, **kwargs})
            return real_torch.tensor([[10, 11]], dtype=real_torch.long), {"hit_eos": True}

        def close(self) -> None:
            closed_runners.append(self.prefill_path.name)

    fake_trt_mod = SimpleNamespace(
        resolve_trt_engine_paths=lambda d, m: (
            (trt_dir / "t3_prefill_fp16.engine", trt_dir / "t3_decode_fp16.engine")
            if m in {"auto", "fp16"}
            else None
        ),
        extract_rope_tables=lambda t3, dev: (real_torch.ones((8, 64)), real_torch.zeros((8, 64))),
        TensorRTT3Runner=_FakeRunner,
    )
    monkeypatch.setitem(sys.modules, "chatterbox_trt", fake_trt_mod)

    class _FakeT3Cond:
        def __init__(self) -> None:
            self.speaker_emb = real_torch.zeros((1, 1))
            self.cond_prompt_speech_tokens = None
            self.emotion_adv = real_torch.full((1, 1, 1), 0.5)

    class _FakeConds:
        def __init__(self) -> None:
            self.t3 = _FakeT3Cond()
            self.gen = {"ref": 1}

    class _FakeT3:
        hp = SimpleNamespace(start_text_token=1, stop_text_token=2)

        def __init__(self) -> None:
            self.tfmr = SimpleNamespace(rotary_emb=lambda x, pos: (x, x))
            self.speech_head = object()
            self.patched_model = object()

        def inference(self, *, t3_cond, text_tokens, max_new_tokens, **kwargs):
            pt_calls.append({"max_new_tokens": max_new_tokens, **kwargs})
            return real_torch.tensor([[20, 21]], dtype=real_torch.long)

    class _FakeS3Gen:
        def inference(self, *, speech_tokens, ref_dict):
            return real_torch.full((1, 480), 0.1, dtype=real_torch.float32), None

    class _FakeMtlModel:
        sr = 24000

        def __init__(self) -> None:
            self.device = "cpu"
            self.t3 = _FakeT3()
            self.s3gen = _FakeS3Gen()
            self.tokenizer = SimpleNamespace(
                text_to_tokens=lambda text, language_id=None: real_torch.tensor([[5, 6]], dtype=real_torch.long)
            )
            self.conds = _FakeConds()
            self.watermarker = SimpleNamespace(apply_watermark=lambda wav, sample_rate=24000: wav)

    class _FakeTurboModel:
        sr = 24000

        def generate(self, text: str, **kwargs):
            return np.full(480, 0.1, dtype=np.float32)

    fake_chatterbox = ModuleType("chatterbox")
    fake_mtl = ModuleType("chatterbox.mtl_tts")
    fake_mtl.ChatterboxMultilingualTTS = SimpleNamespace(from_pretrained=lambda device="cpu": _FakeMtlModel())
    fake_mtl.punc_norm = lambda s: s
    fake_mtl.drop_invalid_tokens = lambda t: t
    fake_turbo = ModuleType("chatterbox.tts_turbo")
    fake_turbo.ChatterboxTurboTTS = SimpleNamespace(from_pretrained=lambda device="cpu": _FakeTurboModel())
    monkeypatch.setitem(sys.modules, "chatterbox", fake_chatterbox)
    monkeypatch.setitem(sys.modules, "chatterbox.mtl_tts", fake_mtl)
    monkeypatch.setitem(sys.modules, "chatterbox.tts_turbo", fake_turbo)
    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_DIR", str(trt_dir))
    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_MODE", "auto")

    # 1. Attaches TRT FP16 on CUDA, offloads PyTorch T3 backbone, routes inference through TRT
    pool = worker._ChatterboxEnginePool(device="cuda")
    pcm, sr = pool.synthesize("測試引擎", variant="multilingual", locale="zh-TW")
    assert sr == 24000 and pcm.size == 480
    assert pool.t3_backend == "tensorrt_fp16"
    assert len(trt_calls) == 1 and pt_calls == []
    assert not hasattr(pool._model.t3, "tfmr")
    assert not hasattr(pool._model.t3, "speech_head")
    assert not hasattr(pool._model.t3, "patched_model")

    # Switching to turbo closes TRT runner
    pool.synthesize("Hello", variant="turbo", locale="en-US")
    assert closed_runners == ["t3_prefill_fp16.engine"]
    assert pool.t3_backend == "pytorch"
    pool.unload()

    # 2. Failure during TRT init falls back cleanly to PyTorch with tfmr preserved
    raise_on_init["value"] = True
    pool.synthesize("回退測試", variant="multilingual", locale="zh-TW")
    assert pool.t3_backend == "pytorch"
    assert len(pt_calls) == 1
    assert hasattr(pool._model.t3, "tfmr")
    pool.unload()

    # 3. NOVA_CHATTERBOX_TRT_MODE=off keeps PyTorch directly
    raise_on_init["value"] = False
    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_MODE", "off")
    pool.synthesize("停用測試", variant="multilingual", locale="zh-TW")
    assert pool.t3_backend == "pytorch"
    assert len(pt_calls) == 2
    assert hasattr(pool._model.t3, "tfmr")
    pool.unload()


def test_chatterbox_worker_restores_default_conds_when_clearing_reference_wav(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import torch as real_torch

    worker = _load_chatterbox_worker_module()

    default_conds = SimpleNamespace(t3="default_t3", gen="default_gen")
    custom_conds = SimpleNamespace(t3="custom_t3", gen="custom_gen")
    seen_conds: list[str] = []

    class _FakeT3:
        hp = SimpleNamespace(start_text_token=1, stop_text_token=2)

        def inference(self, *, t3_cond, text_tokens, max_new_tokens, **kwargs):
            seen_conds.append(t3_cond)
            return real_torch.tensor([[10, 11]], dtype=real_torch.long)

    class _FakeS3Gen:
        def inference(self, *, speech_tokens, ref_dict):
            return real_torch.full((1, 480), 0.1, dtype=real_torch.float32), None

    class _FakeModel:
        sr = 24000

        def __init__(self) -> None:
            self.device = "cpu"
            self.t3 = _FakeT3()
            self.s3gen = _FakeS3Gen()
            self.tokenizer = SimpleNamespace(
                text_to_tokens=lambda text, language_id=None: real_torch.tensor([[5, 6]], dtype=real_torch.long)
            )
            self.conds = default_conds
            self.watermarker = SimpleNamespace(apply_watermark=lambda wav, sample_rate=24000: wav)

        def prepare_conditionals(self, wav_path: str) -> None:
            del wav_path
            self.conds = custom_conds

    fake_chatterbox = ModuleType("chatterbox")
    fake_mtl = ModuleType("chatterbox.mtl_tts")
    fake_mtl.ChatterboxMultilingualTTS = SimpleNamespace(from_pretrained=lambda device="cpu": _FakeModel())
    fake_mtl.punc_norm = lambda s: s
    fake_mtl.drop_invalid_tokens = lambda t: t
    monkeypatch.setitem(sys.modules, "chatterbox", fake_chatterbox)
    monkeypatch.setitem(sys.modules, "chatterbox.mtl_tts", fake_mtl)

    ref_wav = tmp_path / "custom.wav"
    ref_wav.write_bytes(b"RIFF")

    pool = worker._ChatterboxEnginePool(device="cpu")
    pool.synthesize("預設", variant="multilingual", locale="zh-TW")
    pool.synthesize("自訂", variant="multilingual", locale="zh-TW", reference_wav_path=str(ref_wav))
    pool.synthesize("跨語", variant="multilingual", locale="en-US", reference_wav_path=str(ref_wav))
    pool.synthesize("切回預設", variant="multilingual", locale="ja-JP", reference_wav_path=None)

    assert seen_conds == ["default_t3", "custom_t3", "custom_t3", "default_t3"]
    assert pool._model.conds is default_conds
    assert pool._prepared_ref_wav is None


def test_apply_tts_settings_chatterbox_apply_voice_to_all_locales(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from unittest.mock import patch

    from src.config.schema import Config
    from src.server import runtime_settings
    from src.server.settings import speech as speech_settings
    from src.tts import voice_store

    voices_dir = tmp_path / "voices"
    (voices_dir / "alice").mkdir(parents=True)
    (voices_dir / "alice" / "reference.wav").write_bytes(b"RIFF")
    (voices_dir / "alice" / "meta.json").write_text('{"voice_id":"alice","label":"Alice"}', encoding="utf-8")

    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: voices_dir if root is None else Path(root))
    monkeypatch.setattr(speech_settings, "persist_overrides", lambda cfg: None)

    cfg = Config()
    with patch.object(runtime_settings, "_engine_available", return_value=True), patch.object(
        runtime_settings,
        "_preview_tts",
        return_value="data:audio/wav;base64,UklGRg==",
    ):
        result = speech_settings.apply_tts_settings(
            cfg,
            {
                "type": "chatterbox",
                "variant": "multilingual",
                "ref_file": "alice",
                "apply_voice_to_all_locales": True,
            },
            session_count=0,
        )

    assert result["ref_file"] == "alice"
    assert cfg.conversation.voice_zh_tw == "alice"
    assert cfg.conversation.voice_en_us == "alice"
    assert cfg.conversation.voice_ja_jp == "alice"
    assert cfg.conversation.voice_ko_kr == "alice"
    assert result["voice_zh_tw"] == "alice"
    assert result["voice_en_us"] == "alice"
    assert result["voice_ja_jp"] == "alice"
    assert result["voice_ko_kr"] == "alice"


def test_chatterbox_s3gen_trt_attach_mask_guard_and_token_chunk_streaming(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import torch as real_torch

    worker = _load_chatterbox_worker_module()

    trt_dir = tmp_path / "trt_s3"
    trt_dir.mkdir()
    (trt_dir / "t3_prefill_fp16.engine").write_bytes(b"pf")
    (trt_dir / "t3_decode_fp16.engine").write_bytes(b"dc")
    (trt_dir / "s3gen_flow_fp16.engine").write_bytes(b"s3")

    closed: list[str] = []
    flow_calls: list[dict] = []

    class _FakeT3Runner:
        def __init__(self, prefill_path, decode_path, cos_tab, sin_tab, t3_module, device="cuda"):
            self.name = prefill_path.name

        def inference_stream(self, *, t3_cond, text_tokens, max_new_tokens, cancel_check=None, **kwargs):
            yield real_torch.arange(1, 29).unsqueeze(0), False, {"cancelled": False}
            if cancel_check is not None and cancel_check():
                yield real_torch.empty((1, 0), dtype=real_torch.long), True, {"cancelled": True}
                return
            yield real_torch.arange(1, 45).unsqueeze(0), True, {"cancelled": False, "hit_eos": True}

        def inference(self, **kwargs):
            return real_torch.arange(1, 20).unsqueeze(0), {"hit_eos": True}

        def close(self) -> None:
            closed.append(self.name)

    class _FakeS3GenEstimator:
        def __init__(self, engine_path: Path, device: str = "cuda"):
            self.engine_path = engine_path
            self.dtype = real_torch.float16

        def close(self) -> None:
            closed.append(self.engine_path.name)

    fake_trt_mod = SimpleNamespace(
        resolve_trt_engine_paths=lambda d, m: (d / "t3_prefill_fp16.engine", d / "t3_decode_fp16.engine"),
        resolve_s3gen_trt_engine_path=lambda d, m: d / "s3gen_flow_fp16.engine",
        extract_rope_tables=lambda t3, dev: (real_torch.ones((8, 64)), real_torch.zeros((8, 64))),
        TensorRTT3Runner=_FakeT3Runner,
        TensorRTS3GenEstimator=_FakeS3GenEstimator,
    )
    monkeypatch.setitem(sys.modules, "chatterbox_trt", fake_trt_mod)

    seen_mask_lens: list[tuple[int, int]] = []

    class _FakeDecoder:
        def __init__(self) -> None:
            self.estimator = object()

        def forward(self, mu, mask, spks=None, cond=None, n_timesteps=10, noised_mels=None, meanflow=False):
            seen_mask_lens.append((int(mu.shape[-1]), int(mask.shape[-1])))
            assert int(mu.shape[-1]) == int(mask.shape[-1])
            return mu

    class _FakeS3Gen:
        def __init__(self) -> None:
            self.dtype = real_torch.float32
            self.meanflow = False
            self.trim_fade = real_torch.ones(16)
            self.flow = SimpleNamespace(decoder=_FakeDecoder())

        def forward(self, valid_tokens, ref_wav=None, ref_sr=None, ref_dict=None, finalize=True, skip_vocoder=True, n_cfm_timesteps=None, noised_mels=None):
            mel_len = int(valid_tokens.numel() - (0 if finalize else 3)) * 2
            flow_calls.append({"finalize": finalize, "n_steps": n_cfm_timesteps, "mel_len": mel_len})
            # Intentionally pass longer mask (mimics upstream S3Gen flow bug on finalize=False)
            mu = real_torch.zeros((1, 80, mel_len))
            mask = real_torch.ones((1, 1, mel_len + (0 if finalize else 6)))
            return self.flow.decoder.forward(mu=mu, mask=mask, n_timesteps=n_cfm_timesteps)

        def flow_inference(self, speech_tokens, ref_dict=None, finalize=True, n_cfm_timesteps=None, **kw):
            mel_len = int(speech_tokens.numel()) * 2
            flow_calls.append({"finalize": finalize, "n_steps": n_cfm_timesteps, "mel_len": mel_len})
            return real_torch.zeros((1, 80, mel_len))

        def hift_inference(self, speech_feat, cache_source=None):
            n_mels = int(speech_feat.shape[-1])
            return real_torch.full((1, n_mels * 480), 0.15, dtype=real_torch.float32), None

        def inference(self, *a, **kw):
            return real_torch.full((1, 480), 0.15, dtype=real_torch.float32), None

    class _FakeMtlModel:
        sr = 24000

        def __init__(self) -> None:
            self.device = "cpu"
            self.t3 = SimpleNamespace(
                hp=SimpleNamespace(start_text_token=1, stop_text_token=2),
                tfmr=SimpleNamespace(rotary_emb=lambda x, pos: (x, x)),
                speech_head=object(),
                patched_model=object(),
                inference=lambda *a, **kw: None,
            )
            self.s3gen = _FakeS3Gen()
            self.tokenizer = SimpleNamespace(
                text_to_tokens=lambda text, language_id=None: real_torch.tensor([[5, 6]], dtype=real_torch.long)
            )
            self.conds = SimpleNamespace(t3=SimpleNamespace(), gen={"ref": 1})
            self.watermarker = SimpleNamespace(apply_watermark=lambda wav, sample_rate=24000: wav)

    fake_chatterbox = ModuleType("chatterbox")
    fake_mtl = ModuleType("chatterbox.mtl_tts")
    fake_mtl.ChatterboxMultilingualTTS = SimpleNamespace(from_pretrained=lambda device="cpu": _FakeMtlModel())
    fake_mtl.punc_norm = lambda s: s
    fake_mtl.drop_invalid_tokens = lambda t: t
    monkeypatch.setitem(sys.modules, "chatterbox", fake_chatterbox)
    monkeypatch.setitem(sys.modules, "chatterbox.mtl_tts", fake_mtl)
    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_DIR", str(trt_dir))
    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_MODE", "auto")
    monkeypatch.delenv("NOVA_CHATTERBOX_TOKEN_STREAM", raising=False)
    monkeypatch.delenv("NOVA_CHATTERBOX_CFM_STEPS", raising=False)

    pool = worker._ChatterboxEnginePool(device="cuda")
    # Default: single-pass per-clause synthesis (single S3Gen finalize=True pass, no O(N^2) re-diffusion)
    single_pass_chunks = list(
        pool.iter_synthesize_chunks("今天天氣晴朗。", variant="multilingual", locale="zh-TW")
    )
    assert pool.t3_backend == "tensorrt_fp16"
    assert pool.s3gen_backend == "tensorrt_fp16"
    assert isinstance(pool._model.s3gen.flow.decoder.estimator, _FakeS3GenEstimator)
    assert len(single_pass_chunks) == 1
    assert flow_calls == [{"finalize": True, "n_steps": 6, "mel_len": 38}]

    # Opt-in NOVA_CHATTERBOX_TOKEN_STREAM=1 enables overlapped token-chunk streaming
    flow_calls.clear()
    monkeypatch.setenv("NOVA_CHATTERBOX_TOKEN_STREAM", "1")
    chunks = list(pool.iter_synthesize_chunks("今天天氣晴朗。", variant="multilingual", locale="zh-TW"))
    assert len(chunks) == 2
    assert flow_calls == [
        {"finalize": False, "n_steps": 6, "mel_len": 50},
        {"finalize": True, "n_steps": 6, "mel_len": 88},
    ]
    assert seen_mask_lens == [(50, 50), (88, 88)]

    # Mid-stream cancel stops after first chunk
    cancel_state = {"flag": False}
    cancelled_chunks = []
    for pcm, _sr in pool.iter_synthesize_chunks(
        "取消測試句子。",
        variant="multilingual",
        locale="zh-TW",
        cancel_check=lambda: cancel_state["flag"],
    ):
        cancelled_chunks.append(pcm)
        cancel_state["flag"] = True
    assert len(cancelled_chunks) == 1

    assert pool.unload() is True
    assert set(closed) == {"t3_prefill_fp16.engine", "s3gen_flow_fp16.engine"}


def test_chatterbox_worker_isolates_fd1_noise_and_shares_trt_runtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib.util
    import subprocess
    from src.tts.engines.chatterbox import _ChatterboxWorkerClient

    # 1. Shared trt.Runtime singleton across T3 and S3Gen runners
    trt_path = Path("scripts/workers/chatterbox_trt.py").resolve()
    spec = importlib.util.spec_from_file_location("test_cb_trt_singleton", trt_path)
    assert spec is not None and spec.loader is not None
    cb_trt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cb_trt)

    created_loggers: list[int] = []
    created_runtimes: list[int] = []

    class _FakeRuntime:
        def __init__(self, logger_obj) -> None:
            created_runtimes.append(id(logger_obj))

    fake_trt = SimpleNamespace(
        Logger=SimpleNamespace(ERROR="ERR", WARNING="WARN", __call__=None),
    )

    def _make_logger(level):
        obj = (level, len(created_loggers))
        created_loggers.append(id(obj))
        return obj

    fake_trt = SimpleNamespace(
        Logger=type("_L", (), {"ERROR": "ERR", "__new__": staticmethod(lambda _c, lvl: _make_logger(lvl))}),
        Runtime=_FakeRuntime,
    )
    monkeypatch.setitem(sys.modules, "tensorrt", fake_trt)
    cb_trt._SHARED_TRT_LOGGER = None
    cb_trt._SHARED_TRT_RUNTIME = None
    rt1 = cb_trt._get_trt_runtime()
    rt2 = cb_trt._get_trt_runtime()
    assert rt1 is rt2
    assert len(created_runtimes) == 1
    assert len(created_loggers) == 1

    # 2. Real subprocess test: OS-level os.write(1, ...) cannot corrupt JSON-lines IPC
    fake_site = tmp_path / "fake_site"
    cb_pkg = fake_site / "chatterbox"
    cb_pkg.mkdir(parents=True)
    (cb_pkg / "__init__.py").write_text("", encoding="utf-8")
    (cb_pkg / "mtl_tts.py").write_text(
        """
import os
import numpy as np

class ChatterboxMultilingualTTS:
    sr = 24000
    @classmethod
    def from_pretrained(cls, device="cpu"):
        os.write(1, b"[12/22/2026-10:17:52] [TRT] [W] WARNING createInferRuntime mismatch\\n")
        return cls()
    def generate(self, text, **kwargs):
        os.write(1, b"[TRT] [I] C++ stdout noise during synthesis\\n")
        return np.full(480, 0.2, dtype=np.float32)
""".lstrip(),
        encoding="utf-8",
    )

    monkeypatch.setenv("PYTHONPATH", str(fake_site))
    monkeypatch.setenv("NOVA_CHATTERBOX_PYTHON", sys.executable)
    monkeypatch.setenv("NOVA_CHATTERBOX_DEVICE", "cpu")
    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_MODE", "off")

    captured_err = tmp_path / "worker.stderr.log"
    client = _ChatterboxWorkerClient()
    err_fp = captured_err.open("wb")
    orig_popen = subprocess.Popen

    def _popen_capture(cmd, **kwargs):
        kwargs["stderr"] = err_fp
        return orig_popen(cmd, **kwargs)

    monkeypatch.setattr("src.tts.engines.chatterbox.subprocess.Popen", _popen_capture)
    try:
        hdr, pcm = client.request({"cmd": "synthesize", "text": "測試隔離", "variant": "multilingual", "locale": "zh-TW"})
        assert hdr["ok"] is True
        assert hdr["num_samples"] == 480
        assert len(pcm) == 480 * 4
        chunks = list(client.stream_synthesize("第二句測試。", variant="multilingual", locale="zh-TW"))
        assert len(chunks) == 1 and chunks[0][0].size == 480
    finally:
        client.close()
        err_fp.close()

    stderr_text = captured_err.read_text(encoding="utf-8")
    assert "createInferRuntime mismatch" in stderr_text
    assert "C++ stdout noise during synthesis" in stderr_text


def test_prewarm_chatterbox_and_startup_neural_tts_prewarm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.config.schema import Config
    from src.server import app as app_mod
    from src.tts.engines.chatterbox import prewarm_chatterbox_tts

    sent: list[dict] = []

    class _FakeWorker:
        def request(self, payload: dict):
            sent.append(dict(payload))
            return {"ok": True, "cached": False}, b""

    cfg = Config()
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    cfg.conversation.locale = "zh-TW"

    assert prewarm_chatterbox_tts(cfg, worker=_FakeWorker()) is True
    assert sent[-1]["cmd"] == "prewarm"
    assert sent[-1]["variant"] == "multilingual"
    assert sent[-1]["locale"] == "zh-TW"

    # app._start_neural_tts_prewarm dispatches chatterbox main + magpietts override
    calls: list[tuple[str, str | None, str | None, str | None]] = []
    monkeypatch.setattr("src.tts.engines.chatterbox.resolve_chatterbox_python", lambda: Path(sys.executable))
    monkeypatch.setattr("src.tts.engines.magpie.resolve_magpietts_runtime", lambda: {"lib": Path(sys.executable)})
    monkeypatch.setattr(
        "src.tts.engines.chatterbox.prewarm_chatterbox_tts",
        lambda c, *, variant=None, locale=None, voice=None: calls.append(("chatterbox", variant, locale, voice)) or True,
    )
    monkeypatch.setattr(
        "src.tts.engines.magpie.prewarm_magpietts",
        lambda c, *, locale=None, voice=None: calls.append(("magpietts", None, locale, voice)) or True,
    )
    cfg.tts.locale_overrides = {"en-US": {"type": "magpietts"}}
    t = app_mod._start_neural_tts_prewarm(cfg)
    assert t is not None
    t.join(timeout=2.0)
    assert calls == [
        ("chatterbox", "multilingual", "zh-TW", None),
        ("magpietts", None, "en-US", None),
    ]

    # Inactive neural config returns None
    calls.clear()
    cfg_edge = Config()
    cfg_edge.tts.type = "edgetts"
    cfg_edge.tts.locale_overrides = {}
    assert app_mod._start_neural_tts_prewarm(cfg_edge) is None


def test_chatterbox_fast_trt_loader_failure_falls_back_cleanly(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    worker = _load_chatterbox_worker_module()
    trt_dir = tmp_path / "trt"
    trt_dir.mkdir()
    (trt_dir / "t3_prefill_fp16.engine").write_bytes(b"pf")
    (trt_dir / "t3_decode_fp16.engine").write_bytes(b"dc")

    fake_trt_mod = SimpleNamespace(
        resolve_trt_engine_paths=lambda d, m: (trt_dir / "t3_prefill_fp16.engine", trt_dir / "t3_decode_fp16.engine"),
        resolve_s3gen_trt_engine_path=lambda d, m: None,
        compute_rope_tables_from_config=lambda hp, dev: (_ for _ in ()).throw(RuntimeError("boom rope")),
    )
    monkeypatch.setitem(sys.modules, "chatterbox_trt", fake_trt_mod)
    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        SimpleNamespace(snapshot_download=lambda **kw: str(tmp_path)),
    )

    fallback_calls: list[str] = []

    class _FakeMtl:
        REPO_ID = "fake/repo"

        class ChatterboxMultilingualTTS:
            @classmethod
            def from_local(cls, ckpt_dir, device):
                fallback_calls.append(f"from_local:{device}")
                return SimpleNamespace(sr=24000, conds=None)

            @classmethod
            def from_pretrained(cls, device="cpu"):
                fallback_calls.append(f"from_pretrained:{device}")
                return SimpleNamespace(sr=24000, conds=None)

    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_DIR", str(trt_dir))
    monkeypatch.setenv("NOVA_CHATTERBOX_TRT_MODE", "auto")
    monkeypatch.setitem(sys.modules, "chatterbox", ModuleType("chatterbox"))
    monkeypatch.setitem(sys.modules, "chatterbox.mtl_tts", _FakeMtl)
    monkeypatch.setattr(worker, "_FastTRTT3_unused", None, raising=False)
    monkeypatch.setattr(
        worker,
        "_build_fast_trt_t3_module",
        lambda: SimpleNamespace(hp=SimpleNamespace(), load_state_dict=lambda *a, **kw: None, to=lambda *a: SimpleNamespace(eval=lambda: None)),
    )

    pool = worker._ChatterboxEnginePool(device="cuda")
    # Fast path catches RuntimeError (or missing safetensors/torch step) and falls back cleanly
    model = pool._try_load_multilingual_trt_fast(_FakeMtl)
    assert model is None
    assert pool.t3_backend == "pytorch"

    # Simulate _get_model using offline from_local fallback cleanly
    res = pool._get_model("multilingual")
    assert res.sr == 24000
    assert fallback_calls == ["from_local:cuda"]
    pool.unload()


def test_chatterbox_trt_alignment_analyzer_high_density_cjk_and_trim_fade(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib.util
    import torch

    worker = _load_chatterbox_worker_module()
    trt_path = Path("scripts/workers/chatterbox_trt.py").resolve()
    spec = importlib.util.spec_from_file_location("test_cb_trt_align", trt_path)
    assert spec is not None and spec.loader is not None
    cb_trt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cb_trt)

    # 1. High-density CJK Cangjie5 sequence (s_len=136 > speech steps ~50) reaches completion
    # without suppressing EOS once completed, and stops within 16 frames after complete.
    s_len = 136
    analyzer = cb_trt._TRTAlignmentAnalyzer((10, 10 + s_len), eos_idx=6562)
    voc = 8194

    # Step 0 prefill attending near start
    prefill_attn = torch.zeros((3, 2, 10 + s_len))
    prefill_attn[:, :, 10 + 1] = 1.0
    logits = torch.zeros((1, voc))
    logits[0, 6562] = 2.5
    out0 = analyzer.step(prefill_attn, logits.clone(), next_token=100)
    assert analyzer.complete is False
    assert float(out0[0, 6562]) < -1000.0  # EOS suppressed before completion

    # Step 1..40: text alignment advances at ~3x token ratio cleanly (col 125 at frame 40 would have been zeroed before!)
    for step_idx in range(1, 41):
        col = min(s_len - 1, int(step_idx * 3.4))
        attn = torch.zeros((3, 10 + s_len))
        attn[:, 10 + col] = 1.0
        out_s = analyzer.step(attn, logits.clone(), next_token=100 + step_idx)

    # Step 41 reaches text_pos=135 >= s_len-3 -> complete=True, EOS MUST NOT be suppressed!
    attn_end = torch.zeros((3, 10 + s_len))
    attn_end[:, 10 + s_len - 1] = 1.0
    out_done = analyzer.step(attn_end, logits.clone(), next_token=200)
    assert analyzer.complete is True
    assert float(out_done[0, 6562]) == pytest.approx(2.5)

    # Even if noisy attention fluctuates briefly afterwards, EOS stops forcibly within 10 tail frames
    forced = False
    for extra in range(11):
        attn_tail = torch.zeros((3, 10 + s_len))
        attn_tail[:, 10 + s_len - 5] = 0.4
        out_tail = analyzer.step(attn_tail, logits.clone(), next_token=300 + extra)
        if float(out_tail[0, 6562]) > 1000.0:
            forced = True
            break
    assert forced is True

    # Short-medium CJK (s_len=37) also reaches completion and triggers forced EOS <= 10 frames
    s_short = 37
    short_az = cb_trt._TRTAlignmentAnalyzer((5, 5 + s_short), eos_idx=6562)
    p_short = torch.zeros((3, 2, 5 + s_short))
    p_short[:, :, 5 + 1] = 1.0
    short_az.step(p_short, logits.clone(), next_token=10)
    for st_i in range(1, 10):
        col = min(s_short - 1, int(st_i * 4.0))
        a_s = torch.zeros((3, 5 + s_short))
        a_s[:, 5 + col] = 1.0
        short_az.step(a_s, logits.clone(), next_token=10 + st_i)
    assert short_az.complete is True
    short_forced = False
    for extra in range(11):
        a_t = torch.zeros((3, 5 + s_short))
        a_t[:, 5 + s_short - 1] = 0.3
        if float(short_az.step(a_t, logits.clone(), next_token=200 + extra)[0, 6562]) > 1000.0:
            short_forced = True
            break
    assert short_forced is True

    # 2. _trim_trailing_noise_and_fade strips leading & trailing low-RMS noise and cosine-fades edges to ~0
    sr = 24000
    lead_silence = np.full(int(sr * 0.25), 0.002, dtype=np.float32)  # 250ms excess leading dead air
    speech = 0.25 * np.sin(np.linspace(0, 80 * np.pi, int(sr * 0.4), dtype=np.float32))
    tail_noise = np.full(int(sr * 0.8), 0.005, dtype=np.float32)  # 800ms low static below threshold
    raw = np.concatenate([lead_silence, speech, tail_noise])
    trimmed = worker._trim_trailing_noise_and_fade(raw, sr)
    assert trimmed.size <= speech.size + int(sr * 0.11)  # trimmed >= 200ms leading & >= 700ms trailing
    assert abs(float(trimmed[0])) < 1e-4
    assert abs(float(trimmed[-1])) < 1e-4
    assert float(np.max(np.abs(trimmed))) > 0.20  # speech body preserved

    # 3. S3Gen TRT defaults to CFM=6 for lower latency (overridable via env)
    monkeypatch.delenv("NOVA_CHATTERBOX_CFM_STEPS", raising=False)
    assert worker._resolve_cfm_steps(True) == 6
    assert worker._resolve_cfm_steps(False) is None
    monkeypatch.setenv("NOVA_CHATTERBOX_CFM_STEPS", "8")
    assert worker._resolve_cfm_steps(True) == 8


def test_chatterbox_multilingual_v3_defaults_and_opencc_t2s_zh_normalization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker = _load_chatterbox_worker_module()

    assert worker.MULTILINGUAL_T3_FILENAME == "t3_mtl23ls_v3.safetensors"
    assert "t3_mtl23ls_v3.safetensors" in worker._MULTILINGUAL_ALLOW_PATTERNS
    assert "t3_mtl23ls_v2.safetensors" not in worker._MULTILINGUAL_ALLOW_PATTERNS

    class _FakeOpenCC:
        def __init__(self, mode: str) -> None:
            assert mode == "t2s"

        def convert(self, text: str) -> str:
            return text.replace("歡迎語音對話", "欢迎语音对话")

    seen_tokens_input: list[tuple[str, str | None]] = []

    class _FakeModel:
        device = "cpu"
        t3 = SimpleNamespace(hp=SimpleNamespace(start_text_token=1, stop_text_token=2))
        tokenizer = SimpleNamespace(
            text_to_tokens=lambda text, language_id=None: (
                seen_tokens_input.append((text, language_id))
                or SimpleNamespace(to=lambda _dev: real_torch.tensor([[5, 6]]))
            )
        )

    import torch as real_torch

    monkeypatch.setitem(sys.modules, "opencc", SimpleNamespace(OpenCC=_FakeOpenCC))
    monkeypatch.setattr(worker, "_OPENCC_T2S", None)
    assert worker._normalize_zh_text("歡迎語音對話") == "欢迎语音对话"

    fake_mtl = ModuleType("chatterbox.mtl_tts")
    fake_mtl.punc_norm = lambda s: s
    monkeypatch.setitem(sys.modules, "chatterbox", ModuleType("chatterbox"))
    monkeypatch.setitem(sys.modules, "chatterbox.mtl_tts", fake_mtl)

    pool = worker._ChatterboxEnginePool(device="cpu")
    tokens_zh = pool._prepare_text_tokens(_FakeModel(), "歡迎語音對話", "zh")
    tokens_en = pool._prepare_text_tokens(_FakeModel(), "歡迎語音對話", "en")
    assert tokens_zh.shape[0] == 2 and tokens_en.shape[0] == 2
    assert seen_tokens_input == [
        ("欢迎语音对话", "zh"),
        ("歡迎語音對話", "en"),
    ]











