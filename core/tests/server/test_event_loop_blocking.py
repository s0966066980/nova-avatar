# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Recordings and settings keep their blocking work off the event loop."""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from nova_render import base as avatar_base
from nova_render.adapter import create_avatar_service
from nova_render.base import BaseAvatar
from nova_core.config.schema import Config
from nova_tts.config_section import TTSConfig
from nova_core.server.speaking_avatar import SpeakingAvatar
from nova_core.server.state import state
from access_helpers import access_client, same_origin
from tts_fakes import in_process_tts

pytestmark = pytest.mark.runtime

SESSION = 271828
BLOCK_SECONDS = 2.0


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
    monkeypatch.setattr(os, "system", forbid)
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


def test_recordings_finished_in_same_second_keep_both_files(tmp_path, monkeypatch):
    now = avatar_base.datetime.now()
    monkeypatch.setattr(avatar_base, "datetime", SimpleNamespace(now=lambda: now))
    first, _ = recording_avatar(tmp_path, monkeypatch)
    second, _ = recording_avatar(tmp_path, monkeypatch)
    fake_merge(monkeypatch)
    first_path = Path(asyncio.run(first.stop_recording()))
    first_path.write_bytes(b"first")
    second_path = Path(asyncio.run(second.stop_recording()))
    assert first_path != second_path
    assert first_path.read_bytes() == b"first"
    assert second_path.read_bytes() == b"merged"


def test_record_route_reports_missing_frames_instead_of_reusing_previous_file(server):
    avatar = bare_avatar()
    avatar.current_record_file = "old.mp4"
    state.avatar_streams[SESSION] = session_avatar(avatar)

    async def run():
        async with access_client() as client:
            response = await client.post("/record", json={"sessionid": SESSION, "type": "start_record"})
            assert response.status == 200
            for _ in range(2):
                response = await client.post("/record", json={"sessionid": SESSION, "type": "end_record"})
                body = await response.json()
                assert response.status >= 400 and body["code"] == -1
                assert "filename" not in body
    asyncio.run(run())


def test_merge_failure_removes_incomplete_output(tmp_path, monkeypatch):
    avatar, _ = recording_avatar(tmp_path, monkeypatch)

    async def fail(*args):
        return 1

    monkeypatch.setattr(avatar_base, "_run_ffmpeg", fail)
    assert asyncio.run(avatar.stop_recording()) is None
    assert not list((tmp_path / "records").iterdir())
