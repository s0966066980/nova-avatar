# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_resolve_bluemagpie_python_priority_and_factory_registration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.config.schema import Config
    from src.tts.engines import BlueMagpieTTS
    from src.tts.engines.bluemagpie import resolve_bluemagpie_python
    from src.tts.factory import _ENGINE_MAP, create_tts_engine

    monkeypatch.delenv("NOVA_BLUEMAGPIE_PYTHON", raising=False)
    monkeypatch.setattr("src.tts.engines.bluemagpie.get_project_root", lambda: tmp_path)

    # Neither venv nor env var exists -> None
    assert resolve_bluemagpie_python() is None

    # .venv-neural-tts fallback
    neural_py = tmp_path / ".venv-neural-tts" / "bin" / "python"
    neural_py.parent.mkdir(parents=True)
    neural_py.write_text("", encoding="utf-8")
    assert resolve_bluemagpie_python() == neural_py

    # .venv-bluemagpie takes precedence over .venv-neural-tts
    bm_py = tmp_path / ".venv-bluemagpie" / "bin" / "python"
    bm_py.parent.mkdir(parents=True)
    bm_py.write_text("", encoding="utf-8")
    assert resolve_bluemagpie_python() == bm_py

    # NOVA_BLUEMAGPIE_PYTHON takes highest precedence
    env_py = tmp_path / "custom-python"
    env_py.write_text("", encoding="utf-8")
    monkeypatch.setenv("NOVA_BLUEMAGPIE_PYTHON", str(env_py))
    assert resolve_bluemagpie_python() == env_py

    # Invalid NOVA_BLUEMAGPIE_PYTHON returns None rather than silently falling back
    monkeypatch.setenv("NOVA_BLUEMAGPIE_PYTHON", str(tmp_path / "missing-python"))
    assert resolve_bluemagpie_python() is None

    assert _ENGINE_MAP["bluemagpie"] is BlueMagpieTTS
    cfg = Config()
    cfg.tts.type = "bluemagpie"
    cfg.tts.variant = "v1"
    cfg.conversation.locale = "zh-TW"
    parent = SimpleNamespace(put_audio_frame=lambda *a, **kw: None)
    engine = create_tts_engine("bluemagpie", cfg, parent)
    assert isinstance(engine, BlueMagpieTTS)


def test_bluemagpie_enforces_zh_tw_variant_and_rejects_hung_yi_lee() -> None:
    from src.config.schema import Config
    from src.tts.base import State
    from src.tts.engines.bluemagpie import BlueMagpieTTS

    class _NeverCalledWorker:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def request(self, payload: dict):
            self.calls.append(payload)
            return {"ok": True}, b""

        def stream_synthesize(self, *args, **kwargs):
            self.calls.append({"args": args, "kwargs": kwargs})
            yield from ()

    class _RecordingParent:
        def __init__(self) -> None:
            self.frames: list[tuple] = []
            self.failures: list[tuple[dict, str]] = []

        def put_audio_frame(self, chunk, datainfo=None) -> None:
            self.frames.append((chunk, datainfo))

        def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
            self.failures.append((eventpoint, reason))

    # Unsupported variant must raise immediately
    bad_var_cfg = Config()
    bad_var_cfg.tts.type = "bluemagpie"
    bad_var_cfg.tts.variant = "v3"
    with pytest.raises(ValueError, match="v1|v2|變體"):
        BlueMagpieTTS(bad_var_cfg, _RecordingParent(), worker=_NeverCalledWorker())

    # Non-zh-TW locale must fail explicitly without touching worker
    cfg = Config()
    cfg.tts.type = "bluemagpie"
    cfg.tts.variant = "v2"
    cfg.tts.ref_file = ""
    cfg.conversation.locale = "zh-TW"
    worker = _NeverCalledWorker()
    parent = _RecordingParent()
    engine = BlueMagpieTTS(cfg, parent, worker=worker)
    engine.state = State.RUNNING

    for bad_locale in ("en-US", "ja-JP", "ko-KR", "fr-FR"):
        ev = {"locale": bad_locale, "turn_id": f"t-{bad_locale}", "generation": 1, "fragment_sequence": 0}
        engine.txt_to_audio(("Hello", ev))

    assert len(parent.failures) == 4
    assert [f[0]["turn_id"] for f in parent.failures] == ["t-en-US", "t-ja-JP", "t-ko-KR", "t-fr-FR"]
    assert worker.calls == []
    assert parent.frames == []

    # Preview mode re-raises locale error
    with pytest.raises(ValueError, match="zh-TW"):
        engine.txt_to_audio(("Hello", {"locale": "en-US", "preview": True}))

    # synthesize_pcm rejects non-zh-TW and hung_yi_lee
    with pytest.raises(ValueError, match="zh-TW"):
        engine.synthesize_pcm("Hello", locale="en-US")

    with pytest.raises(ValueError, match="hung_yi_lee"):
        engine.synthesize_pcm("你好", voice="hung_yi_lee")

    assert worker.calls == []


def _load_bluemagpie_worker_module():
    import importlib.util

    worker_path = Path(__file__).resolve().parents[1] / "scripts" / "workers" / "bluemagpie_worker.py"
    spec = importlib.util.spec_from_file_location("bluemagpie_worker", worker_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_bluemagpie_worker_lazy_load_variant_switch_unload_and_v2_auth_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types
    import numpy as np

    worker_mod = _load_bluemagpie_worker_module()

    events: list[tuple] = []
    empty_cache_calls: list[bool] = []
    gc_calls: list[bool] = []

    fake_torch = types.SimpleNamespace(
        cuda=types.SimpleNamespace(
            is_available=lambda: True,
            empty_cache=lambda: empty_cache_calls.append(True),
        ),
        set_num_threads=lambda _n: None,
        load=lambda *a, **kw: None,
        save=lambda *a, **kw: None,
    )

    class _FakeBlueMagpieModel:
        @classmethod
        def from_local(cls, model_dir: str, *, tokenizer=None, training=False, device="cpu"):
            events.append(("from_local", model_dir, device))
            inst = cls()
            inst.model_dir = model_dir
            inst.sample_rate = 48000
            return inst

        def generate_streaming(self, **kwargs):
            events.append(("generate_streaming", self.model_dir, kwargs.get("target_text")))
            yield np.full(480, 0.1, dtype=np.float32)

    fake_bluemagpie = types.SimpleNamespace(
        BlueMagpieModel=_FakeBlueMagpieModel,
        extract_speaker_centroid=lambda *a, **kw: None,
        speaker_embedding_from_wav=lambda *a, **kw: None,
    )

    class _FakeTokenizer:
        def __init__(self, tokenizer_file: str) -> None:
            self.tokenizer_file = tokenizer_file

    fake_transformers = types.SimpleNamespace(PreTrainedTokenizerFast=_FakeTokenizer)

    def _fake_snapshot_download(repo_id: str, *, local_files_only: bool = False):
        events.append(("snapshot_download", repo_id, local_files_only))
        if local_files_only:
            raise FileNotFoundError("not cached")
        target = tmp_path / repo_id.replace("/", "__")
        target.mkdir(parents=True, exist_ok=True)
        (target / "tokenizer.json").write_text("{}", encoding="utf-8")
        return str(target)

    fake_hf_hub = types.SimpleNamespace(
        snapshot_download=_fake_snapshot_download,
        get_token=lambda: None,
    )

    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "bluemagpie", fake_bluemagpie)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hf_hub)
    monkeypatch.setattr(worker_mod.gc, "collect", lambda: gc_calls.append(True) or 0)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGING_FACE_HUB_TOKEN", raising=False)

    pool = worker_mod._BlueMagpiePool(device="cuda:0")
    # Lazy: nothing loaded at construction time
    assert pool.active_variant is None
    assert events == []

    # v2 without HF_TOKEN and not locally cached raises actionable error (never falls back to v1)
    with pytest.raises(RuntimeError, match="HF_TOKEN") as exc_info:
        pool.prewarm("v2")
    assert "OpenFormosa/BlueMagpie-TTS-v2" in str(exc_info.value)
    assert pool.active_variant is None

    # v1 loads OpenFormosa/BlueMagpie-TTS
    assert pool.prewarm("v1") is False
    assert pool.active_variant == "v1"
    assert pool.prewarm("v1") is True
    assert any(ev[0] == "snapshot_download" and ev[1] == "OpenFormosa/BlueMagpie-TTS" for ev in events)

    # Switching to v2 (with HF_TOKEN set) must unload v1 (gc + cuda empty_cache) before loading v2
    monkeypatch.setenv("HF_TOKEN", "hf_test_token")
    gc_count_before = len(gc_calls)
    cache_count_before = len(empty_cache_calls)
    assert pool.prewarm("v2") is False
    assert pool.active_variant == "v2"
    assert len(gc_calls) > gc_count_before
    assert len(empty_cache_calls) > cache_count_before
    assert any(ev[0] == "snapshot_download" and ev[1] == "OpenFormosa/BlueMagpie-TTS-v2" for ev in events)

    # Explicit unload releases active model and CUDA cache
    gc_count_before = len(gc_calls)
    cache_count_before = len(empty_cache_calls)
    assert pool.unload() is True
    assert pool.active_variant is None
    assert len(gc_calls) > gc_count_before
    assert len(empty_cache_calls) > cache_count_before
    assert pool.unload() is False


def test_bluemagpie_streaming_resamples_48k_to_16k_20ms_frames_and_supports_cancel_and_wav_bytes() -> None:
    import io
    import threading
    import time
    import wave
    import numpy as np
    from src.config.schema import Config
    from src.tts.base import State
    from src.tts.engines.bluemagpie import BlueMagpieTTS, resample_pcm, synthesize_wav_bytes

    # Direct resampling check: 48 kHz -> 16 kHz reduces sample count by 3x
    src_48k = np.full(4800, 0.25, dtype=np.float32)
    dst_16k = resample_pcm(src_48k, 48000, 16000)
    assert dst_16k.dtype == np.float32
    assert dst_16k.size == 1600
    assert np.allclose(dst_16k, 0.25, atol=1e-2)

    class _Streaming48kWorker:
        def __init__(self) -> None:
            self.stream_calls: list[dict] = []
            self.request_calls: list[dict] = []
            self.fail_next = False

        def stream_synthesize(
            self,
            text: str,
            *,
            variant: str = "v1",
            locale: str = "zh-TW",
            voice: str = "",
            ref_wav: str | None = None,
            centroid_path: str | None = None,
            speed: float = 1.0,
            cancel_event: threading.Event | None = None,
        ):
            self.stream_calls.append(
                {
                    "text": text,
                    "variant": variant,
                    "locale": locale,
                    "voice": voice,
                    "ref_wav": ref_wav,
                    "centroid_path": centroid_path,
                    "speed": speed,
                }
            )
            if self.fail_next:
                raise RuntimeError("worker synthesis error")
            # Yield 3 incremental 48 kHz chunks (4800 samples = 100 ms each -> 1600 samples = 5 frames of 20ms at 16kHz)
            for idx in range(3):
                if cancel_event is not None and cancel_event.is_set():
                    return
                yield resample_pcm(np.full(4800, 0.2, dtype=np.float32), 48000, 16000)
                if idx == 1 and "取消測試" in text and cancel_event is not None:
                    cancel_event.set()

        def request(self, payload: dict):
            self.request_calls.append(payload)
            pcm_48k = np.full(4800, 0.25, dtype=np.float32)
            return {"ok": True, "sample_rate": 48000, "num_samples": pcm_48k.size}, pcm_48k.tobytes()

    class _RecordingParent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, dict]] = []
            self.stages: list[str] = []
            self.failures: list[tuple[dict, str]] = []
            self.playback_ended = True
            self._lock = threading.Lock()

        def put_audio_frame(self, chunk, datainfo=None) -> None:
            with self._lock:
                self.frames.append((np.asarray(chunk, dtype=np.float32), dict(datainfo or {})))

        def mark_stage_end(self, stage: str) -> None:
            self.stages.append(stage)

        def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
            self.failures.append((eventpoint, reason))

        def fragment_playback_ended(self, eventpoint: dict) -> bool:
            return self.playback_ended

    cfg = Config()
    cfg.tts.type = "bluemagpie"
    cfg.tts.variant = "v1"
    cfg.tts.ref_file = ""
    cfg.conversation.locale = "zh-TW"

    worker = _Streaming48kWorker()
    parent = _RecordingParent()
    engine = BlueMagpieTTS(cfg, parent, worker=worker)
    engine.state = State.RUNNING

    # 1. Incremental streaming emits 16 kHz / 20 ms (320-sample) frames with turn metadata
    engine.txt_to_audio(
        (
            "台灣你好，這個 feature 今天上線。",
            {"turn_id": "turn-1", "generation": 1, "fragment_sequence": 0, "locale": "zh-TW"},
        )
    )
    assert len(worker.stream_calls) == 1
    assert worker.stream_calls[0]["variant"] == "v1"
    assert worker.stream_calls[0]["locale"] == "zh-TW"
    assert len(parent.frames) == 15  # 3 * 1600 / 320 = 15 frames of 20 ms
    assert all(chunk.size == 320 and chunk.dtype == np.float32 for chunk, _ in parent.frames)
    assert parent.frames[0][1]["fragment_start"] is True
    assert parent.frames[0][1]["status"] == "start"
    assert parent.frames[-1][1]["fragment_end"] is True
    assert parent.frames[-1][1]["status"] == "end"
    assert "tts_pcm_available" in parent.stages
    assert "tts_first_pcm" in parent.stages

    # 2. Mid-fragment cancellation stops early without fragment_end
    parent.frames.clear()
    engine.txt_to_audio(
        (
            "取消測試句子",
            {"turn_id": "turn-cancel", "generation": 2, "fragment_sequence": 0},
        )
    )
    assert len(parent.frames) < 15
    assert not any(ev.get("fragment_end") for _, ev in parent.frames)

    # 3. Worker failure before audio notifies fragment failure (and re-raises in preview)
    worker.fail_next = True
    parent.frames.clear()
    engine.txt_to_audio(("會失敗", {"turn_id": "turn-fail", "generation": 3, "fragment_sequence": 0}))
    assert len(parent.failures) == 1
    assert parent.failures[0][0]["turn_id"] == "turn-fail"
    with pytest.raises(RuntimeError, match="worker synthesis error"):
        engine.txt_to_audio(("會失敗", {"preview": True}))

    # 4. process_tts honours playback barrier and flush_talk()
    worker.fail_next = False
    parent.frames.clear()
    parent.playback_ended = False
    quit_event = threading.Event()
    thread = threading.Thread(target=engine.process_tts, args=(quit_event,), daemon=True)
    thread.start()
    try:
        engine.put_msg_txt("背景執行緒測試", {"turn_id": "turn-bg", "generation": 4, "fragment_sequence": 0})
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            with parent._lock:
                if any(ev.get("fragment_end") for _, ev in parent.frames):
                    break
            time.sleep(0.01)
        assert engine.has_pending_work() is True
        parent.playback_ended = True
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and engine.has_pending_work():
            time.sleep(0.01)
        assert engine.has_pending_work() is False
    finally:
        quit_event.set()
        thread.join(timeout=2.0)

    # 5. synthesize_wav_bytes returns valid 16 kHz mono 16-bit PCM WAV bytes
    wav_bytes = synthesize_wav_bytes("試聽測試", config=cfg, worker=worker)
    assert wav_bytes[:4] == b"RIFF"
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.getnframes() > 0


def test_bluemagpie_custom_voice_centroid_caching_and_server_shutdown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import io
    import sys
    import types
    import wave
    import numpy as np
    from src.config.schema import Config
    from src.tts import voice_store
    from src.tts.base import State
    from src.tts.engines.bluemagpie import (
        BlueMagpieTTS,
        extract_custom_voice_centroid,
        shutdown_bluemagpie_tts,
        unload_bluemagpie_tts,
    )

    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else tmp_path)

    # Create a 4s mono 24kHz WAV in voice_store
    buf = io.BytesIO()
    pcm = (np.sin(np.linspace(0, 200 * np.pi, 24000 * 4)) * 10000).astype("<i2")
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(pcm.tobytes())
    saved = voice_store.save_voice("taiwan_host", buf.getvalue(), label="台灣主持人")
    assert saved["has_centroid"] is False

    # Worker extract_centroid + caching test using fake torch & bluemagpie
    worker_mod = _load_bluemagpie_worker_module()
    extract_calls: list[str] = []
    saved_centroids: dict[str, list[float]] = {}

    class _FakeTensor:
        def __init__(self, data) -> None:
            self._arr = np.asarray(data, dtype=np.float32)

        @property
        def ndim(self) -> int:
            return self._arr.ndim

        @property
        def shape(self):
            return self._arr.shape

        def detach(self):
            return self

        def to(self, **_kw):
            return self

        def squeeze(self, axis: int):
            return _FakeTensor(np.squeeze(self._arr, axis=axis))

        def contiguous(self):
            return self

        def all(self) -> bool:
            return bool(self._arr.all())

    fake_torch = types.SimpleNamespace(
        Tensor=_FakeTensor,
        float32=np.float32,
        as_tensor=lambda x, dtype=None: _FakeTensor(x),
        isfinite=lambda t: _FakeTensor(np.isfinite(t._arr)),
        save=lambda tensor, path: Path(path).write_bytes(tensor._arr.tobytes()),
        load=lambda path, map_location=None, weights_only=True: _FakeTensor(
            np.frombuffer(Path(path).read_bytes(), dtype=np.float32).copy()
        ),
        cuda=types.SimpleNamespace(is_available=lambda: False, empty_cache=lambda: None),
    )

    def _fake_extract_centroid(wav_path: str):
        extract_calls.append(wav_path)
        vec = np.linspace(0.01, 0.99, 192, dtype=np.float32)
        saved_centroids[wav_path] = vec.tolist()
        return _FakeTensor(vec)

    fake_bluemagpie = types.SimpleNamespace(
        BlueMagpieModel=types.SimpleNamespace(
            from_local=lambda model_dir, **kw: types.SimpleNamespace(
                sample_rate=48000,
                generate_streaming=lambda **gkw: iter([np.full(480, 0.1, dtype=np.float32)]),
            )
        ),
        extract_speaker_centroid=_fake_extract_centroid,
        speaker_embedding_from_wav=lambda *a, **kw: None,
    )
    fake_transformers = types.SimpleNamespace(PreTrainedTokenizerFast=lambda tokenizer_file: object())
    model_dir = tmp_path / "hf_v1"
    model_dir.mkdir()
    (model_dir / "tokenizer.json").write_text("{}", encoding="utf-8")
    fake_hf_hub = types.SimpleNamespace(
        snapshot_download=lambda repo_id, **kw: str(model_dir),
        get_token=lambda: None,
    )

    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "bluemagpie", fake_bluemagpie)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hf_hub)

    pool = worker_mod._BlueMagpiePool(device="cpu")

    class _DirectBridgeWorker:
        def request(self, payload: dict):
            if payload["cmd"] == "extract_centroid":
                c, saved_path = pool.extract_centroid(
                    payload["wav_path"],
                    centroid_path=payload["centroid_path"],
                )
                return {"ok": True, "dim": int(c.shape[0]), "centroid_path": str(saved_path)}, b""
            if payload["cmd"] == "unload":
                return {"ok": True, "unloaded": pool.unload()}, b""
            raise AssertionError(payload)

        def stream_synthesize(
            self,
            text: str,
            *,
            variant: str = "v1",
            locale: str = "zh-TW",
            voice: str = "",
            ref_wav: str | None = None,
            centroid_path: str | None = None,
            speed: float = 1.0,
            cancel_event=None,
        ):
            for chunk in pool.iter_stream(
                text,
                variant=variant,
                locale=locale,
                voice=voice,
                ref_wav=ref_wav,
                centroid_path=centroid_path,
                speed=speed,
            ):
                yield chunk[:160]

    bridge = _DirectBridgeWorker()
    centroid_path = extract_custom_voice_centroid("taiwan_host", worker=bridge)
    assert centroid_path.is_file()
    assert centroid_path == voice_store.resolve_centroid_path("taiwan_host", must_exist=True)
    assert len(extract_calls) == 1
    assert voice_store.get_voice("taiwan_host")["has_centroid"] is True

    # Calling extract_custom_voice_centroid again uses cached centroid.pt without re-extracting
    extract_custom_voice_centroid("taiwan_host", worker=bridge)
    assert len(extract_calls) == 1

    # Synthesizing with BlueMagpieTTS loads cached centroid.pt without re-extracting
    cfg = Config()
    cfg.tts.type = "bluemagpie"
    cfg.tts.variant = "v1"
    cfg.tts.ref_file = "taiwan_host"
    cfg.conversation.locale = "zh-TW"
    parent = types.SimpleNamespace(frames=[], put_audio_frame=lambda *a, **kw: parent.frames.append(a))
    engine = BlueMagpieTTS(cfg, parent, worker=bridge)
    engine.state = State.RUNNING
    engine.txt_to_audio(("歡迎光臨", {"turn_id": "t-voice", "generation": 1, "fragment_sequence": 0}))
    assert len(extract_calls) == 1
    assert len(parent.frames) >= 1

    # Unload helper sends unload command
    assert unload_bluemagpie_tts(worker=bridge) is True
    assert pool.active_variant is None

    # Verify src/server/server.py on_shutdown invokes shutdown_bluemagpie_tts()
    from src.server import server as server_mod

    shutdown_calls: list[bool] = []
    monkeypatch.setattr("src.tts.engines.bluemagpie.shutdown_bluemagpie_tts", lambda: shutdown_calls.append(True))
    monkeypatch.setattr("src.tts.engines.edge.shutdown_edge_tts", lambda: None)
    monkeypatch.setattr(server_mod, "shutdown_llama_server", lambda: None)
    monkeypatch.setattr(server_mod, "close_knowledge_service", lambda: None)
    monkeypatch.setattr(server_mod.scene_service, "close", lambda: None)
    monkeypatch.setattr(server_mod.routing_clients, "close", lambda: None)
    monkeypatch.setattr("src.server.routes.webrtc.close_sessions", lambda: asyncio.sleep(0))

    asyncio.run(server_mod.on_shutdown(None))
    assert shutdown_calls == [True]
    shutdown_bluemagpie_tts()


def test_bluemagpie_worker_client_real_subprocess_ipc_roundtrip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import sys
    import wave
    import numpy as np
    from src.config.schema import Config
    from src.tts import voice_store
    from src.tts.base import State
    from src.tts.engines.bluemagpie import (
        BlueMagpieTTS,
        _BlueMagpieWorkerClient,
        extract_custom_voice_centroid,
        unload_bluemagpie_tts,
    )

    fake_site = tmp_path / "fake_site"
    fake_site.mkdir()
    model_dir = tmp_path / "fake_model"
    model_dir.mkdir()
    (model_dir / "tokenizer.json").write_text("{}", encoding="utf-8")

    (fake_site / "bluemagpie.py").write_text(
        """
import numpy as np
import torch

class BlueMagpieModel:
    @classmethod
    def from_local(cls, model_dir, *, tokenizer=None, training=False, device="cpu"):
        inst = cls()
        inst.sample_rate = 48000
        return inst

    def generate_streaming(self, **kwargs):
        centroid = kwargs.get("speaker_centroid")
        amp = 0.3 if centroid is not None else 0.1
        yield np.full(2400, amp, dtype=np.float32)
        yield np.full(2400, amp, dtype=np.float32)

def extract_speaker_centroid(wav_path):
    return torch.ones(192, dtype=torch.float32)

def speaker_embedding_from_wav(wav_path, device="cpu"):
    return torch.ones(192, dtype=torch.float32)
""".lstrip(),
        encoding="utf-8",
    )
    (fake_site / "transformers.py").write_text(
        """
class PreTrainedTokenizerFast:
    def __init__(self, tokenizer_file):
        self.tokenizer_file = tokenizer_file
""".lstrip(),
        encoding="utf-8",
    )
    (fake_site / "huggingface_hub.py").write_text(
        f"""
def snapshot_download(repo_id, *, local_files_only=False):
    if local_files_only:
        raise FileNotFoundError("not cached")
    return {str(model_dir)!r}

def get_token():
    return None
""".lstrip(),
        encoding="utf-8",
    )

    voices_dir = tmp_path / "voices"
    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else voices_dir)

    buf = io.BytesIO()
    pcm = (np.sin(np.linspace(0, 100 * np.pi, 24000 * 4)) * 10000).astype("<i2")
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(pcm.tobytes())
    voice_store.save_voice("studio_tw", buf.getvalue(), label="攝影棚女聲")

    monkeypatch.setenv("NOVA_BLUEMAGPIE_PYTHON", sys.executable)
    monkeypatch.setenv("NOVA_BLUEMAGPIE_DEVICE", "cpu")
    monkeypatch.setenv("PYTHONPATH", f"{fake_site}{os.pathsep}{os.environ.get('PYTHONPATH', '')}".strip(os.pathsep))
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGING_FACE_HUB_TOKEN", raising=False)

    client = _BlueMagpieWorkerClient()
    try:
        ping_hdr, _ = client.request({"cmd": "ping"})
        assert ping_hdr["ok"] is True
        assert ping_hdr["loaded"] is False

        cpath = extract_custom_voice_centroid("studio_tw", worker=client)
        assert cpath.is_file()

        cfg = Config()
        cfg.tts.type = "bluemagpie"
        cfg.tts.variant = "v1"
        cfg.tts.ref_file = "studio_tw"
        cfg.conversation.locale = "zh-TW"

        frames: list[tuple[np.ndarray, dict]] = []
        parent = SimpleNamespace(put_audio_frame=lambda chunk, info=None: frames.append((chunk, dict(info or {}))))
        engine = BlueMagpieTTS(cfg, parent, worker=client)
        engine.state = State.RUNNING
        engine.txt_to_audio(("台灣今天天氣真好。", {"turn_id": "t-ipc", "generation": 1, "fragment_sequence": 0}))

        # 2 * 2400 @ 48kHz = 1600 @ 16kHz -> 5 frames of 320 samples (or trimmed >=1 frames)
        assert len(frames) >= 1
        assert all(chunk.size == 320 for chunk, _ in frames)
        assert frames[-1][1]["fragment_end"] is True

        # v2 without HF_TOKEN raises clear actionable error across IPC
        with pytest.raises(RuntimeError, match="HF_TOKEN"):
            client.request({"cmd": "prewarm", "variant": "v2", "locale": "zh-TW"})

        assert unload_bluemagpie_tts(worker=client) is True
        ping_after, _ = client.request({"cmd": "ping"})
        assert ping_after["loaded"] is False
    finally:
        client.close()


def test_bluemagpie_rejects_missing_custom_voice_and_works_in_locale_router(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import numpy as np
    from src.config.schema import Config
    from src.tts import voice_store
    from src.tts.base import State
    from src.tts.engines.bluemagpie import BlueMagpieTTS
    from src.tts.factory import create_tts_engine
    from src.tts.router import LocaleRoutingTTS

    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else tmp_path)

    class _FailIfCalledWorker:
        def stream_synthesize(self, *a, **kw):
            raise AssertionError("worker should not be called for missing custom voice")
            yield from ()

    failures: list[tuple[dict, str]] = []
    parent = SimpleNamespace(
        frames=[],
        put_audio_frame=lambda chunk, info=None: parent.frames.append((chunk, info)),
        notify_fragment_synthesis_failed=lambda ev, reason: failures.append((ev, reason)),
    )

    cfg = Config()
    cfg.tts.type = "bluemagpie"
    cfg.tts.variant = "v1"
    cfg.tts.ref_file = "nonexistent_custom_voice"
    cfg.conversation.locale = "zh-TW"

    engine = BlueMagpieTTS(cfg, parent, worker=_FailIfCalledWorker())
    engine.state = State.RUNNING
    engine.txt_to_audio(("你好", {"turn_id": "t-missing", "generation": 1, "fragment_sequence": 0}))
    assert len(failures) == 1
    assert failures[0][0]["turn_id"] == "t-missing"

    with pytest.raises(voice_store.VoiceStoreError):
        engine.synthesize_pcm("你好")

    # LocaleRoutingTTS routes zh-TW override to real BlueMagpieTTS
    router_cfg = Config()
    router_cfg.tts.type = "edgetts"
    router_cfg.tts.locale_overrides = {"zh-TW": {"type": "bluemagpie", "variant": "v2"}}
    router_cfg.conversation.locale = "zh-TW"
    router = create_tts_engine("edgetts", router_cfg, parent)
    assert isinstance(router, LocaleRoutingTTS)
    from src.config.locale import EffectiveTTSSpec

    child = router._get_or_create_engine(
        EffectiveTTSSpec(
            locale="zh-TW",
            type="bluemagpie",
            variant="v2",
            overridden=True,
            ref_file="",
            has_explicit_ref=False,
        )
    )
    assert isinstance(child, BlueMagpieTTS)


def test_bluemagpie_empty_audio_notifies_and_raises_and_flush_talk_cancels_worker() -> None:
    import threading
    import numpy as np
    from src.config.schema import Config
    from src.tts.base import State
    from src.tts.engines.bluemagpie import BlueMagpieTTS

    class _EmptyThenInterruptWorker:
        def __init__(self) -> None:
            self.cancelled_ids: list[str] = []
            self.mode = "empty"
            self.engine_ref = None

        def cancel(self, req_id: str) -> None:
            self.cancelled_ids.append(req_id)

        def stream_synthesize(self, text: str, *, on_req_id=None, **kwargs):
            if callable(on_req_id):
                on_req_id("bm-req-42")
            if self.mode == "empty":
                return
                yield  # pragma: no cover
            yield np.full(1600, 0.25, dtype=np.float32)
            assert self.engine_ref is not None
            self.engine_ref.flush_talk()
            yield np.full(1600, 0.25, dtype=np.float32)

    failures: list[tuple[dict, str]] = []
    frames: list[tuple[np.ndarray, dict]] = []
    parent = SimpleNamespace(
        put_audio_frame=lambda chunk, info=None: frames.append((chunk, dict(info or {}))),
        notify_fragment_synthesis_failed=lambda ev, reason: failures.append((dict(ev), str(reason))),
    )

    cfg = Config()
    cfg.tts.type = "bluemagpie"
    cfg.tts.variant = "v1"
    cfg.conversation.locale = "zh-TW"

    worker = _EmptyThenInterruptWorker()
    engine = BlueMagpieTTS(cfg, parent, worker=worker)
    worker.engine_ref = engine
    engine.state = State.RUNNING

    # 1. Empty audio in normal mode notifies with exact message once
    engine.txt_to_audio(("空音訊", {"turn_id": "t-empty", "generation": 1, "fragment_sequence": 0}))
    assert len(failures) == 1
    assert failures[0][0]["turn_id"] == "t-empty"
    assert failures[0][1] == "BlueMagpie-TTS 未產生音訊"

    # 2. Empty audio in preview mode raises RuntimeError("BlueMagpie-TTS 未產生音訊")
    with pytest.raises(RuntimeError, match="BlueMagpie-TTS 未產生音訊"):
        engine.txt_to_audio(("空音訊", {"preview": True}))

    # 3. flush_talk() immediately invokes worker.cancel(req_id)
    worker.mode = "interrupt"
    frames.clear()
    engine.txt_to_audio(("中斷測試", {"turn_id": "t-cancel", "generation": 2, "fragment_sequence": 0}))
    assert worker.cancelled_ids == ["bm-req-42"]
    assert not any(ev.get("fragment_end") for _, ev in frames)


def test_bluemagpie_iter_stream_marks_variant_warmed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types
    import numpy as np

    worker_mod = _load_bluemagpie_worker_module()
    synth_calls: list[str] = []

    class _FakeModel:
        sample_rate = 48000

        def generate_streaming(self, **kwargs):
            synth_calls.append(str(kwargs.get("target_text")))
            yield np.full(480, 0.1, dtype=np.float32)

    model_dir = tmp_path / "hf_v1"
    model_dir.mkdir()
    (model_dir / "tokenizer.json").write_text("{}", encoding="utf-8")

    monkeypatch.setitem(
        sys.modules,
        "bluemagpie",
        types.SimpleNamespace(
            BlueMagpieModel=types.SimpleNamespace(from_local=lambda *a, **kw: _FakeModel()),
            extract_speaker_centroid=lambda *a, **kw: None,
            speaker_embedding_from_wav=lambda *a, **kw: None,
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        types.SimpleNamespace(PreTrainedTokenizerFast=lambda tokenizer_file: object()),
    )
    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        types.SimpleNamespace(snapshot_download=lambda *a, **kw: str(model_dir), get_token=lambda: None),
    )

    pool = worker_mod._BlueMagpiePool(device="cpu")
    chunks = list(pool.iter_stream("試聽測試", variant="v1", locale="zh-TW"))
    assert len(chunks) == 1
    assert len(synth_calls) == 1
    # Subsequent prewarm hits cache without running a redundant synthesis
    assert pool.prewarm("v1") is True
    assert len(synth_calls) == 1







