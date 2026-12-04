# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
# Adapted from core/nova_core/server/tts_training_jobs.py on the jetson-orin branch.
# Modified by HongXian0903, 2026.

"""The worker side of a training job: ``run`` and the five stage bodies.

``StageRunner`` owns no manager lock. Every collaborator that tests reassign after the
manager is built (corpus store, parameters, injected callables) is read through a
callback on each use, and the manager's ``_last`` snapshot is updated through
``set_last``, which takes the manager's lock itself. Stage and job state is guarded by
the job's own lock.
"""

from __future__ import annotations

import shutil
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from nova_core.utils.logging import logger

from nova_tts.training import edge_teacher
from nova_tts.training.asr import TranscriberError
from nova_tts.training.bundle import install_voice_model, source_description
from nova_tts.training.corpus import CorpusError, CorpusStore
from nova_tts.training.gpu_probe import VramReading
from nova_tts.training.job_model import (
    JOB_CANCELLED,
    JOB_DONE,
    JOB_FAILED,
    LOG_FILE,
    STAGE_CANCELLED,
    STAGE_DONE,
    STAGE_ENVIRONMENT,
    STAGE_EXPORT,
    STAGE_FAILED,
    STAGE_LABELS,
    STAGE_PREPARATION,
    STAGE_QUALITY,
    STAGE_RUNNING,
    STAGE_SYNTHESIS,
    STAGE_TRAINING,
    STEP_PATTERN,
    Job,
    JobCancelled,
    JobFailed,
    StageState,
    StartRequest,
    TrainingParams,
    TrainingPaths,
    TrainingSettings,
)
from nova_tts.training.manifest import build_manifest
from nova_tts.training.preflight import explain
from nova_tts.training.preparation import (
    PreparationReport,
    check_quality,
    convert_uploads,
)
from nova_tts.training.processes import Spawn, run_process
from nova_tts.training.transcript_check import Transcriber, verify_with_asr
from nova_tts.training.usage import SOURCE_EDGE_TEST_TEACHER


class StageRunner:
    """Runs one job's stages in order on the worker thread."""

    def __init__(
        self,
        *,
        store: Callable[[], CorpusStore],
        paths: Callable[[], TrainingPaths],
        params: Callable[[], TrainingParams],
        settings: Callable[[], TrainingSettings],
        synthesize: Callable[..., edge_teacher.SynthesisReport],
        transcriber_factory: Callable[[str], AbstractContextManager[Transcriber]],
        verify_bundle: Callable[[Path, threading.Event], None],
        vram_probe: Callable[[], VramReading],
        clock: Callable[[], float],
        tracked_spawn: Callable[[Job], Spawn],
        child_env: Callable[[], dict[str, str]],
        workdir: Callable[[str, str], Path],
        persist: Callable[[Job], None],
        prune: Callable[[], None],
        set_last: Callable[[dict[str, Any]], None],
    ) -> None:
        self._store = store
        self._paths = paths
        self._params = params
        self._settings = settings
        self._synthesize = synthesize
        self._transcriber_factory = transcriber_factory
        self._verify_bundle = verify_bundle
        self._vram_probe = vram_probe
        self._clock = clock
        self._tracked_spawn = tracked_spawn
        self._child_env = child_env
        self._workdir = workdir
        self._persist = persist
        self._prune = prune
        self._set_last = set_last

    @property
    def store(self) -> CorpusStore:
        return self._store()

    @property
    def paths(self) -> TrainingPaths:
        return self._paths()

    @property
    def params(self) -> TrainingParams:
        return self._params()

    def run(self, job: Job, request: StartRequest, sentences: list[str] | None) -> None:
        workdir = self._workdir(job.corpus, job.id)
        try:
            self._environment(job, workdir)
            if sentences is not None:
                self._synthesis(job, request, sentences)
            else:
                self._preparation(job, workdir)
            self._quality(job, workdir)
            result = self._training(job, workdir)
            self._export(job, workdir, result)
            with job.lock:
                job.status = JOB_DONE
                job.message = f"完成：聲線模型「{job.name}」已寫入清單（{job.usage}）"
        except JobCancelled:
            with job.lock:
                job.status = JOB_CANCELLED
                job.message = "已取消，語料保留，訓練進度不保留，GPU 已釋放"
                for stage in job.stages:
                    if stage.status == STAGE_RUNNING:
                        stage.status = STAGE_CANCELLED
        except JobFailed as exc:
            self._fail(job, str(exc))
        except CorpusError as exc:
            self._fail(job, exc.message)
        except Exception as exc:
            logger.exception("Matcha training job %s failed", job.id)
            self._fail(job, f"{type(exc).__name__}: {exc}")
        finally:
            self._finish(job, workdir)

    def _fail(self, job: Job, reason: str) -> None:
        with job.lock:
            job.status = JOB_FAILED
            job.error = reason
            job.message = f"失敗：{reason}"
            for stage in job.stages:
                if stage.status == STAGE_RUNNING:
                    stage.status = STAGE_FAILED
        job.log.append(f"失敗：{reason}")

    def _finish(self, job: Job, workdir: Path) -> None:
        with job.lock:
            job.finished_at = self._clock()
            job.process = None
        job.log.append(f"工作結束：{job.status}")
        job.log.close()
        for child in workdir.iterdir() if workdir.is_dir() else ():
            if child.name == LOG_FILE:
                continue
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
        self._set_last(job.snapshot())
        self._persist(job)
        self._prune()

    # -- stage plumbing

    def _begin(self, job: Job, stage_id: str, detail: str = "") -> StageState:
        if job.cancel.is_set():
            raise JobCancelled
        with job.lock:
            stage = job.stage(stage_id)
            stage.status, stage.detail, stage.started_at = STAGE_RUNNING, detail, self._clock()
            job.message = STAGE_LABELS[stage_id]
        job.log.append(f"[{STAGE_LABELS[stage_id]}] 開始")
        self._persist(job)
        return stage

    def _end(self, job: Job, stage: StageState, detail: str | None = None, *, cancellable: bool = True) -> None:
        if cancellable and job.cancel.is_set():
            raise JobCancelled
        with job.lock:
            stage.status, stage.progress = STAGE_DONE, 1.0
            stage.seconds = self._clock() - (stage.started_at or self._clock())
            if detail is not None:
                stage.detail = detail
        job.log.append(f"[{STAGE_LABELS[stage.id]}] 完成：{stage.detail}（{stage.seconds:.0f} 秒）")
        self._persist(job)

    def _update(self, job: Job, stage: StageState, progress: float, detail: str) -> None:
        with job.lock:
            stage.progress, stage.detail = min(max(progress, 0.0), 1.0), detail

    # -- stages

    def _environment(self, job: Job, workdir: Path) -> None:
        stage = self._begin(job, STAGE_ENVIRONMENT)
        missing = self.paths.missing()
        if missing:
            raise JobFailed(f"找不到 {'、'.join(missing)}")
        workdir.mkdir(parents=True, exist_ok=True)
        self._end(job, stage, "訓練環境與底模權重已就緒")

    def _synthesis(self, job: Job, request: StartRequest, sentences: list[str]) -> None:
        stage = self._begin(job, STAGE_SYNTHESIS, f"{len(sentences)} 句")
        voice = request.voice or edge_teacher.DEFAULT_VOICE

        def on_progress(item: edge_teacher.Progress) -> None:
            self._update(job, stage, item.index / max(item.total, 1), f"{item.index}/{item.total}")
            if item.status in (edge_teacher.STATUS_REJECTED, edge_teacher.STATUS_FAILED):
                job.log.append(f"[合成] 第 {item.index} 句 {item.status}：{item.reason}")

        report = self._synthesize(
            self.store, job.corpus, sentences, voice=voice, cancel=job.cancel, on_progress=on_progress
        )
        if report.cancelled or job.cancel.is_set():
            raise JobCancelled
        if report.aborted:
            raise JobFailed(
                f"Edge 連續拒絕合成要求，已中止（已存 {report.stored} 句，保留可續做）；請稍後再開始"
            )
        summary = (
            f"新增 {report.stored} 句，略過 {report.skipped}，不合格 {report.rejected}，失敗 {report.failed}，"
            f"待校對 {report.needs_review}"
        )
        if not report.stored and not report.skipped:
            raise JobFailed("沒有合成出任何句子：" + summary)
        self._end(job, stage, summary)

    def _preparation(self, job: Job, workdir: Path) -> None:
        stage = self._begin(job, STAGE_PREPARATION)
        self._check_trainable(job)
        report = convert_uploads(
            self.store, job.corpus, workdir, cancel=job.cancel,
            on_progress=lambda done, total: self._update(job, stage, done / max(total, 1), f"{done}/{total}"),
        )
        self._log_excluded(job, "整理", report)
        if report.cancelled:
            raise JobCancelled
        self._end(job, stage, f"轉成 16 kHz 單聲道 {report.done} 句，排除 {len(report.excluded)} 句")

    def _quality(self, job: Job, workdir: Path) -> None:
        stage = self._begin(job, STAGE_QUALITY)
        # Training starts only from a fully confirmed corpus: after the Edge synthesis too.
        self._check_trainable(job)
        settings = self._settings()
        audio = check_quality(
            self.store, job.corpus, workdir, cancel=job.cancel,
            on_progress=lambda done, total: self._update(job, stage, 0.3 * done / max(total, 1), f"音檔 {done}/{total}"),
        )
        self._log_excluded(job, "音檔品質", audio)
        if audio.cancelled:
            raise JobCancelled
        job.log.append(f"[品質檢查] 音檔檢查：通過 {audio.done} 句，排除 {len(audio.excluded)} 句")
        if not audio.done:
            raise JobFailed("沒有任何句子通過音檔品質檢查")
        job.log.append(f"[品質檢查] Whisper（{settings.whisper_model}，CPU）比對逐字稿；這一步需要一段時間")
        try:
            with self._transcriber_factory(settings.whisper_model) as transcribe:
                report = verify_with_asr(
                    self.store, job.corpus, transcribe, min_similarity=settings.min_similarity, cancel=job.cancel,
                    on_progress=lambda done, total: self._update(
                        job, stage, 0.3 + 0.7 * done / max(total, 1), f"逐字稿比對 {done}/{total}"
                    ),
                )
        except TranscriberError as exc:
            if job.cancel.is_set():  # the cancel killed the child; that is not a failure
                raise JobCancelled from exc
            raise JobFailed(str(exc)) from exc
        finally:
            with job.lock:
                job.process = None
            self._persist(job)
        if report.cancelled or job.cancel.is_set():
            raise JobCancelled
        for mismatch in report.excluded:
            job.log.append(f"[品質檢查] 排除第 {mismatch.line_id} 句：相似度 {mismatch.similarity:.2f}（念出「{mismatch.heard}」，文字「{mismatch.expected}」）")
        # Training refuses a corpus that is not fully confirmed: check once more, now.
        self._check_trainable(job)
        remaining = self.store.get(job.corpus).counts.confirmed
        job.note(lines=remaining)
        self._end(job, stage, f"{remaining} 句可訓練；音檔排除 {len(audio.excluded)} 句，逐字稿不符排除 {len(report.excluded)} 句")

    def _check_trainable(self, job: Job) -> None:
        corpus = self.store.get(job.corpus)
        trainability = corpus.trainability()
        if not trainability.trainable:
            raise JobFailed("語料不能訓練：" + explain(trainability.reasons, corpus.counts))

    def _log_excluded(self, job: Job, label: str, report: PreparationReport) -> None:
        for item in report.excluded:
            job.log.append(f"[{label}] 排除第 {item.line_id} 句：{'、'.join(item.reasons)}")

    def _training(self, job: Job, workdir: Path) -> dict[str, Any]:
        stage = self._begin(job, STAGE_TRAINING)
        lines = self.store.get(job.corpus).training_lines()
        manifest = build_manifest(lines, workdir, self.paths.base_assets, tools_dir=self.paths.tools_dir)
        for line_id, reason in manifest.skipped:
            job.log.append(f"[訓練] 略過第 {line_id} 句：{reason}")
        if not manifest.written:
            raise JobFailed("沒有可以訓練的句子")
        params = self.params
        checkpoints = workdir / "checkpoints"
        command = [
            str(self.paths.training_python), str(self.paths.tools_dir / "train_matcha.py"),
            "--manifest", str(manifest.manifest),
            "--base-ckpt", str(self.paths.base_checkpoint),
            "--out-dir", str(checkpoints),
            "--batch-size", str(params.batch_size),
            "--epochs", str(params.epochs),
            "--max-steps", str(params.max_steps),
            "--lr", str(params.learning_rate),
            "--encoder-lr-scale", str(params.encoder_lr_scale),
            "--num-workers", str(params.num_workers),
        ]
        started = self._clock()
        self._update(job, stage, 0.0, f"{manifest.written} 句")
        job.note(lines=manifest.written, training_started_at=started)

        def on_line(text: str) -> None:
            job.log.append(text)
            match = STEP_PATTERN.search(text)
            if match:
                step, total = int(match.group(1)), int(match.group(2))
                loss = f"，損失 {match.group(3)}" if match.group(3) else ""
                self._update(job, stage, step / max(total, 1), f"步數 {step}/{total}{loss}")
                job.note(step=step, total_steps=total)

        sampler_stop = threading.Event()
        sampler = threading.Thread(target=self._sample_vram, args=(job, sampler_stop), daemon=True)
        sampler.start()
        try:
            result = run_process(
                self._tracked_spawn(job), command, self._child_env(), self.paths.root, on_line, job.cancel,
                grace_seconds=self._settings().cancel_grace_seconds,
            )
        finally:
            sampler_stop.set()
            sampler.join(5)
        with job.lock:
            job.process = None
        job.note(training_seconds=round(self._clock() - started, 1))
        if result.cancelled or job.cancel.is_set():
            raise JobCancelled
        if result.returncode != 0:
            raise JobFailed(f"訓練程序失敗（結束碼 {result.returncode}），詳見日誌")
        checkpoint = next((p for p in (checkpoints / "best.pt", checkpoints / "last.pt") if p.is_file()), None)
        if checkpoint is None:
            raise JobFailed("訓練結束但沒有產生權重檔")
        self._end(job, stage, f"{job.metrics.get('step', '?')} 步，{job.metrics['training_seconds']:.0f} 秒")
        return {"checkpoint": checkpoint, "lexicon": manifest.lexicon}

    def _sample_vram(self, job: Job, stop: threading.Event) -> None:
        """Record the lowest free memory seen while training, to calibrate the threshold."""
        interval = self.params.vram_sample_seconds
        if interval <= 0:
            return
        while True:
            reading = self._vram_probe()
            if reading.free_mib is not None:
                with job.lock:
                    low = job.metrics.get("min_free_vram_mib")
                    if low is None or reading.free_mib < low:
                        job.metrics["min_free_vram_mib"] = reading.free_mib
                        job.log.append(f"[訓練] 剩餘顯存 {reading.free_mib} MiB")
            if stop.wait(interval):
                return

    def _export(self, job: Job, workdir: Path, trained: dict[str, Any]) -> None:
        stage = self._begin(job, STAGE_EXPORT)
        staging = workdir / "export"
        command = [
            str(self.paths.training_python), str(self.paths.tools_dir / "export_matcha_onnx.py"),
            "--ckpt", str(trained["checkpoint"]),
            "--output-dir", str(staging),
            "--base-assets", str(self.paths.base_assets),
            "--lexicon", str(trained["lexicon"]),
        ]
        result = run_process(
            self._tracked_spawn(job), command, self._child_env(), self.paths.root,
            lambda text: job.log.append(text), job.cancel, grace_seconds=self._settings().cancel_grace_seconds,
        )
        if result.cancelled or job.cancel.is_set():
            raise JobCancelled
        if result.returncode != 0:
            raise JobFailed(f"匯出程序失敗（結束碼 {result.returncode}），詳見日誌")
        self._update(job, stage, 0.6, "檢查 sherpa-onnx 能否載入")
        self._verify_bundle(staging, job.cancel)
        if job.cancel.is_set():
            raise JobCancelled
        corpus = self.store.get(job.corpus)
        detail = ""
        if corpus.source == SOURCE_EDGE_TEST_TEACHER:
            detail = "Edge test teacher"
        install_voice_model(
            staging,
            job.voice_id,
            name=job.name,
            usage=corpus.usage_label(),
            source=source_description(corpus.source or "unknown", detail),
            root=self.paths.voice_root,
        )
        # The model is in the list now: a late cancel must not report it as cancelled.
        self._end(job, stage, f"models/tts/{job.voice_id}/", cancellable=False)
