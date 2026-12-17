# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import asyncio

import pytest

from nova_core.server.training_queue import TrainingQueue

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


def test_training_api_is_admin_only():
    from nova_core.server.access import ROUTE_ACCESS, Access

    assert ROUTE_ACCESS["POST", "/api/training"] == Access.ADMIN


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
