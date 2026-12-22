# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for custom reference voice store and console admin API."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import wave
from pathlib import Path

from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
import numpy as np
import pytest


def _make_wav_bytes(
    *,
    duration_s: float = 4.0,
    sample_rate: int = 48000,
    channels: int = 2,
    sample_width: int = 2,
) -> bytes:
    """Generate a synthetic PCM WAV byte buffer for tests."""
    n_frames = int(round(duration_s * sample_rate))
    t = np.linspace(0.0, duration_s, n_frames, endpoint=False, dtype=np.float32)
    mono = 0.25 * np.sin(2.0 * np.pi * 440.0 * t)
    if channels > 1:
        data = np.column_stack([mono * (0.8 if ch else 1.0) for ch in range(channels)])
    else:
        data = mono[:, None]
    if sample_width == 2:
        pcm = np.clip(data * 32767.0, -32768, 32767).astype("<i2")
    elif sample_width == 4:
        pcm = np.clip(data * 2147483647.0, -2147483648, 2147483647).astype("<i4")
    else:
        raise ValueError(f"Unsupported test sample_width={sample_width}")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def test_save_voice_normalizes_to_mono_24khz_16bit_pcm_and_lists_meta(tmp_path: Path) -> None:
    from src.tts.voice_store import (
        TARGET_SAMPLE_RATE,
        get_voice,
        list_voices,
        resolve_reference_wav,
        save_voice,
    )

    wav_bytes = _make_wav_bytes(duration_s=4.5, sample_rate=48000, channels=2)
    saved = save_voice(
        "alice_voice",
        wav_bytes,
        label="Alice",
        original_filename="Alice_48k_stereo.WAV",
        root=tmp_path,
    )

    assert saved["voice_id"] == "alice_voice"
    assert saved["label"] == "Alice"
    assert saved["sample_rate"] == TARGET_SAMPLE_RATE == 24000
    assert saved["channels"] == 1
    assert saved["sample_width"] == 2
    assert saved["duration_s"] == pytest.approx(4.5, abs=0.05)

    ref_path = resolve_reference_wav("alice_voice", root=tmp_path)
    assert ref_path == tmp_path / "alice_voice" / "reference.wav"
    assert ref_path.is_file()

    with wave.open(str(ref_path), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 24000
        actual_duration = wf.getnframes() / wf.getframerate()
        assert actual_duration == pytest.approx(4.5, abs=0.05)

    meta_path = tmp_path / "alice_voice" / "meta.json"
    assert meta_path.is_file()
    meta_json = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta_json["voice_id"] == "alice_voice"
    assert meta_json["sample_rate"] == 24000

    fetched = get_voice("alice_voice", root=tmp_path)
    assert fetched["voice_id"] == "alice_voice"
    assert fetched["reference_wav"] == str(ref_path)

    listed = list_voices(root=tmp_path)
    assert [item["voice_id"] for item in listed] == ["alice_voice"]


def test_save_voice_enforces_duration_bounds(tmp_path: Path) -> None:
    from src.tts.voice_store import VoiceStoreError, save_voice

    too_short = _make_wav_bytes(duration_s=2.95, sample_rate=16000, channels=1)
    with pytest.raises(VoiceStoreError):
        save_voice("short_voice", too_short, root=tmp_path)

    too_long = _make_wav_bytes(duration_s=10.05, sample_rate=16000, channels=1)
    with pytest.raises(VoiceStoreError):
        save_voice("long_voice", too_long, root=tmp_path)

    # Exact boundaries (3.0s and 10.0s) are accepted, and custom bounds work for tests.
    min_ok = _make_wav_bytes(duration_s=3.0, sample_rate=16000, channels=1)
    assert save_voice("min_ok", min_ok, root=tmp_path)["duration_s"] == pytest.approx(3.0, abs=0.02)

    max_ok = _make_wav_bytes(duration_s=10.0, sample_rate=16000, channels=1)
    assert save_voice("max_ok", max_ok, root=tmp_path)["duration_s"] == pytest.approx(10.0, abs=0.02)

    custom_short = _make_wav_bytes(duration_s=0.5, sample_rate=16000, channels=1)
    assert save_voice(
        "custom_bounds",
        custom_short,
        min_duration_s=0.4,
        max_duration_s=1.0,
        root=tmp_path,
    )["duration_s"] == pytest.approx(0.5, abs=0.02)


def test_voice_store_rejects_traversal_invalid_ext_and_symlinks(tmp_path: Path) -> None:
    from src.tts.voice_store import (
        VoiceStoreError,
        list_voices,
        resolve_reference_wav,
        save_voice,
        voices_root,
    )

    assert voices_root().as_posix().endswith("models/tts/voices")

    voices_dir = tmp_path / "voices"
    voices_dir.mkdir()
    valid_wav = _make_wav_bytes(duration_s=3.5, sample_rate=24000, channels=1)

    for bad_id in ("", ".", "..", "../escape", "a/b", "a\\b", ".hidden"):
        with pytest.raises(VoiceStoreError):
            save_voice(bad_id, valid_wav, root=voices_dir)

    for bad_name in ("../evil.wav", "sub/evil.wav", "voice.mp3", "voice.txt", "noext"):
        with pytest.raises(VoiceStoreError):
            save_voice("bad_file", valid_wav, original_filename=bad_name, root=voices_dir)

    with pytest.raises(VoiceStoreError):
        save_voice("corrupt_wav", b"not-a-wav-file", original_filename="bad.wav", root=voices_dir)

    # Symlinked voice directory or reference.wav must be rejected and omitted from listings.
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "reference.wav").write_bytes(valid_wav)
    (outside / "meta.json").write_text(json.dumps({"voice_id": "sym_dir"}), encoding="utf-8")
    sym_dir = voices_dir / "sym_dir"
    sym_dir.symlink_to(outside, target_is_directory=True)
    assert list_voices(root=voices_dir) == []
    with pytest.raises(VoiceStoreError):
        resolve_reference_wav("sym_dir", root=voices_dir)

    # Symlinked reference.wav inside a real directory must also be rejected.
    save_voice("real_voice", valid_wav, root=voices_dir)
    ref_wav = voices_dir / "real_voice" / "reference.wav"
    ref_wav.unlink()
    ref_wav.symlink_to(outside / "reference.wav")
    with pytest.raises(VoiceStoreError):
        resolve_reference_wav("real_voice", root=voices_dir)
    assert [v["voice_id"] for v in list_voices(root=voices_dir)] == []


def test_delete_voice_cleanup(tmp_path: Path) -> None:
    from src.tts.voice_store import (
        VoiceStoreError,
        delete_voice,
        get_voice,
        list_voices,
        save_voice,
    )

    wav_bytes = _make_wav_bytes(duration_s=4.0, sample_rate=24000, channels=1)
    saved = save_voice("bob_voice", wav_bytes, root=tmp_path)
    assert saved["voice_id"] == "bob_voice"
    assert get_voice("bob_voice", root=tmp_path)["voice_id"] == "bob_voice"

    save_voice("bob_voice", wav_bytes, overwrite=True, root=tmp_path)
    result = delete_voice("bob_voice", root=tmp_path)
    assert result["voice_id"] == "bob_voice"
    assert result["deleted"] is True
    assert not (tmp_path / "bob_voice").exists()
    assert list_voices(root=tmp_path) == []

    with pytest.raises(VoiceStoreError) as exc_info:
        delete_voice("bob_voice", root=tmp_path)
    assert exc_info.value.status == 404


def test_voice_routes_list_and_upload_multipart_and_json(tmp_path: Path, monkeypatch) -> None:
    from src.server.server import create_app
    from src.tts import voice_store

    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else tmp_path)

    wav_48k = _make_wav_bytes(duration_s=4.0, sample_rate=48000, channels=2)
    wav_16k = _make_wav_bytes(duration_s=3.5, sample_rate=16000, channels=1)
    short_wav = _make_wav_bytes(duration_s=1.5, sample_rate=24000, channels=1)

    async def run() -> None:
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            list_empty = await client.get("/api/settings/tts/voices")
            assert list_empty.status == 200
            assert (await list_empty.json())["data"]["voices"] == []

            # Multipart WAV upload
            form = FormData()
            form.add_field("voice_id", "speaker_one")
            form.add_field("label", "Speaker One")
            form.add_field("file", wav_48k, filename="speaker_one.wav", content_type="audio/wav")
            resp_mp = await client.post("/api/settings/tts/voices", data=form)
            assert resp_mp.status == 200
            mp_data = (await resp_mp.json())["data"]
            assert mp_data["voice_id"] == "speaker_one"
            assert mp_data["sample_rate"] == 24000
            assert mp_data["channels"] == 1

            # JSON/base64 upload
            resp_json = await client.post(
                "/api/settings/tts/voices",
                json={
                    "voice_id": "speaker_two",
                    "label": "Speaker Two",
                    "filename": "speaker_two.wav",
                    "audio_b64": base64.b64encode(wav_16k).decode("ascii"),
                },
            )
            assert resp_json.status == 200
            json_data = (await resp_json.json())["data"]
            assert json_data["voice_id"] == "speaker_two"
            assert json_data["sample_rate"] == 24000

            # Duplicate without overwrite returns 409
            dup_resp = await client.post(
                "/api/settings/tts/voices",
                json={
                    "voice_id": "speaker_two",
                    "audio_b64": base64.b64encode(wav_16k).decode("ascii"),
                },
            )
            assert dup_resp.status == 409

            # Short audio (<3s) returns 400
            bad_resp = await client.post(
                "/api/settings/tts/voices",
                json={
                    "voice_id": "too_short",
                    "audio_b64": base64.b64encode(short_wav).decode("ascii"),
                },
            )
            assert bad_resp.status == 400

            list_filled = await client.get("/api/settings/tts/voices")
            assert list_filled.status == 200
            voices = (await list_filled.json())["data"]["voices"]
            assert [v["voice_id"] for v in voices] == ["speaker_one", "speaker_two"]

    asyncio.run(run())


def test_voice_routes_admin_auth_boundary_audio_preview_and_delete(tmp_path: Path, monkeypatch) -> None:
    from src.server.server import create_app
    from src.server.state import state
    from src.tts import voice_store

    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else tmp_path)
    monkeypatch.setattr(state, "session_roles", {99: "stage"}, raising=False)
    monkeypatch.setattr(state, "session_clients", {99: "stage-client-1"}, raising=False)

    wav_bytes = _make_wav_bytes(duration_s=4.0, sample_rate=44100, channels=2)
    b64_wav = base64.b64encode(wav_bytes).decode("ascii")

    async def run() -> None:
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            # Stage role cannot upload via header, query, JSON body, multipart field, or stage client_id.
            assert (
                await client.post(
                    "/api/settings/tts/voices",
                    headers={"X-Client-Role": "stage"},
                    json={"voice_id": "v_stage", "audio_b64": b64_wav},
                )
            ).status == 403
            assert (
                await client.post(
                    "/api/settings/tts/voices?client_role=stage",
                    json={"voice_id": "v_stage", "audio_b64": b64_wav},
                )
            ).status == 403
            assert (
                await client.post(
                    "/api/settings/tts/voices",
                    json={"voice_id": "v_stage", "client_role": "stage", "audio_b64": b64_wav},
                )
            ).status == 403
            mp_stage = FormData()
            mp_stage.add_field("voice_id", "v_stage")
            mp_stage.add_field("client_role", "stage")
            mp_stage.add_field("file", wav_bytes, filename="v_stage.wav", content_type="audio/wav")
            assert (await client.post("/api/settings/tts/voices", data=mp_stage)).status == 403
            assert (
                await client.post(
                    "/api/settings/tts/voices",
                    headers={"X-Client-Id": "stage-client-1"},
                    json={"voice_id": "v_stage", "audio_b64": b64_wav},
                )
            ).status == 403

            # Console upload succeeds.
            create_resp = await client.post(
                "/api/settings/tts/voices",
                headers={"X-Client-Role": "console"},
                json={"voice_id": "preview_voice", "audio_b64": b64_wav},
            )
            assert create_resp.status == 200

            # Stage role cannot preview audio or delete.
            assert (
                await client.get(
                    "/api/settings/tts/voices/preview_voice/audio",
                    headers={"X-Client-Role": "stage"},
                )
            ).status == 403
            assert (
                await client.get(
                    "/api/settings/tts/voices/preview_voice/audio?client_role=stage",
                )
            ).status == 403
            assert (
                await client.delete(
                    "/api/settings/tts/voices/preview_voice",
                    headers={"X-Client-Role": "stage"},
                )
            ).status == 403
            assert (
                await client.delete(
                    "/api/settings/tts/voices/preview_voice",
                    headers={"X-Client-Id": "stage-client-1"},
                )
            ).status == 403
            assert (tmp_path / "preview_voice").is_dir()

            # Console audio preview streams normalized 24 kHz mono WAV.
            audio_resp = await client.get(
                "/api/settings/tts/voices/preview_voice/audio",
                headers={"X-Client-Role": "console"},
            )
            assert audio_resp.status == 200
            assert audio_resp.headers.get("Content-Type", "").startswith("audio/wav")
            raw_audio = await audio_resp.read()
            with wave.open(io.BytesIO(raw_audio), "rb") as wf:
                assert wf.getnchannels() == 1
                assert wf.getsampwidth() == 2
                assert wf.getframerate() == 24000

            # Console delete removes voice cleanly.
            del_resp = await client.delete(
                "/api/settings/tts/voices/preview_voice",
                headers={"X-Client-Role": "console"},
            )
            assert del_resp.status == 200
            assert (await del_resp.json())["data"] == {"voice_id": "preview_voice", "deleted": True}
            assert not (tmp_path / "preview_voice").exists()

            # Subsequent audio preview / delete returns 404.
            assert (await client.get("/api/settings/tts/voices/preview_voice/audio")).status == 404
            assert (await client.delete("/api/settings/tts/voices/preview_voice")).status == 404

    asyncio.run(run())


def test_voice_routes_reject_headerless_non_loopback_and_offload_to_executor(
    tmp_path: Path, monkeypatch
) -> None:
    from src.server.server import create_app
    from src.tts import voice_store

    monkeypatch.setattr(voice_store, "voices_root", lambda root=None: Path(root) if root is not None else tmp_path)

    wav_bytes = _make_wav_bytes(duration_s=4.0, sample_rate=24000, channels=1)
    b64_wav = base64.b64encode(wav_bytes).decode("ascii")
    remote_headers = {"X-Forwarded-For": "203.0.113.10"}

    async def run() -> None:
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            # Headerless non-loopback requests must be rejected with 403 and exact console message.
            for resp in (
                await client.get("/api/settings/tts/voices", headers=remote_headers),
                await client.post(
                    "/api/settings/tts/voices",
                    headers=remote_headers,
                    json={"voice_id": "remote_voice", "audio_b64": b64_wav},
                ),
                await client.get("/api/settings/tts/voices/any/audio", headers=remote_headers),
                await client.delete("/api/settings/tts/voices/any", headers=remote_headers),
            ):
                assert resp.status == 403
                body = await resp.json()
                assert body == {"code": -1, "msg": "僅控制台可管理自訂聲線"}

            # Remote request with explicit X-Client-Role: console succeeds, and list/audio/delete run via executor.
            loop = asyncio.get_running_loop()
            executor_fns: list[str] = []
            orig_run_in_executor = loop.run_in_executor

            def _spy_run_in_executor(executor, func, *args):
                executor_fns.append(getattr(func, "__name__", repr(func)))
                return orig_run_in_executor(executor, func, *args)

            monkeypatch.setattr(loop, "run_in_executor", _spy_run_in_executor)

            console_remote = {**remote_headers, "X-Client-Role": "console"}
            create_resp = await client.post(
                "/api/settings/tts/voices",
                headers=console_remote,
                json={"voice_id": "remote_console", "audio_b64": b64_wav},
            )
            assert create_resp.status == 200
            list_resp = await client.get("/api/settings/tts/voices", headers=console_remote)
            assert list_resp.status == 200
            audio_resp = await client.get(
                "/api/settings/tts/voices/remote_console/audio",
                headers=console_remote,
            )
            assert audio_resp.status == 200
            del_resp = await client.delete(
                "/api/settings/tts/voices/remote_console",
                headers=console_remote,
            )
            assert del_resp.status == 200
            assert "list_voices" in executor_fns
            assert "resolve_reference_wav" in executor_fns
            assert "delete_voice" in executor_fns

    asyncio.run(run())



