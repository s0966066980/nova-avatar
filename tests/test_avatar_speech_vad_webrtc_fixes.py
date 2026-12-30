# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for Ticket 03: avatar, speech, VAD, WebRTC, and proximity fixes."""

from __future__ import annotations

import ast
import asyncio
import io
import json
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import torch

from src.config.schema import Config
from src.tts.base import BaseTTS, State
from src.tts.engines.google import GoogleCloudTTS
from src.tts.engines.melo import MeloTTS, _MeloWorkerClient
from src.tts.router import LocaleRoutingTTS
from src.vad.audio import to_mono_int16
from src.vad.base import to_int16
from src.vad.engines.silero import SileroVAD
from src.vad.service import preprocess_audio_bytes
from src.avatars.mouth_quality import QualityError, normalize_quality
from src.avatars.base import BaseAvatar
from src.avatars.musetalk.audio_stream_handler import MuseAudioStreamHandler
from src.avatars.musetalk.utils import blending, preprocessing
from src.avatars import catalog, weights
from src.utils.webrtc import HumanPlayer, VIDEO_PTIME
from src.vision.proximity import ProximityService

PROJECT_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# 1. WebRTC
# ---------------------------------------------------------------------------

def test_webrtc_uses_project_logger_and_drops_dead_imports():
    source = (PROJECT_ROOT / "src" / "utils" / "webrtc.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imports.add(node.module)
            for alias in node.names:
                imports.add(f"{node.module}.{alias.name}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)

    assert "src.utils.logging" in imports
    assert "src.utils.logging.logger" in imports
    assert "logger" not in imports
    assert "json" not in imports
    assert "typing.Dict" not in imports
    assert "av.VideoFrame" not in imports
    assert "logging.basicConfig" not in source


def test_human_player_prepare_speech_start_preserves_tagged_video_frame():
    async def _run():
        player = HumanPlayer(None)
        dummy_audio = object()
        dummy_video = object()
        # 4 idle audio frames (80ms > 40ms runway)
        for _ in range(4):
            player.audio._queue.put_nowait((dummy_audio, None))
        # First video frame is tagged spoken speech; second is idle.
        player.video._queue.put_nowait((dummy_video, {"turn_id": "t1"}))
        player.video._queue.put_nowait((object(), None))

        await player.prepare_speech_start()
        assert player.video._queue.qsize() == 2
        assert player.video._queue._queue[0][1] == {"turn_id": "t1"}

    asyncio.run(_run())


def test_human_player_stop_does_not_block_event_loop():
    class _SlowContainer:
        def render(self, quit_event, loop, audio_track, video_track):
            time.sleep(0.5)

    async def _run():
        player = HumanPlayer(_SlowContainer())
        player._start(player.audio)
        start = time.monotonic()
        player._stop(player.audio)
        elapsed = time.monotonic() - start
        assert elapsed < 0.25

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 2. TTS fixes
# ---------------------------------------------------------------------------

def test_locale_routing_tts_caches_separate_engines_per_locale_and_ref_file():
    created: list[tuple[str, str, str, str]] = []

    class _StubTTS(BaseTTS):
        def txt_to_audio(self, msg):
            pass

    def _factory(engine_type, child_config, parent):
        created.append((
            engine_type,
            child_config.tts.variant,
            child_config.conversation.locale,
            child_config.tts.ref_file,
        ))
        return _StubTTS(child_config, parent)

    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "googletts", "ref_file": "cmn-TW-Standard-A"},
        "en-US": {"type": "googletts", "ref_file": "en-US-Standard-A"},
    }
    router = LocaleRoutingTTS(cfg, parent=MagicMock(), engine_factory=_factory)

    router.txt_to_audio(("你好", {"locale": "zh-TW", "turn_id": "t1"}))
    router.txt_to_audio(("Hello", {"locale": "en-US", "turn_id": "t2"}))

    assert len(created) == 2
    assert created[0] == ("googletts", "", "zh-TW", "cmn-TW-Standard-A")
    assert created[1] == ("googletts", "", "en-US", "en-US-Standard-A")


def test_locale_routing_tts_gated_prefetch_respects_cancel_for_non_sink_child():
    class _LegacyChild(BaseTTS):
        def txt_to_audio(self, msg):
            _text, ev = msg
            self.parent.put_audio_frame(np.zeros(320, dtype=np.float32), dict(ev))

    parent = MagicMock()
    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.conversation.locale = "zh-TW"
    router = LocaleRoutingTTS(
        cfg,
        parent=parent,
        engine_factory=lambda _t, c, p: _LegacyChild(c, p),
    )

    from src.tts.router import _RouterGatedFrameSink
    sink = _RouterGatedFrameSink(parent)
    cancel_event = threading.Event()
    router._synthesize_to_sink(("你好", {"locale": "zh-TW", "turn_id": "t1"}), sink, cancel_event)
    # Must be buffered inside gated sink, NOT pushed straight to parent!
    parent.put_audio_frame.assert_not_called()
    sink.release()
    parent.put_audio_frame.assert_called_once()


def test_google_tts_resolve_voice_honors_event_locale():
    cfg = Config()
    cfg.tts.type = "googletts"
    cfg.tts.ref_file = ""
    cfg.conversation.locale = "zh-TW"
    cfg.conversation.voice_zh_tw = "cmn-TW-Wavenet-A"
    cfg.conversation.voice_en_us = "en-US-Neural2-F"
    engine = GoogleCloudTTS(cfg, parent=MagicMock())

    voice, lang = engine._resolve_voice({"locale": "en-US"})
    assert voice == "en-US-Neural2-F"
    assert lang == "en-US"


def test_base_tts_wait_for_fragment_playback_end_exits_on_quit_event():
    class _DummyTTS(BaseTTS):
        def txt_to_audio(self, msg):
            pass

    parent = MagicMock()
    parent.fragment_playback_ended.return_value = False
    tts = _DummyTTS(Config(), parent)
    quit_event = threading.Event()
    quit_event.set()

    start = time.monotonic()
    tts._wait_for_fragment_playback_end({"turn_id": "t1"}, quit_event=quit_event)
    assert time.monotonic() - start < 0.2


def test_melo_has_pending_work_reflects_super_and_worker_app_error_keeps_proc():
    parent = MagicMock()
    worker = MagicMock()
    tts = MeloTTS(Config(), parent, worker=worker)

    tts.put_msg_txt("你好", {"turn_id": "t1"})
    assert tts.has_pending_work() is True

    # Worker app error (ok=False JSON response) must NOT kill subprocess
    fake_stdin = io.BytesIO()
    fake_stdout = io.BytesIO(json.dumps({"ok": False, "error": "bad text"}).encode() + b"\n")
    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_proc.stdin = fake_stdin
    fake_proc.stdout = fake_stdout

    client = _MeloWorkerClient()
    client._proc = fake_proc
    with pytest.raises(RuntimeError, match="bad text"):
        client.request({"cmd": "synthesize", "text": "x", "voice": "ZH", "speed": 1.0})
    assert client._proc is fake_proc
    fake_proc.terminate.assert_not_called()
    fake_proc.kill.assert_not_called()


def test_melo_close_unlocked_waits_and_closes_pipes_after_kill():
    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_proc.wait.side_effect = [subprocess.TimeoutExpired("cmd", 3), 0]
    fake_stdin = MagicMock()
    fake_stdout = MagicMock()
    fake_proc.stdin = fake_stdin
    fake_proc.stdout = fake_stdout

    client = _MeloWorkerClient()
    client._proc = fake_proc
    client.close_unlocked()

    fake_proc.kill.assert_called_once()
    assert fake_proc.wait.call_count == 2
    fake_stdin.close.assert_called_once()
    fake_stdout.close.assert_called_once()


# ---------------------------------------------------------------------------
# 3. VAD & ASR fixes
# ---------------------------------------------------------------------------

def test_to_int16_and_to_mono_int16_preserve_stereo_int16_scale():
    stereo = np.array([[100, 100], [-200, -200]], dtype=np.int16)
    expected = np.array([100, -200], dtype=np.int16)
    np.testing.assert_array_equal(to_int16(stereo), expected)
    np.testing.assert_array_equal(to_mono_int16(stereo), expected)


def test_silero_onnx_keeps_tensor_on_cpu_when_device_is_cuda():
    vad = SileroVAD(sample_rate=16000, use_onnx=True, device="cuda")
    seen_devices = []

    def _fake_model(tensor, sr):
        seen_devices.append(tensor.device.type)
        return torch.tensor([0.75])

    vad.model = _fake_model
    prob = vad._speech_prob(np.zeros(512, dtype=np.int16))
    assert prob == pytest.approx(0.75)
    assert seen_devices == ["cpu"]


def test_preprocess_audio_bytes_serializes_shared_vad():
    active = 0
    max_active = 0
    counter_lock = threading.Lock()

    class _FakeVAD:
        sample_rate = 16000
        frame_samples = 512

        def reset(self):
            nonlocal active, max_active
            with counter_lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.05)
            with counter_lock:
                active -= 1

    def _fake_detect(_vad, _pcm, **_kw):
        time.sleep(0.05)
        return []

    cfg = SimpleNamespace(enabled=True, type="silero", sample_rate=16000)
    with patch("src.vad.service.decode_audio", return_value=np.zeros(1600, dtype=np.int16)), \
         patch("src.vad.service.get_vad_engine_from_config", return_value=_FakeVAD()), \
         patch("src.vad.service.detect_speech_segments", side_effect=_fake_detect):
        t1 = threading.Thread(target=preprocess_audio_bytes, args=(b"a", cfg))
        t2 = threading.Thread(target=preprocess_audio_bytes, args=(b"b", cfg))
        t1.start()
        t2.start()
        t1.join(timeout=2)
        t2.join(timeout=2)

    assert max_active == 1


def test_base_asr_unlinks_temp_wav_when_sf_write_fails():
    from src.asr.base import BaseASR

    class _DummyASR(BaseASR):
        def _load_model(self):
            pass

        def _transcribe(self, audio_path):
            return {"text": ""}

    asr = _DummyASR()
    created_paths: list[Path] = []
    real_mkstemp = __import__("tempfile").mkstemp

    def _track_mkstemp(suffix=""):
        fd, path = real_mkstemp(suffix=suffix)
        created_paths.append(Path(path))
        return fd, path

    # Build minimal valid wav bytes so sf.read succeeds
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, np.zeros(1600, dtype=np.float32), 16000, format="WAV")
    wav_bytes = buf.getvalue()

    with patch("src.asr.base.tempfile.mkstemp", side_effect=_track_mkstemp), \
         patch("src.asr.base.sf.write", side_effect=OSError("disk full")):
        path = asr._save_temp_audio(wav_bytes)
        Path(path).unlink(missing_ok=True)

    # The failed .wav temp file must have been unlinked.
    wav_temps = [p for p in created_paths if p.suffix == ".wav"]
    assert len(wav_temps) == 1
    assert not wav_temps[0].exists()


# ---------------------------------------------------------------------------
# 4. Avatar & Proximity fixes
# ---------------------------------------------------------------------------

def test_mouth_quality_rejects_nan_and_inf():
    with pytest.raises(QualityError):
        normalize_quality({"mouth_sharpen": float("nan")})
    with pytest.raises(QualityError):
        normalize_quality({"mouth_sharpen": float("inf")})
    with pytest.raises(QualityError):
        normalize_quality({"mouth_sharpen": float("-inf")})


def test_base_avatar_lazy_recording_init_and_subprocess_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    avatar = BaseAvatar.__new__(BaseAvatar)
    avatar.config = SimpleNamespace(sessionid=42)
    avatar.recording = False
    avatar._record_video_pipe = None
    avatar._record_audio_pipe = None
    avatar._record_lock = threading.Lock()
    avatar.width = 0
    avatar.height = 0

    video_pipe = MagicMock()
    video_pipe.pid = 101
    audio_pipe = MagicMock()
    audio_pipe.pid = 102

    with patch("src.avatars.base.subprocess.Popen", side_effect=[video_pipe, audio_pipe]) as popen, \
         patch("src.avatars.base.subprocess.run") as sub_run:
        avatar.start_recording()
        assert avatar._record_video_pipe is None

        # Audio arriving before first video frame must NOT crash
        avatar.record_audio_data(np.zeros(320, dtype=np.int16))
        audio_pipe.stdin.write.assert_not_called()

        # First video frame triggers lazy pipe init and writes bytes
        frame = np.zeros((48, 64, 3), dtype=np.uint8)
        avatar.record_video_data(frame)
        assert popen.call_count == 2
        video_pipe.stdin.write.assert_called_once_with(frame.tobytes())

        avatar.stop_recording()
        sub_run.assert_called_once()
        args = sub_run.call_args[0][0]
        assert isinstance(args, list)
        assert args[0] == "ffmpeg"


def test_muse_audio_stream_handler_does_not_allocate_mp_queue():
    cfg = Config()
    with patch("src.avatars.audio_stream_handler.mp.Queue", side_effect=AssertionError("mp.Queue should not be allocated")):
        handler = MuseAudioStreamHandler(cfg, parent=MagicMock(), audio_processor=MagicMock())
    assert handler.queue is not None
    assert handler.feat_queue is not None
    assert handler.output_queue is not None


def test_blending_guards_none_mask_image():
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    with patch("src.avatars.musetalk.utils.blending.face_seg", return_value=None):
        with pytest.raises(ValueError, match="mask"):
            blending.get_image_prepare_material(img, (10, 10, 50, 50), fp=MagicMock())


def test_preprocessing_release_face_detector_clears_cache():
    preprocessing._face_detector.cache_clear()
    fake_det = MagicMock()
    with patch.object(preprocessing, "SFDDetector", return_value=fake_det):
        det1 = preprocessing._face_detector()
        assert det1 is fake_det
    preprocessing.release_face_detector()
    assert preprocessing._face_detector.cache_info().currsize == 0


def test_weights_and_catalog_reject_symlinks(tmp_path, monkeypatch):
    # weights.install_weights rejects symlink target
    w_root = tmp_path / "weights"
    w_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = w_root / "evil"
    link.symlink_to(outside)
    monkeypatch.setattr(weights, "weights_root", lambda: w_root)
    with pytest.raises(ValueError):
        weights.delete_weights("evil")
    with pytest.raises(ValueError):
        weights.weights_files("evil")

    # catalog.list_avatar_characters skips symlink dirs
    a_root = tmp_path / "avatars"
    a_root.mkdir()
    real_av = tmp_path / "real_av"
    real_av.mkdir()
    (real_av / "latents.pt").write_bytes(b"x")
    (real_av / "mask").mkdir()
    (a_root / "musetalk_link").symlink_to(real_av)
    monkeypatch.setattr(catalog, "avatars_root", lambda: a_root)
    assert catalog.list_avatar_characters() == []


def test_proximity_uses_private_cache_dir_not_world_writable_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr("src.vision.proximity.get_cache_dir", lambda: tmp_path / "cache")
    svc = ProximityService()
    assert str(svc._preview_path).startswith(str(tmp_path / "cache"))
    assert "nova_proximity_preview.jpg" not in str(svc._preview_path.parent)
    assert str(svc._preview_path) != "/tmp/nova_proximity_preview.jpg"


def test_magpie_and_proximity_close_wait_and_close_pipes_after_kill():
    from src.tts.engines.magpie import _MagpieWorkerClient

    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_proc.wait.side_effect = [subprocess.TimeoutExpired("cmd", 3), 0]
    fake_proc.stdin = MagicMock()
    fake_proc.stdout = MagicMock()
    client = _MagpieWorkerClient()
    client._proc = fake_proc
    client.close_unlocked()
    fake_proc.kill.assert_called_once()
    assert fake_proc.wait.call_count == 2
    fake_proc.stdin.close.assert_called_once()
    fake_proc.stdout.close.assert_called_once()

    svc = ProximityService()
    prox_proc = MagicMock()
    prox_proc.poll.return_value = None
    prox_proc.wait.side_effect = [subprocess.TimeoutExpired("cmd", 3), 0]
    prox_proc.stdout = MagicMock()
    svc._proc = prox_proc
    svc._stop_unlocked()
    prox_proc.kill.assert_called_once()
    assert prox_proc.wait.call_count == 2
    prox_proc.stdout.close.assert_called_once()


def test_melo_sanitizes_empty_audio_preview_raises_and_flush_cancels_active_req():
    parent = MagicMock()
    worker = MagicMock()
    worker.stream_synthesize.return_value = iter([])
    tts = MeloTTS(Config(), parent, worker=worker)

    # Empty / emoji-only text -> sanitized to empty -> emits tts_empty_audio
    tts.txt_to_audio(("😀", {"turn_id": "t-empty", "generation": 1, "fragment_sequence": 0}))
    parent.notify_fragment_synthesis_failed.assert_called_once_with(
        {"turn_id": "t-empty", "generation": 1, "fragment_sequence": 0},
        "tts_empty_audio",
    )

    # Preview failure re-raises instead of swallowing
    worker.stream_synthesize.side_effect = RuntimeError("worker boom")
    with pytest.raises(RuntimeError, match="worker boom"):
        tts.txt_to_audio(("你好", {"preview": True}))

    # flush_talk cancels active req_id on worker
    tts._current_job = {
        "cancel_event": threading.Event(),
        "sink": MagicMock(),
        "req_id": "melo-99",
    }
    tts.flush_talk()
    worker.cancel.assert_called_once_with("melo-99")


def test_musetalk_load_model_respects_cpu_dtype():
    from src.avatars.musetalk import avatar as mt_avatar

    fake_vae = SimpleNamespace(vae=MagicMock())
    fake_vae.vae.to.return_value = fake_vae.vae
    fake_unet = SimpleNamespace(model=MagicMock())
    fake_unet.model.to.return_value = fake_unet.model
    with patch.object(mt_avatar.torch.cuda, "is_available", return_value=False), \
         patch.object(mt_avatar.torch, "device", return_value=torch.device("cpu")), \
         patch.object(mt_avatar, "load_sd_vae_model", return_value=fake_vae) as mock_vae, \
         patch.object(mt_avatar, "load_unet_model", return_value=fake_unet) as mock_unet, \
         patch.object(mt_avatar, "Audio2Feature", return_value=MagicMock()):
        _vae, _unet, pe, _ts, _ap = mt_avatar.load_model()

    assert mock_vae.call_args.kwargs.get("use_float16") is False
    assert mock_unet.call_args.kwargs.get("use_float16") is False
    assert next(pe.buffers()).dtype == torch.float32


def test_avatar_builder_releases_capture_and_skips_missing_frames_consistently():
    source = (PROJECT_ROOT / "src" / "avatars" / "builder.py").read_text(encoding="utf-8")
    assert "finally:" in source
    assert "cap.release()" in source
    assert "kept" in source


def test_record_data_handles_broken_pipe_without_crashing_render_thread():
    import numpy as np

    avatar = BaseAvatar.__new__(BaseAvatar)
    avatar.config = SimpleNamespace(sessionid=101)
    avatar.recording = True
    avatar.width = 4
    avatar.height = 4
    avatar._record_lock = threading.Lock()
    video_pipe = MagicMock()
    video_pipe.stdin.write.side_effect = BrokenPipeError("pipe closed")
    avatar._record_video_pipe = video_pipe
    avatar._record_audio_pipe = None

    avatar.record_video_data(np.zeros((4, 4, 3), dtype=np.uint8))
    assert avatar.recording is False

    avatar.recording = True
    audio_pipe = MagicMock()
    audio_pipe.stdin.write.side_effect = BrokenPipeError("pipe closed")
    avatar._record_audio_pipe = audio_pipe
    avatar.record_audio_data(np.zeros(160, dtype=np.int16))
    assert avatar.recording is False


def test_init_recording_pipes_cleans_up_video_pipe_when_audio_spawn_fails():
    avatar = BaseAvatar.__new__(BaseAvatar)
    avatar.config = SimpleNamespace(sessionid=99)
    avatar.recording = True
    avatar._record_video_pipe = None
    avatar._record_audio_pipe = None
    avatar._record_lock = threading.Lock()
    avatar.width = 64
    avatar.height = 48

    video_pipe = MagicMock()
    video_pipe.pid = 201
    video_pipe.stdin = MagicMock()

    with patch("src.avatars.base.subprocess.Popen", side_effect=[video_pipe, OSError("no ffmpeg")]):
        with pytest.raises(OSError, match="no ffmpeg"):
            avatar._init_recording_pipes()

    assert avatar._record_video_pipe is None
    assert avatar._record_audio_pipe is None
    video_pipe.stdin.close.assert_called_once()
    video_pipe.terminate.assert_called_once()
    video_pipe.wait.assert_called_once()


def test_stop_recording_cleans_up_partial_single_pipe(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    avatar = BaseAvatar.__new__(BaseAvatar)
    avatar.config = SimpleNamespace(sessionid=100)
    avatar.recording = True
    avatar._record_lock = threading.Lock()
    video_pipe = MagicMock()
    video_pipe.stdin = MagicMock()
    avatar._record_video_pipe = video_pipe
    avatar._record_audio_pipe = None

    with patch("src.avatars.base.subprocess.run") as sub_run:
        avatar.stop_recording()

    assert avatar.recording is False
    assert avatar._record_video_pipe is None
    assert avatar._record_audio_pipe is None
    video_pipe.stdin.close.assert_called_once()
    video_pipe.wait.assert_called_once()
    sub_run.assert_not_called()


def test_melo_worker_cancel_active_is_thread_safe_and_non_blocking():
    client = _MeloWorkerClient()
    started = threading.Event()
    release_read = threading.Event()
    cancelled: list[str] = []

    class _BlockingStdout:
        def readline(self):
            started.set()
            release_read.wait(timeout=2.0)
            return json.dumps({"ok": True, "type": "done"}).encode() + b"\n"

        def close(self):
            pass

    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_proc.stdin = io.BytesIO()
    fake_proc.stdout = _BlockingStdout()
    client._proc = fake_proc
    client.cancel = lambda req_id: cancelled.append(req_id)

    t = threading.Thread(
        target=lambda: list(client.stream_synthesize("hi", "ZH", 1.0))
    )
    t.start()
    assert started.wait(timeout=2.0)
    client.cancel_active()
    assert len(cancelled) == 1 and cancelled[0].startswith("melo-")
    release_read.set()
    t.join(timeout=2.0)
    assert client._active_req_id is None

