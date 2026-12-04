# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
# Adapted from core/nova_core/server/tts_training_jobs.py on the jetson-orin branch.
# Modified by HongXian0903, 2026.

"""Training jobs (訓練工作): from a corpus to a voice model in the catalog.

One job at a time. A job is a worker thread that runs these stages in order:

1. ``environment``: the training venv, base weights and base assets are present;
2. ``synthesis`` (Edge test-teacher corpora only; needs the recorded MSA
   acknowledgement) or ``preparation`` (uploaded recordings: convert to 16 kHz);
3. ``quality``: ``audio_quality`` per line, then the Whisper similarity check on the CPU
   (``transcript_check.verify_with_asr`` through ``asr.SubprocessTranscriber``); lines
   that fail are excluded from the corpus, never silently kept, and the stage is never
   skipped;
4. ``training``: ``integrations/matcha-train/scripts/train_matcha.py`` in a child of the training venv;
5. ``export``: ``export_matcha_onnx.py`` in the same venv, a sherpa-onnx load check of
   the bundle in the application's interpreter on the CPU, then the atomic write into
   ``models/tts/<id>/`` (``bundle.install_voice_model``). Nothing here can be downloaded.

Whether a job may start is a list of named checks (``evaluate_preflight``) with a reason
each, evaluated before starting and again by the status route, so the console can show
them. These are the TTS layer's checks only: whether a stage is connected is core state,
so the core checks it before it asks this layer and puts that check in front of these
(spec decision 14). Cancelling sends SIGTERM to the running child, then SIGKILL after a grace period,
which releases the GPU; the corpus is kept, training progress is not. A job's log is kept
in memory (bounded, read by offset) and in ``<corpus>/jobs/<job id>/log.txt``; its state
is saved under ``<training root>/.jobs/`` so that a restart marks a job that was running as
failed and stops a training child that outlived the server.

Everything blocking (``nvidia-smi``, files, children) happens in worker threads or in
the route's ``asyncio.to_thread`` call (AGENTS.md Coding Standards 3); the manager's lock is never
held across ``nvidia-smi`` or other slow IO, so status and cancel stay responsive.

Lifecycle: the server calls ``recover()`` once at startup (jobs that were running are
failed and their child processes, the training child or the Whisper child recorded in the
job state, are stopped with SIGTERM, then SIGKILL) and ``shutdown()`` when it stops (the
running job is cancelled and its child killed, so the GPU is freed). A training job
is refused while an automatic transcription runs: both want the same CPU and GPU.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from nova_core.utils.logging import logger

from nova_tts.training import children, edge_teacher
from nova_tts.training.bundle import check_model_name, new_model_id
from nova_tts.training.children import stop_orphan_training
from nova_tts.training.corpus import CorpusError, CorpusStore
from nova_tts.training.gpu_guard import FAIL, Check
from nova_tts.training.gpu_probe import VramReading, read_free_vram
from nova_tts.training.job_model import (  # noqa: F401  re-exported: callers read these as ``jobs.X``
    ACTIVE_STATUSES,
    CHECK_CORPUS,
    CHECK_EDGE,
    CHECK_ENVIRONMENT,
    CHECK_NAME,
    CHECK_OTHER_JOB,
    CHECK_SIZE,
    CHECK_TRANSCRIPTION,
    INTERRUPTED_MESSAGE,
    JOB_CANCELLED,
    JOB_CANCELLING,
    JOB_DONE,
    JOB_FAILED,
    JOB_RUNNING,
    JOBS_DIR_NAME,
    KEEP_JOB_FILES,
    LOG_FILE,
    LOG_LINE_CHARS,
    LOG_MEMORY_LINES,
    LOG_PAGE_LINES,
    SMALL_CORPUS_SECONDS,
    STAGE_CANCELLED,
    STAGE_DONE,
    STAGE_ENVIRONMENT,
    STAGE_EXPORT,
    STAGE_FAILED,
    STAGE_LABELS,
    STAGE_PENDING,
    STAGE_PREPARATION,
    STAGE_QUALITY,
    STAGE_RUNNING,
    STAGE_SYNTHESIS,
    STAGE_TRAINING,
    STAGE_WEIGHTS,
    STEP_PATTERN,
    Job,
    JobCancelled,
    JobFailed,
    JobLog,
    Preflight,
    StageState,
    StartRequest,
    TrainingError,
    TrainingParams,
    TrainingPaths,
    TrainingSettings,
)
from nova_tts.training.job_state import JobStateStore
from nova_tts.training.preflight import PreflightChecker
from nova_tts.training.processes import Spawn, spawn_process
from nova_tts.training.sentences import PRESETS, review_text_list, select_preset
from nova_tts.training.stages import StageRunner
from nova_tts.training.transcript_check import Transcriber
from nova_tts.training.usage import SOURCE_EDGE_TEST_TEACHER
from nova_tts.voice_models import list_voice_models

# ------------------------------------------------------------------ vocabulary

# Server shutdown waits for the cancelled job this long beyond the SIGTERM grace period.
SHUTDOWN_MARGIN_SECONDS = 5.0


# ------------------------------------------------------------------ the manager

TranscriberFactory = Callable[[str], AbstractContextManager[Transcriber]]
BundleVerifier = Callable[[Path, threading.Event], None]


class TrainingJobManager:
    """Pre-flight checks, the single running job, its log and persisted state.

    Every collaborator that touches the outside (``nvidia-smi``, children, Edge, the
    clock) is a keyword argument so tests run without any.
    """

    def __init__(
        self,
        *,
        store: CorpusStore | None = None,
        paths: TrainingPaths | None = None,
        settings: Callable[[], TrainingSettings] = TrainingSettings,
        params: TrainingParams | None = None,
        vram_probe: Callable[[], VramReading] = read_free_vram,
        spawn: Spawn = spawn_process,
        synthesize: Callable[..., edge_teacher.SynthesisReport] = edge_teacher.run_synthesis,
        transcriber_factory: TranscriberFactory | None = None,
        verify_bundle: BundleVerifier | None = None,
        orphan_stopper: Callable[[int], bool] | None = None,
        transcription_active: Callable[[], bool] = lambda: False,
        jobs_dir: Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = CorpusStore() if store is None else store
        self.paths = TrainingPaths.default() if paths is None else paths
        self._settings = settings
        self.params = TrainingParams() if params is None else params
        self._vram_probe = vram_probe
        self._spawn = spawn
        self._synthesize = synthesize
        self._transcriber_factory = transcriber_factory or self._default_transcriber
        self._verify_bundle = verify_bundle or self._default_verify
        self._orphan_stopper = orphan_stopper or self._stop_orphan
        self._transcription_active = transcription_active
        self._jobs_dir = self.store.root / JOBS_DIR_NAME if jobs_dir is None else jobs_dir
        # Reads ``self._jobs_dir`` on every call: tests reassign it after construction.
        self._state = JobStateStore(lambda: self._jobs_dir)
        self._clock = clock
        self._lock = threading.RLock()
        self._job: Job | None = None
        self._thread: threading.Thread | None = None
        self._recovered = False
        self._last: dict[str, Any] | None = None
        # Every collaborator reads the attributes above on each call: tests reassign them
        # after construction, and ``evaluate`` must never run under ``_lock``.
        self._preflight = PreflightChecker(
            store=lambda: self.store,
            paths=lambda: self.paths,
            settings=self.settings,
            vram_probe=lambda: self._vram_probe(),
            transcription_active=lambda: self._transcription_active(),
            active_job=self._active_job,
        )
        self._stages = StageRunner(
            store=lambda: self.store,
            paths=lambda: self.paths,
            params=lambda: self.params,
            settings=self.settings,
            synthesize=lambda *args, **kwargs: self._synthesize(*args, **kwargs),
            transcriber_factory=lambda model: self._transcriber_factory(model),
            verify_bundle=lambda bundle, cancel: self._verify_bundle(bundle, cancel),
            vram_probe=lambda: self._vram_probe(),
            clock=lambda: self._clock(),
            tracked_spawn=self._tracked_spawn,
            child_env=self._child_env,
            workdir=self._workdir,
            persist=self._persist,
            prune=self._prune_job_files,
            set_last=self._set_last,
        )

    # ------------------------------------------------------------ pre-flight

    def settings(self) -> TrainingSettings:
        return self._settings()

    def evaluate_preflight(self, corpus: str | None = None, name: str | None = None) -> Preflight:
        """Every check with its reason; blocking (``nvidia-smi``, files), call it from a thread."""
        return self._preflight.evaluate(corpus, name)

    def _other_job_check(self) -> Check:
        return self._preflight.other_job_check()

    def _transcription_check(self) -> Check:
        return self._preflight.transcription_check()

    def _active_job(self) -> Job | None:
        with self._lock:
            return self._job

    # ------------------------------------------------------------ status

    def job_active(self) -> bool:
        """Whether a job holds the GPU: from ``start`` until its worker has settled it.

        Done, failed (an exited child included) and cancelled are settled; ``cancelling``
        is not, because the child may still be on the GPU.
        """
        with self._lock:
            job = self._job
        return job is not None and job.active

    def status(self) -> dict[str, Any] | None:
        """The running job, else the latest finished one, else ``None``."""
        with self._lock:
            job, last = self._job, self._last
        return job.snapshot() if job is not None else last

    def read_log(self, offset: int = 0, limit: int = LOG_PAGE_LINES) -> dict[str, Any]:
        with self._lock:
            job, last = self._job, self._last
        if job is not None:
            return {"job_id": job.id, **job.log.read(offset, limit)}
        if last is not None:  # after a restart: the log file of the last job
            return {"job_id": last["id"], **self._read_log_file(last, offset, limit)}
        return {"job_id": None, "start": 0, "lines": [], "next": 0, "total": 0}

    def _read_log_file(self, job: dict[str, Any], offset: int, limit: int) -> dict[str, Any]:
        try:
            lines = (self._workdir(job["corpus"], job["id"]) / LOG_FILE).read_text(encoding="utf-8").splitlines()
        except (OSError, KeyError, ValueError):
            lines = []
        start = min(max(offset, 0), len(lines))
        page = lines[start : start + limit]
        return {"start": start, "lines": page, "next": start + len(page), "total": len(lines)}

    def join(self, timeout: float | None = None) -> None:
        """Wait for the worker thread (tests; the server never waits)."""
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout)

    # ------------------------------------------------------------ start and cancel

    def start(self, request: StartRequest) -> dict[str, Any]:
        """Check, then run the job in a worker thread; raises ``TrainingError`` with the reasons.

        The slow checks (``nvidia-smi``, files) run without the manager's lock; under the lock
        only the cheap exclusivity checks are repeated and the job is registered.
        """
        sentences = self._sentences_of(request)
        preflight = self.evaluate_preflight(request.corpus, request.name)
        if not preflight.can_start:
            raise self._refusal(preflight)
        corpus = self.store.get(request.corpus)
        known = list_voice_models(self.paths.voice_root)
        name = check_model_name(request.name, [model.name for model in known])
        is_edge = corpus.source == SOURCE_EDGE_TEST_TEACHER
        job_id = f"job-{time.strftime('%Y%m%d-%H%M%S', time.localtime(self._clock()))}-{secrets.token_hex(2)}"
        voice_id = new_model_id(model.id for model in known)
        workdir = self._workdir(corpus.slug, job_id)
        stage_ids = [
            STAGE_ENVIRONMENT,
            STAGE_SYNTHESIS if is_edge else STAGE_PREPARATION,
            STAGE_QUALITY,
            STAGE_TRAINING,
            STAGE_EXPORT,
        ]
        with self._lock:
            # Another start or a transcription may have begun since the pre-flight looked.
            # Once the job is registered, POST /offer refuses new stages; the core checks
            # for a stage that connected meanwhile once this returns.
            fresh = {check.id: check for check in (self._other_job_check(), self._transcription_check())}
            if any(check.status == FAIL for check in fresh.values()):
                raise self._refusal(Preflight(tuple(fresh.get(check.id, check) for check in preflight.checks)))
            job = Job(
                id=job_id,
                corpus=corpus.slug,
                name=name,
                voice_id=voice_id,
                usage=corpus.usage_label(),
                source=corpus.source or "",
                stages=[StageState(stage_id) for stage_id in stage_ids],
                log=JobLog(workdir / LOG_FILE),
                started_at=self._clock(),
            )
            self._job = job
            thread = threading.Thread(
                target=self._stages.run, args=(job, request, sentences), name=f"matcha-training-{job_id}", daemon=True
            )
            self._thread = thread
        self._persist(job)
        job.log.append(f"訓練工作 {job_id}：語料 {corpus.slug}，聲線模型「{name}」（ID {voice_id}），標示 {job.usage}")
        thread.start()
        return job.snapshot()

    @staticmethod
    def _refusal(preflight: Preflight) -> TrainingError:
        reasons = "；".join(f"{check.label}：{check.reason}" for check in preflight.checks if check.status == FAIL)
        return TrainingError(f"目前不能開始訓練：{reasons}", 409, preflight=preflight)

    def cancel(self) -> dict[str, Any] | None:
        """Ask the running job to stop; ``None`` when nothing is running.

        Whether the job is still running is decided under the job's lock, so a job that
        has just finished is never turned back into ``cancelling``.
        """
        with self._lock:
            job = self._job
        if job is None:
            return None
        with job.lock:
            if not job.active:
                return None
            job.status = JOB_CANCELLING
            job.message = "正在取消，釋放 GPU…"
            job.cancel.set()
        job.log.append("收到取消要求")
        return job.snapshot()

    def shutdown(self, timeout: float | None = None) -> None:
        """Cancel the running job and wait for its child to be gone; for the server's shutdown.

        The worker sends SIGTERM and, after the grace period, SIGKILL. If it has not finished
        within ``timeout`` (default: the grace period plus a margin) the child is killed
        outright, so the GPU is free when the server exits. Blocking: run it in a thread.
        """
        with self._lock:
            job, thread = self._job, self._thread
        if job is None or thread is None or not job.active:
            return
        self.cancel()
        limit = self.settings().cancel_grace_seconds + SHUTDOWN_MARGIN_SECONDS if timeout is None else timeout
        thread.join(limit)
        if thread.is_alive():
            child = job.process
            if child is not None:
                logger.warning("Training job %s did not stop in %.0f s; killing its child", job.id, limit)
                child.kill()
            thread.join(SHUTDOWN_MARGIN_SECONDS)

    def _sentences_of(self, request: StartRequest) -> list[str] | None:
        """The sentences an Edge job synthesises; validated before anything is created."""
        try:
            corpus = self.store.get(request.corpus)
        except CorpusError:
            return None  # the pre-flight check reports it
        if corpus.source != SOURCE_EDGE_TEST_TEACHER:
            return None
        try:
            if request.voice is not None and request.voice not in edge_teacher.EDGE_ZH_TW_VOICES:
                raise CorpusError("不明的 Edge 聲音")
            if request.sentences is not None:
                return self._resolved_sentences(request.sentences)
            if request.preset is not None:
                return select_preset(request.preset)
        except CorpusError as exc:
            raise TrainingError(exc.message, exc.status) from exc
        raise TrainingError("Edge 語料要選擇份量（" + "、".join(PRESETS) + "）或提供朗讀文字")

    @staticmethod
    def _resolved_sentences(raw: str) -> list[str]:
        """An administrator's list, refused with 409 while any digit is left unexpanded.

        The same review as ``POST /api/tts/training/text-preview``, so a list that shows
        ``ok`` there is accepted here.
        """
        review = review_text_list(raw)
        if review.ok:
            return [item.text for item in review.sentences]
        unresolved = [
            {"index": item.index, "text": fragment.text, "reason": fragment.reason}
            for item in review.sentences
            for fragment in item.unresolved
        ]
        listing = "；".join(f"第 {entry['index']} 句「{entry['text']}」" for entry in unresolved)
        raise TrainingError(
            f"有數字無法確定怎麼念，請先改寫或移除再開始：{listing}", 409, extra={"unresolved": unresolved}
        )

    # -- children (the work lives in ``children``; these keep the late-bound attributes)

    def _tracked_spawn(self, job: Job) -> Spawn:
        return children.tracked_spawn(job, self._spawn, self._persist)

    def _child_env(self) -> dict[str, str]:
        return children.child_env(self.paths)

    def _default_transcriber(self, model: str) -> AbstractContextManager[Transcriber]:
        with self._lock:
            job = self._job
        return children.default_transcriber(
            model,
            job=job,
            spawn=self._spawn,
            tracked=None if job is None else self._tracked_spawn(job),
            root=self.paths.root,
            utterance_timeout=self.settings().whisper_utterance_timeout_seconds,
        )

    def _default_verify(self, bundle: Path, cancel: threading.Event) -> None:
        children.default_verify(
            bundle, cancel, spawn=self._spawn, root=self.paths.root,
            grace_seconds=self.settings().cancel_grace_seconds,
        )

    def _stop_orphan(self, pid: int) -> bool:
        return stop_orphan_training(pid, grace_seconds=self.settings().cancel_grace_seconds)

    # -- persistence

    def _workdir(self, slug: str, job_id: str) -> Path:
        return self.store.root / slug / "jobs" / job_id

    def _persist(self, job: Job) -> None:
        self._state.persist(job)

    def _set_last(self, snapshot: dict[str, Any]) -> None:
        with self._lock:
            self._last = snapshot

    def _prune_job_files(self) -> None:
        self._state.prune()

    def recover(self) -> None:
        """Once per process, at startup: jobs that were running when the server stopped are failed.

        Their children (training, export or the Whisper worker, by the pid saved in the job
        state) are stopped first, escalating to SIGKILL, so the GPU is free before the server
        accepts a request. Blocking: the server runs it in a worker thread.
        """
        with self._lock:
            if self._recovered:
                return
            self._recovered = True
        latest = self._state.mark_interrupted(self._orphan_stopper, self._clock)
        if latest is not None:
            with self._lock:
                self._last = latest
