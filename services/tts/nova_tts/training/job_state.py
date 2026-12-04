# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
# Adapted from core/nova_core/server/tts_training_jobs.py on the jetson-orin branch.
# Modified by HongXian0903, 2026.

"""Persisted training job state under ``<training root>/.jobs/`` and the restart recovery pass.

Pure file IO; the manager keeps its lock and calls in here."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from nova_tts.training.job_model import (
    ACTIVE_STATUSES,
    INTERRUPTED_MESSAGE,
    JOB_FAILED,
    KEEP_JOB_FILES,
    STAGE_FAILED,
    STAGE_RUNNING,
    Job,
)
from nova_core.utils.files import atomic_write_text
from nova_core.utils.logging import logger


class JobStateStore:
    """Reads and writes the per-job state files.

    ``jobs_dir`` is a callable read on every call, because the manager's ``_jobs_dir``
    attribute may be reassigned after construction.
    """

    def __init__(self, jobs_dir: Callable[[], Path]) -> None:
        self._jobs_dir = jobs_dir

    def persist(self, job: Job) -> None:
        data = {**job.snapshot(), "pid": job.pid}
        try:
            atomic_write_text(self._jobs_dir() / f"{job.id}.json", json.dumps(data, ensure_ascii=False), fsync=False)
        except OSError:
            logger.exception("Could not save training job state")

    def prune(self) -> None:
        files = sorted(self._jobs_dir().glob("job-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in files[KEEP_JOB_FILES:]:
            stale.unlink(missing_ok=True)

    def mark_interrupted(
        self, orphan_stopper: Callable[[int], bool], clock: Callable[[], float]
    ) -> dict[str, Any] | None:
        """Fail every job left active, stopping its child; return the newest job's state."""
        jobs_dir = self._jobs_dir()
        if not jobs_dir.is_dir():
            return None
        latest: tuple[float, dict[str, Any]] | None = None
        for path in jobs_dir.glob("job-*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                mtime = path.stat().st_mtime
            except (OSError, ValueError):
                continue
            if data.get("status") in ACTIVE_STATUSES:
                pid = data.get("pid")
                if isinstance(pid, int) and orphan_stopper(pid):
                    logger.warning("Stopped training process %s left by an earlier server run", pid)
                data.update(status=JOB_FAILED, error=INTERRUPTED_MESSAGE, message=f"失敗：{INTERRUPTED_MESSAGE}", pid=None)
                for stage in data.get("stages", []):
                    if stage.get("status") == STAGE_RUNNING:
                        stage["status"] = STAGE_FAILED
                data["finished_at"] = data.get("finished_at") or clock()
                self._write_state(path, data)
            if latest is None or mtime > latest[0]:
                latest = (mtime, data)
        return None if latest is None else latest[1]

    @staticmethod
    def _write_state(path: Path, data: dict[str, Any]) -> None:
        try:
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            logger.exception("Could not update training job state %s", path)
