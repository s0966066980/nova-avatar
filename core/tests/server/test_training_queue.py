# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import asyncio
from unittest.mock import AsyncMock

import pytest

from nova_core.server.training_queue import TrainingOptions, TrainingQueue

pytestmark = pytest.mark.avatar


def test_single_worker_persists_stages_and_waits_for_approval(tmp_path):
    async def scenario():
        events = []

        def run(stage, folder, options, progress, control):
            events.append((stage, options["avatar_id"]))

        queue = TrainingQueue(tmp_path, run)
        job = await queue.submit(dict(avatar_id="angela", staged=True, script="測試"))
        await queue.step()
        assert events == [("audio", "angela")]
        queue = TrainingQueue(tmp_path, run)
        await queue.load()
        assert not await queue.step()
        await queue.action(job["id"], "resume")
        await queue.step()
        assert events[-1] == ("render", "angela")
        with pytest.raises(ValueError):
            await queue.submit(dict(avatar_id="../source"))

    asyncio.run(scenario())


def test_failed_job_does_not_block_following_jobs(tmp_path):
    def run(stage, folder, options, progress, control):
        if options["avatar_id"] == "bad":
            raise ValueError("缺少人物素材")
        if stage == "publish":
            return "new_avatar"

    async def scenario():
        queue = TrainingQueue(tmp_path, run)
        bad = await queue.submit(dict(avatar_id="bad"))
        other = await queue.submit(dict(avatar_id="other"))
        while await queue.step():
            pass
        assert bad["status"] == "failed"
        assert other["avatar"] == "new_avatar"
        await queue.action(other["id"], "extend", 75)
        assert queue.next_job()["stage"] == "train"
        assert other["status"] == "completed"
        assert other["options"]["epochs"] == 60

    asyncio.run(scenario())




def test_source_video_is_owned_by_queue_after_submit(tmp_path):
    async def scenario():
        def run(stage, folder, options, progress, control):
            assert stage == "source"
            assert (folder / "source.mp4").read_bytes() == b"video"

        source = tmp_path / "source.mp4"
        source.write_bytes(b"video")
        queue = TrainingQueue(tmp_path, run)
        job = await queue.submit(
            dict(avatar_id="existing", script="測試"), video=source
        )
        assert job["stage"] == "source"
        await queue.step()
        assert job["stage"] == "audio"

    asyncio.run(scenario())


def test_training_script_runs_selected_gguf_and_restores_original(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace
    from nova_core.server.state import state
    from nova_core.server.training_api import run_stage
    from nova_core import training_audio

    calls = []
    llm = SimpleNamespace(
        provider="llamacpp",
        model="old",
        endpoint="local",
        llamacpp_dir="",
        endpoints={
            "local": {"provider": "llamacpp", "base_url": "http://127.0.0.1:1/v1"}
        },
    )
    monkeypatch.setattr(state, "config", SimpleNamespace(llm=llm))
    monkeypatch.setattr(state, "roles", None)
    monkeypatch.setattr(
        state,
        "llm",
        SimpleNamespace(
            list_local_models=lambda query: SimpleNamespace(
                models=[SimpleNamespace(name="new")]
            ),
            start_local_server=lambda settings: calls.append(settings.model),
        ),
    )
    monkeypatch.setattr(training_audio, "training_passage", lambda *args: "供訓練用。")
    run_stage(
        "script",
        tmp_path,
        dict(endpoint_id="local", model_id="new", seconds=2),
        lambda **values: None,
        lambda: "",
    )
    assert calls == ["new", "old"]


def test_a_full_disk_fails_the_job_instead_of_leaving_it_running(tmp_path, monkeypatch):
    async def scenario():
        ran = []
        queue = TrainingQueue(tmp_path, lambda stage, *_args: ran.append(stage))
        job = await queue.submit(dict(avatar_id="angela", script="測試"))
        full = AsyncMock(side_effect=OSError(28, "No space left on device"))
        with monkeypatch.context() as patch:
            patch.setattr(queue, "persist", full)
            assert await queue.step()
            assert not await queue.step(), "a failed write must not requeue the job forever"
        assert ran == [] and job["status"] == "failed" and "磁碟" in job["error"]
        await queue.action(job["id"], "resume")
        monkeypatch.setattr(queue, "persist", AsyncMock(side_effect=[None, OSError(28, "full")]))
        await queue.step()
        assert ran == ["audio"] and job["status"] == "failed"

    asyncio.run(scenario())


def test_settings_saved_for_later_are_applied_once_training_ends(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from nova_core.server import training_api
    from nova_core.server.state import state

    async def scenario():
        queue = TrainingQueue(tmp_path, lambda *_args: None)
        await queue.submit(dict(avatar_id="angela", script="測試", staged=True))
        applied = []

        async def apply(label):
            applied.append((label, state.switching, state.training))
            if label == "roles":
                queue.stop = True
                queue.wakeup.set()

        for name, value in dict(pcs=set(), avatar_streams={}, voice_sessions={}, model_ready=False,
                                switching=False, training=False, settings_applying=False, config=object(),
                                model=None, avatar=None,
                                roles=SimpleNamespace(apply_pending=lambda: apply("roles"))).items():
            monkeypatch.setattr(state, name, value, raising=False)
        monkeypatch.setattr(training_api, "_release_gpu_memory", lambda: None)
        monkeypatch.setattr(training_api, "apply_pending", lambda: apply("resources"))
        await asyncio.wait_for(training_api.maintain(queue), 10)
        assert applied == [("resources", False, False), ("roles", False, False)]

    asyncio.run(scenario())


def test_the_chosen_face_detector_is_checked_and_builds_the_uploaded_source(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from nova_core.server.state import state
    from nova_core.server.training_api import execute, preflight

    built = []
    monkeypatch.setattr(state, "config", SimpleNamespace(model=None))
    monkeypatch.setattr(state, "avatar_service", SimpleNamespace(
        list_characters=lambda: [{"id": "anna", "type": "musetalk"}],
        list_face_detectors=lambda: [
            {"id": "s3fd", "available": True, "reason": ""},
            {"id": "anime", "available": False, "reason": "尚未下載模型"},
        ],
        avatar_exists=lambda _id: False,
        quality_from_model=lambda _model: {},
        build_avatar=lambda *_args, **options: built.append(options["face_detector"]),
    ))
    for detector, message in (("anime", "尚未下載模型"), ("../x", "不支援")):
        with pytest.raises(ValueError, match=message):
            preflight(TrainingOptions(avatar_id="anna", face_detector=detector))
    (tmp_path / "source.mp4").touch()
    # A job saved before the choice existed has no detector.
    for options in ({"face_detector": "anime"}, {}):
        execute("source", tmp_path, {"avatar_id": "new", "green_screen": True, **options}, None, None)
    assert built == ["anime", "s3fd"]
