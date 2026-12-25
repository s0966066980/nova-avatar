# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Durable, single-consumer character training jobs."""

from __future__ import annotations

import asyncio
import json
import copy
import shutil
from nova_contracts.common import ServiceError
import time
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from nova_core.utils.avatar_ids import AVATAR_ID_PATTERN
from nova_core.utils.logging import logger

STAGES = (
    "source",
    "script",
    "audio",
    "render",
    "prepare",
    "train",
    "compare",
    "publish",
)


class TrainingOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    avatar_id: str = Field(pattern=AVATAR_ID_PATTERN, max_length=200)
    name: str = Field(default="feathertalk", pattern=AVATAR_ID_PATTERN, max_length=90)
    seconds: int = Field(default=180, ge=1, le=3600)
    script: str = Field(default="", max_length=50000)
    prompt: str = Field(default="", max_length=4000)
    endpoint_id: str = Field(default="", max_length=128)
    model_id: str = Field(default="", max_length=256)
    tts: Literal["googletts", "edgetts", "upload"] = "googletts"
    voice: str = Field(default="", max_length=128)
    language: Literal["zh-TW", "en-US"] = "zh-TW"
    rate: float = Field(default=1, ge=0.5, le=2)
    architecture: Literal["feathertalk", "mobileone"] = "feathertalk"
    epochs: int = Field(default=60, ge=1, le=5000)
    batch_size: int = Field(default=8, ge=1, le=128)
    green_screen: bool = True
    face_detector: str = Field(default="s3fd", max_length=64)
    staged: bool = False
    immediate: bool = False
    start_at: float = Field(default=0, ge=0)


def save(folder: Path, payload: str):
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / "job.tmp"
    temporary.write_text(payload, encoding="utf8")
    temporary.replace(folder / "job.json")


class TrainingQueue:
    def __init__(self, root, run):
        self.root = root
        self.run = run
        self.jobs = {}
        self.lock = asyncio.Lock()
        self.worker = asyncio.Lock()
        self.wakeup = asyncio.Event()
        self.restore_error = ""
        self.stop = False

    async def load(self):
        def read():
            for path in self.root.glob("*/job.json"):
                try:
                    job = json.loads(path.read_text())
                    if job["id"] == path.parent.name and not path.parent.is_symlink():
                        yield job
                except (ValueError, OSError, KeyError):
                    logger.exception("Unreadable training record %s", path.name)

        records = await asyncio.to_thread(lambda: list(read()))
        for job in sorted(records, key=lambda item: item["created"]):
            if job["status"] == "running":
                job.update(status="interrupted", command="")
            self.jobs[job["id"]] = job

    async def persist(self, job):
        await asyncio.to_thread(
            save, self.root / job["id"], json.dumps(job, ensure_ascii=False)
        )

    async def submit(self, options, upload=None, video=None):
        settings = TrainingOptions.model_validate(options).model_dump()
        key = uuid4().hex
        folder = self.root / key
        job = dict(
            id=key,
            options=settings,
            created=time.time(),
            status="queued",
            stage="audio" if upload or settings["script"] else "script",
            command="",
            history=[],
            adjustments=[],
            error="",
        )
        async with self.lock:
            if video or upload:
                await asyncio.to_thread(folder.mkdir, parents=True)
            if video:
                settings["avatar_id"] = f"musetalk_{key}"
                job["stage"] = "source"
                await asyncio.to_thread(video.replace, folder / video.name)
            if upload:
                await asyncio.to_thread(upload.replace, folder / "upload.audio")
            await self.persist(job)
            self.jobs[key] = job
        return job

    def fork_training(self, source, destination):
        destination.mkdir()
        for name in ("idle", "checkpoints"):
            if (source / name).is_dir():
                shutil.copytree(source / name, destination / name)
        for name in ("audio.wav", "script.txt", "train.mp4", "idle.mp4"):
            if (source / name).exists():
                shutil.copyfile(source / name, destination / name)

    async def action(self, key, action, epochs=None):
        async with self.lock:
            job = self.jobs[key]
            status = job["status"]
            if action in ("pause", "cancel") and status not in (
                "completed",
                "cancelled",
            ):
                if status == "running":
                    job["command"] = action
                else:
                    job["status"] = "paused" if action == "pause" else "cancelled"
            elif action == "resume" and status in (
                "review",
                "paused",
                "failed",
                "interrupted",
                "cancelled",
            ):
                job.update(status="queued", error="", command="")
                job["options"].update(start_at=0, immediate=False)
            elif (
                action == "extend"
                and status == "completed"
                and type(epochs) is int
                and job["options"]["epochs"] < epochs <= 5000
            ):
                job = copy.deepcopy(job)
                job.update(id=uuid4().hex, created=time.time(), parent=key)
                await asyncio.to_thread(
                    self.fork_training, self.root / key, self.root / job["id"]
                )
                job["options"].update(epochs=epochs, immediate=False)
                job.update(status="queued", stage="train", command="", error="")
                job.pop("avatar", None)
            else:
                raise ValueError("目前狀態無法執行此操作，追加訓練須提高總輪數。")
            await self.persist(job)
            self.jobs[job["id"]] = job
            return job

    def next_job(self):
        return next(
            (
                j
                for j in self.jobs.values()
                if j["status"] == "queued" and j["options"]["start_at"] <= time.time()
            ),
            None,
        )

    async def step(self):
        async with self.worker:
            async with self.lock:
                job = self.next_job()
                if not job or self.stop:
                    return False
                stage = job["stage"]
                job.update(status="running", started=time.time())
                try:
                    await self.persist(job)
                except OSError:
                    # Failing, not requeueing: a retry would drop the visitors again.
                    logger.exception("Training record could not be written")
                    job.update(status="failed", error="無法寫入工作紀錄，請確認磁碟空間後重試。")
                    return True

            def update(values):
                if "loss" in values:
                    job["history"].append([values.get("epoch"), values["loss"]])
                if "adjustment" in values:
                    job["adjustments"].append(values["adjustment"])
                job.update(values)

            loop = asyncio.get_running_loop()

            def progress(**values):
                try:
                    loop.call_soon_threadsafe(update, values)
                except RuntimeError:
                    logger.warning("Training callback discarded after loop shutdown")

            def control():
                return "cancel" if self.stop else job["command"]

            try:
                result = await asyncio.to_thread(
                    self.run,
                    stage,
                    self.root / job["id"],
                    job["options"].copy(),
                    progress,
                    control,
                )
                if result in ("pause", "cancel"):
                    job["status"] = "paused" if result == "pause" else "cancelled"
                elif stage == "publish":
                    job.update(status="completed", avatar=result)
                else:
                    job["stage"] = STAGES[STAGES.index(stage) + 1]
                    if stage == "source" and (
                        job["options"]["script"] or job["options"]["tts"] == "upload"
                    ):
                        job["stage"] = "audio"
                    job["status"] = "review" if job["options"]["staged"] else "queued"
            except InterruptedError:
                job["status"] = "paused" if control() == "pause" else "cancelled"
            except Exception as exc:
                logger.exception("Training stage %s failed", stage)
                job.update(
                    status="failed",
                    error=str(exc)[:500]
                    if isinstance(exc, (ValueError, ServiceError))
                    else "此階段執行失敗，請檢查服務紀錄後重試。",
                )
            async with self.lock:
                if self.stop and job["status"] != "completed":
                    job["status"] = "interrupted"
                elif job["command"] and job["status"] != "completed":
                    job["status"] = (
                        "paused" if job["command"] == "pause" else "cancelled"
                    )
                job.update(command="", updated=time.time())
                try:
                    await self.persist(job)
                except OSError:
                    logger.exception("Training record could not be written")
                    if job["status"] != "completed":
                        job.update(status="failed", error="無法寫入工作紀錄，請確認磁碟空間後重試。")
            return True
