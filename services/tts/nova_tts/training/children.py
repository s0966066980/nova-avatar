# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
# Adapted from core/nova_core/server/tts_training_jobs.py on the jetson-orin branch.
# Modified by HongXian0903, 2026.

"""Child processes of a training job: tracked spawns, the child environment, and orphan cleanup.

Split out of ``jobs``; the manager keeps thin methods that delegate here."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

from nova_tts.training.asr import SubprocessTranscriber
from nova_tts.training.job_model import Job, JobFailed, TrainingPaths
from nova_tts.training.processes import DEFAULT_GRACE_SECONDS, Spawn, run_process
from nova_tts.training.transcript_check import Transcriber
from nova_core.utils.logging import logger

# A recorded pid may have been reused: only a process whose command line names one of the
# children this job starts (the training tools, the Whisper worker) is ever signalled.
ORPHAN_MARKERS = ("integrations/matcha-train/scripts", "nova_tts.training.whisper_worker")
ORPHAN_KILL_WAIT_SECONDS = 5.0
ORPHAN_POLL_SECONDS = 0.1


def tracked_spawn(job: Job, spawn: Spawn, persist: Callable[[Job], None]) -> Spawn:
    def tracked(command, env, cwd):
        process = spawn(command, env, cwd)
        with job.lock:
            job.process = process
        persist(job)
        return process

    return tracked


def child_env(paths: TrainingPaths) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    # cuDNN attention loads NVRTC by soname, outside PyTorch's wheel search paths.
    venv = paths.training_python.parent.parent
    nvrtc_dirs = [
        str(library.parent)
        for library in sorted(venv.glob("lib/python*/site-packages/nvidia/cuda_nvrtc/lib/libnvrtc.so.12"))
        if library.is_file()
    ]
    if nvrtc_dirs:
        inherited = env.get("LD_LIBRARY_PATH")
        if inherited:
            nvrtc_dirs.append(inherited)
        env["LD_LIBRARY_PATH"] = os.pathsep.join(nvrtc_dirs)
    return env


def default_transcriber(
    model: str,
    *,
    job: Job | None,
    spawn: Spawn,
    tracked: Spawn | None,
    root: Path,
    utterance_timeout: float,
) -> AbstractContextManager[Transcriber]:
    """The CPU Whisper child of the running job: tracked (its pid is saved), killed by cancel, timed."""
    return SubprocessTranscriber(
        model,
        spawn=spawn if tracked is None else tracked,
        root=root,
        utterance_timeout=utterance_timeout,
        cancel=None if job is None else job.cancel,
    )


def default_verify(
    bundle: Path, cancel: threading.Event, *, spawn: Spawn, root: Path, grace_seconds: float
) -> None:
    lines: list[str] = []
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": ""}
    result = run_process(
        spawn,
        [sys.executable, "-m", "nova_tts.training.verify_bundle", str(bundle)],
        env, root, lines.append, cancel, grace_seconds=grace_seconds,
    )
    if result.cancelled or cancel.is_set():
        return
    if result.returncode != 0:
        raise JobFailed("匯出的聲線模型無法被 sherpa-onnx 載入：" + (lines[-1] if lines else f"結束碼 {result.returncode}"))


def _read_command(pid: int) -> str:
    return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")


def _group_exists(pid: int) -> bool:
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_orphan_training(
    pid: int,
    *,
    grace_seconds: float = DEFAULT_GRACE_SECONDS,
    kill_wait_seconds: float = ORPHAN_KILL_WAIT_SECONDS,
    signal_group: Callable[[int, int], None] = os.killpg,
    group_exists: Callable[[int], bool] = _group_exists,
    read_command: Callable[[int], str] = _read_command,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Stop a child process group left by an earlier server run; ``True`` if one was signalled.

    SIGTERM first, then SIGKILL when the group is still there after ``grace_seconds``, and
    a bounded wait (``kill_wait_seconds``) for it to disappear, so the GPU it held is free
    when this returns. A recorded pid may have been reused, so the group is signalled only
    when its command line names the training tools or the Whisper worker (``ORPHAN_MARKERS``).
    """
    try:
        command = read_command(pid)
    except OSError:
        return False
    if not any(marker in command for marker in ORPHAN_MARKERS):
        return False

    def gone_within(seconds: float) -> bool:
        deadline = clock() + seconds
        while group_exists(pid):
            if clock() >= deadline:
                return False
            sleep(ORPHAN_POLL_SECONDS)
        return True

    try:
        signal_group(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return False
    if gone_within(grace_seconds):
        return True
    try:
        signal_group(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        return True
    if not gone_within(kill_wait_seconds):
        logger.error("Training process group %s survived SIGKILL", pid)
    return True
