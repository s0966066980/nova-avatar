# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Uploads and recordings bound their work and keep it off the event loop."""

from __future__ import annotations

import asyncio
import io
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import numpy as np
import pytest
import soundfile as sf

from nova_contracts.stt import SttEngineSettings, SttPrepareRequest, Transcription
from nova_stt.adapter import InProcessSttService
from nova_render import base as avatar_base
from nova_render.adapter import create_avatar_service
from nova_render.base import BaseAvatar
from nova_core.config.schema import Config
from nova_tts.config_section import TTSConfig
from nova_core.server.routes import audio as audio_routes
from nova_core.server.speaking_avatar import SpeakingAvatar
from nova_core.server.state import state
from nova_core.vad import audio as vad_audio
from access_helpers import access_client, same_origin
from llm_fakes import FakeLlm
from tts_fakes import in_process_tts

pytestmark = pytest.mark.runtime

SESSION = 271828
BLOCK_SECONDS = 2.0


def audio_bytes(seconds: float, sample_rate: int = 16000, fmt: str = "WAV") -> bytes:
    buffer = io.BytesIO()
    samples = np.zeros(int(seconds * sample_rate), dtype=np.int16)
    sf.write(buffer, samples, sample_rate, format=fmt, subtype="PCM_16")
    return buffer.getvalue()


def audio_form(data: bytes, sessionid: int = SESSION) -> aiohttp.FormData:
    form = aiohttp.FormData()
    form.add_field("sessionid", str(sessionid))
    form.add_field("file", data, filename="clip.wav", content_type="audio/wav")
    return form


def forbid(*_args, **_kwargs):
    raise AssertionError("this must not run")


class Blocker:
    """A blocking call that records whether the loop served others while it waited."""

    def __init__(self, result=None):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.order: list[str] = []
        self.result = result

    def __call__(self, *_args, **_kwargs):
        self.entered.set()
        self.release.wait(BLOCK_SECONDS)
        self.order.append("blocking call returned")
        return self.result


async def assert_loop_serves_while_blocked(client, blocker: Blocker, request):
    """Start ``request``; while ``blocker`` holds it, another request must complete."""
    pending = asyncio.ensure_future(request)
    for _ in range(200):
        if blocker.entered.is_set():
            break
        await asyncio.sleep(0.01)
    assert blocker.entered.is_set(), "the request never reached the blocking call"
    health = await asyncio.wait_for(client.get("/health"), BLOCK_SECONDS)
    assert health.status == 200
    blocker.order.append("other request served")
    blocker.release.set()
    response = await pending
    assert blocker.order[0] == "other request served", blocker.order
    assert set(blocker.order[1:]) == {"blocking call returned"}
    return response


@pytest.fixture
def server(monkeypatch):
    config = Config()
    config.vad.enabled = False
    for name, value in dict(config=config, config_path=None, roles=None, avatar_streams={},
                            voice_sessions={}, session_roles={}, stt=None, tts=in_process_tts(),
                            avatar_service=create_avatar_service()).items():
        monkeypatch.setattr(state, name, value, raising=False)
    return config


def bare_avatar(tmp_path: Path | None = None) -> BaseAvatar:
    avatar = BaseAvatar.__new__(BaseAvatar)
    avatar.config = SimpleNamespace(sessionid=SESSION)
    avatar.sessionid = SESSION
    avatar.sample_rate = 16000
    avatar.chunk = 320
    avatar.width = avatar.height = 0
    avatar.current_record_file = None
    avatar._init_recording_state()
    avatar.frames = []
    avatar.put_audio_frame = lambda chunk, _info=None: avatar.frames.append(chunk)
    return avatar


def session_avatar(renderer: BaseAvatar) -> SpeakingAvatar:
    """The core's session avatar around a renderer, with an idle TTS stub."""
    renderer.config.tts = TTSConfig()
    idle = SimpleNamespace(has_pending_work=lambda: False)
    return SpeakingAvatar(renderer, speech=SimpleNamespace(open_channel=lambda _voice, _sink: idle))


# --- /asr ------------------------------------------------------------------


def test_asr_checks_the_session_before_decoding(server, monkeypatch):
    monkeypatch.setattr(audio_routes, "decode_audio", forbid)
    monkeypatch.setattr(sf, "read", forbid)

    async def run():
        async with access_client() as client:
            response = await client.post("/asr", data=audio_form(audio_bytes(1)))
            assert response.status == 404
    asyncio.run(run())


def test_asr_rejects_long_audio_from_its_header_without_decoding_it(server, monkeypatch):
    state.avatar_streams[SESSION] = SimpleNamespace(put_msg_txt=forbid)
    monkeypatch.setattr(state, "stt", SimpleNamespace(transcribe=forbid))
    monkeypatch.setattr(sf, "read", forbid)
    monkeypatch.setattr(sf.SoundFile, "read", forbid)
    # Ten minutes of silence compresses to a few KB of FLAC.
    clip = audio_bytes(600, sample_rate=8000, fmt="FLAC")
    assert len(clip) < 64 * 1024

    async def run():
        async with access_client() as client:
            response = await client.post("/asr", data=audio_form(clip))
            assert response.status == 413
            assert "秒" in (await response.json())["msg"]
    asyncio.run(run())


def test_asr_bounds_decoding_of_audio_without_a_duration_header(monkeypatch):
    calls = []
    real = vad_audio._decode_with_av

    def spy(data, target_sr, max_seconds=None):
        calls.append(max_seconds)
        return real(data, target_sr, max_seconds)

    monkeypatch.setattr(vad_audio, "_decode_with_soundfile", lambda *_a, **_k: None)
    monkeypatch.setattr(vad_audio, "_decode_with_av", spy)
    with pytest.raises(vad_audio.AudioTooLongError):
        vad_audio.decode_audio(audio_bytes(3), max_seconds=1)
    assert calls == [1]
    vad_audio.decode_audio(audio_bytes(0.5), max_seconds=1)


def test_asr_reuses_the_session_recognizer(server, monkeypatch):
    created = []

    class Recognizer:
        def __init__(self, settings):
            self.settings = settings

        def ensure_ready(self):
            pass

        def prewarm(self):
            pass

        def transcribe(self, _audio, *, language=None):
            return {"text": f"hello ({language})"}

    def create(settings):
        created.append(settings)
        return Recognizer(settings)

    monkeypatch.setattr(state, "llm", FakeLlm(lambda request: f"reply to {request.question.text}", speak=False))
    server.asr.language = "en"
    replies = []
    state.avatar_streams[SESSION] = SimpleNamespace(put_msg_txt=replies.append)
    state.stt = InProcessSttService(
        SttEngineSettings(engine="whisper", model_size="base", device="cuda"),
        create_engine=create)
    # A voice session (or prewarm) loads the shared recognizer like this.
    state.stt.prepare(SttPrepareRequest(warm=True))

    async def run():
        async with access_client() as client:
            for _ in range(2):
                response = await client.post("/asr", data=audio_form(audio_bytes(1)))
                body = await response.json()
                assert response.status == 200, body
                assert body["text"] == "hello (en)"
    asyncio.run(run())
    assert len(created) == 1
    assert replies == ["reply to hello (en)"] * 2


def test_asr_rejects_playlists_that_read_files_on_the_host(server, monkeypatch, tmp_path):
    # FFmpeg's concat demuxer, probed from an upload, opens files named in it.
    (tmp_path / "secret.wav").write_bytes(audio_bytes(1))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(state, "stt", SimpleNamespace(transcribe=forbid))
    state.avatar_streams[SESSION] = SimpleNamespace(put_msg_txt=forbid)
    playlist = b"ffconcat version 1.0\nfile 'secret.wav'\n"

    async def run():
        async with access_client() as client:
            response = await client.post("/asr", data=audio_form(playlist))
            assert response.status == 400
    asyncio.run(run())


def test_asr_decodes_the_upload_once_and_hands_asr_only_decoded_audio(server, monkeypatch):
    from nova_core.vad import service as vad_service

    decodes = []
    real = vad_audio._decode_with_soundfile

    def spy(*args, **kwargs):
        decodes.append(args[0][:4])
        return real(*args, **kwargs)

    monkeypatch.setattr(vad_audio, "_decode_with_soundfile", spy)
    server.vad.enabled = True
    monkeypatch.setattr(vad_service, "get_vad_engine_from_config",
                        lambda *_a, **_k: SimpleNamespace(reset=lambda: None))
    monkeypatch.setattr(vad_service, "detect_speech_segments",
                        lambda _vad, pcm, **_k: [SimpleNamespace(audio=pcm[:8000])])
    heard = []
    stt = SimpleNamespace(transcribe=lambda audio, _options: heard.append(audio) or Transcription(text=""))
    monkeypatch.setattr(state, "stt", stt)
    state.avatar_streams[SESSION] = SimpleNamespace(put_msg_txt=forbid)
    flac = audio_bytes(1, fmt="FLAC")

    async def run():
        async with access_client() as client:
            response = await client.post("/asr", data=audio_form(flac))
            assert (await response.json())["msg"] == "未識別到語音內容"
    asyncio.run(run())
    assert decodes == [b"fLaC"]
    assert heard[0][:4] == b"RIFF" and len(heard[0]) < len(audio_bytes(1))


def test_asr_without_vad_hands_asr_only_decoded_audio(server, monkeypatch):
    heard = []
    stt = SimpleNamespace(transcribe=lambda audio, _options: heard.append(audio) or Transcription(text=""))
    monkeypatch.setattr(state, "stt", stt)
    state.avatar_streams[SESSION] = SimpleNamespace(put_msg_txt=forbid)

    async def run():
        async with access_client() as client:
            response = await client.post("/asr", data=audio_form(audio_bytes(1, fmt="FLAC")))
            assert (await response.json())["msg"] == "未識別到語音內容"
    asyncio.run(run())
    assert heard[0][:4] == b"RIFF"


@pytest.mark.parametrize("stage", ["decode", "load"])
def test_asr_decodes_and_loads_the_recognizer_off_the_loop(server, monkeypatch, stage):
    # Loading the recognizer happens inside the STT service's transcribe.
    blocker = Blocker(Transcription(text="") if stage == "load" else np.zeros(16000, np.int16))
    if stage == "decode":
        monkeypatch.setattr(audio_routes, "decode_audio", blocker)
        monkeypatch.setattr(state, "stt", SimpleNamespace(
            transcribe=lambda _audio, _options: Transcription(text="")))
    else:
        monkeypatch.setattr(state, "stt", SimpleNamespace(transcribe=blocker))
    state.avatar_streams[SESSION] = SimpleNamespace(put_msg_txt=forbid)

    async def run():
        async with access_client() as client:
            response = await assert_loop_serves_while_blocked(
                client, blocker, client.post("/asr", data=audio_form(audio_bytes(1))))
            assert (await response.json())["msg"] == "未識別到語音內容"
    asyncio.run(run())


# --- /humanaudio -----------------------------------------------------------


def test_humanaudio_checks_the_session_before_decoding(server, monkeypatch):
    monkeypatch.setattr(sf, "read", forbid)

    async def run():
        async with access_client() as client:
            response = await client.post("/humanaudio", data=audio_form(audio_bytes(1)))
            assert response.status == 404
    asyncio.run(run())


def test_humanaudio_rejects_long_audio_from_its_header(server, monkeypatch):
    avatar = bare_avatar()
    state.avatar_streams[SESSION] = session_avatar(avatar)
    monkeypatch.setattr(sf, "read", forbid)
    monkeypatch.setattr(sf.SoundFile, "read", forbid)
    clip = audio_bytes(600, sample_rate=8000, fmt="FLAC")

    async def run():
        async with access_client() as client:
            response = await client.post("/humanaudio", data=audio_form(clip))
            assert response.status == 413
    asyncio.run(run())
    assert avatar.frames == []


def test_humanaudio_decodes_resamples_and_queues_audio(server):
    avatar = bare_avatar()
    state.avatar_streams[SESSION] = session_avatar(avatar)

    async def run():
        async with access_client() as client:
            response = await client.post("/humanaudio", data=audio_form(audio_bytes(1, sample_rate=8000)))
            assert response.status == 200
            assert (await response.json())["code"] == 0
    asyncio.run(run())
    assert len(avatar.frames) == 16000 // 320


def test_humanaudio_decodes_once_with_libsndfile_and_never_follows_playlists(server, monkeypatch, tmp_path):
    import av

    (tmp_path / "secret.wav").write_bytes(audio_bytes(1))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(av, "open", forbid)
    avatar = bare_avatar()
    state.avatar_streams[SESSION] = session_avatar(avatar)

    async def run():
        async with access_client() as client:
            response = await client.post("/humanaudio", data=audio_form(b"ffconcat version 1.0\nfile 'secret.wav'\n"))
            assert (await response.json())["code"] == -1
            response = await client.post("/humanaudio", data=audio_form(audio_bytes(1)))
            assert (await response.json())["code"] == 0
    asyncio.run(run())
    assert len(avatar.frames) == 16000 // 320


def test_humanaudio_queues_audio_off_the_loop(server):
    blocker = Blocker()
    state.avatar_streams[SESSION] = SimpleNamespace(put_audio_file=blocker)

    async def run():
        async with access_client() as client:
            response = await assert_loop_serves_while_blocked(
                client, blocker, client.post("/humanaudio", data=audio_form(audio_bytes(1))))
            assert response.status == 200
    asyncio.run(run())


# --- recording -------------------------------------------------------------


class FakePipe:
    def __init__(self, wait=None):
        self.stdin = SimpleNamespace(closed=False, write=lambda _data: None)
        self.stdin.close = lambda: setattr(self.stdin, "closed", True)
        self._wait = wait
        self.killed = False

    def wait(self, timeout=None):
        if self._wait is not None:
            self._wait()
        return 0

    def kill(self):
        self.killed = True


def recording_avatar(tmp_path, monkeypatch, wait=None):
    avatar = bare_avatar()
    monkeypatch.setattr(avatar_base, "RECORDS_DIR", tmp_path / "records")
    monkeypatch.setattr(avatar_base.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(avatar_base.subprocess, "Popen", lambda *_a, **_k: FakePipe(wait))
    monkeypatch.setattr(avatar_base.os, "system", forbid)
    avatar.start_recording()
    avatar.record_video_data(np.zeros((4, 6, 3), np.uint8))
    avatar.record_audio_data(np.zeros(320, np.int16))
    temporary = avatar._record_dir
    for name in ("video.mp4", "audio.aac"):
        (temporary / name).write_bytes(b"media")
    return avatar, temporary


def fake_merge(monkeypatch):
    commands = []

    async def create_subprocess_exec(*argv, **kwargs):
        commands.append(argv)
        Path(argv[-1]).write_bytes(b"merged")  # noqa: ASYNC240 -- test fake for the ffmpeg child
        process = SimpleNamespace(returncode=0, kill=lambda: None)

        async def wait():
            return 0
        process.wait = wait
        return process

    monkeypatch.setattr(avatar_base.asyncio, "create_subprocess_exec", create_subprocess_exec)
    return commands


def test_stop_recording_merges_with_an_argv_subprocess_and_clears_temporaries(tmp_path, monkeypatch):
    avatar, temporary = recording_avatar(tmp_path, monkeypatch)
    commands = fake_merge(monkeypatch)
    output = asyncio.run(avatar.stop_recording())
    assert output is not None and Path(output).read_bytes() == b"merged"
    assert Path(output).parent == tmp_path / "records"
    assert len(commands) == 1
    argv = commands[0]
    assert argv[0] == "ffmpeg"
    assert str(temporary / "audio.aac") in argv and str(temporary / "video.mp4") in argv
    assert not temporary.exists()
    assert avatar.recording is False
    assert avatar.current_record_file == output


def test_record_route_waits_for_ffmpeg_off_the_loop(tmp_path, monkeypatch, server):
    blocker = Blocker()
    avatar, temporary = recording_avatar(tmp_path, monkeypatch, wait=blocker)
    fake_merge(monkeypatch)
    state.avatar_streams[SESSION] = session_avatar(avatar)

    async def run():
        async with access_client() as client:
            request = client.post("/record", json={"sessionid": SESSION, "type": "end_record"})
            response = await assert_loop_serves_while_blocked(client, blocker, request)
            body = await response.json()
            assert response.status == 200, body
            assert body["filename"].startswith("record_")
    asyncio.run(run())
    assert not temporary.exists()


def test_discarding_a_recording_stops_ffmpeg_and_clears_temporaries(tmp_path, monkeypatch):
    avatar, temporary = recording_avatar(tmp_path, monkeypatch)
    pipes = (avatar._record_video_pipe, avatar._record_audio_pipe)
    monkeypatch.setattr(avatar_base.asyncio, "create_subprocess_exec", forbid)
    asyncio.run(avatar.discard_recording())
    assert all(pipe.stdin.closed for pipe in pipes)
    assert not temporary.exists()
    assert avatar.recording is False
    assert not (tmp_path / "records").exists()
    # Frames that arrive after the stop are dropped, not written to a closed pipe.
    avatar.record_video_data(np.zeros((4, 6, 3), np.uint8))
    asyncio.run(avatar.discard_recording())


def test_stopped_ffmpeg_that_hangs_is_killed():
    waits = []

    def wait(timeout=None):
        waits.append(timeout)
        if not pipe.killed:
            raise subprocess.TimeoutExpired("ffmpeg", timeout)
        return -9
    pipe = FakePipe()
    pipe.wait = wait
    BaseAvatar._close_recording_pipes((pipe, None), timeout=0.01)
    assert pipe.killed and pipe.stdin.closed
    assert waits == [0.01, None]


# --- settings snapshots ----------------------------------------------------


def test_deferred_speech_settings_snapshot_scans_files_off_the_loop(server, monkeypatch):
    from nova_core.server import deferred_settings, runtime_settings

    blocker = Blocker(result=[])
    monkeypatch.setattr(runtime_settings.speech, "_stt_catalog", blocker)
    monkeypatch.setattr(deferred_settings, "_store", lambda: SimpleNamespace(
        values={}, error="", save=lambda _values: None))
    monkeypatch.setattr(deferred_settings, "snapshot", lambda: {"items": [], "error": ""})
    state.avatar_streams[SESSION] = object()

    async def run():
        async with access_client() as client:
            response = await assert_loop_serves_while_blocked(client, blocker, client.post(
                "/api/speech/stt", json={"type": "whisper"},
                headers={"Origin": str(client.make_url("/").origin())}))
            assert response.status == 202
    asyncio.run(run())


def test_switching_the_avatar_does_not_block_the_loop(server, monkeypatch):
    from nova_core.server.routes.settings import avatar as avatar_routes

    blocker = Blocker(result={})
    monkeypatch.setattr(avatar_routes, "apply_avatar", blocker)

    async def run():
        async with access_client() as client:
            response = await assert_loop_serves_while_blocked(client, blocker, client.post(
                "/api/avatar", json={"type": "musetalk", "avatar_id": "a"}, headers=same_origin(client)))
            assert response.status == 200
    asyncio.run(run())
