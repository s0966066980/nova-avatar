# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
# Adapted from core/nova_core/server/tts_training_jobs.py on the jetson-orin branch.
# Modified by HongXian0903, 2026.

"""Pre-flight checks (開始前檢查) of a training job: a list of named checks with a reason each.

``PreflightChecker`` owns no lock. Everything that tests reassign on the manager after
construction (the VRAM probe, the transcription flag, the corpus store) is reached
through a callback, and the running job through ``active_job``, which takes the
manager's lock for its short read. ``evaluate`` itself is blocking (``nvidia-smi``,
files) and must never run under that lock.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from nova_tts.training.bundle import BundleError, check_model_name
from nova_tts.training.corpus import (
    REASON_NO_CONFIRMED_LINES,
    REASON_PENDING_LINES,
    REASON_SOURCE_MISSING,
    REASON_UNRESOLVED_DIGITS,
    REVIEW_CONFIRMED,
    CorpusError,
    CorpusStore,
)
from nova_tts.training.edge_acknowledgement import MSA_CLAUSE, require_acknowledgement
from nova_tts.training.gpu_guard import FAIL, PASS, WARN, Check, free_vram_check
from nova_tts.training.gpu_probe import VramReading
from nova_tts.training.job_model import (
    CHECK_CORPUS,
    CHECK_EDGE,
    CHECK_ENVIRONMENT,
    CHECK_NAME,
    CHECK_OTHER_JOB,
    CHECK_SIZE,
    CHECK_TRANSCRIPTION,
    SMALL_CORPUS_SECONDS,
    Job,
    Preflight,
    TrainingPaths,
    TrainingSettings,
)
from nova_tts.training.sentences import estimate_seconds
from nova_tts.training.usage import SOURCE_EDGE_TEST_TEACHER
from nova_tts.voice_models import list_voice_models


def explain(reasons: Iterable[str], counts: Any) -> str:
    """The administrator-facing sentence for ``Corpus.trainability`` reason codes."""
    messages = {
        REASON_SOURCE_MISSING: "尚未宣告語料來源",
        REASON_PENDING_LINES: f"還有 {counts.pending} 句待確認",
        REASON_NO_CONFIRMED_LINES: "沒有已確認的句子",
        REASON_UNRESOLVED_DIGITS: "有已確認的句子含無法展開的數字，請改成中文字",
    }
    return "；".join(messages[reason] for reason in reasons)


class PreflightChecker:
    """Evaluates every pre-flight check; collaborators are late-bound callbacks."""

    def __init__(
        self,
        *,
        store: Callable[[], CorpusStore],
        paths: Callable[[], TrainingPaths],
        settings: Callable[[], TrainingSettings],
        vram_probe: Callable[[], VramReading],
        transcription_active: Callable[[], bool],
        active_job: Callable[[], Job | None],
    ) -> None:
        self._store = store
        self._paths = paths
        self._settings = settings
        self._vram_probe = vram_probe
        self._transcription_active = transcription_active
        self._active_job = active_job

    def evaluate(self, corpus: str | None = None, name: str | None = None) -> Preflight:
        """Every check with its reason; blocking (``nvidia-smi``, files), call it from a thread."""
        settings = self._settings()
        checks = [
            free_vram_check(self._vram_probe(), settings.min_free_vram_gb),
            self.environment_check(),
            self.other_job_check(),
            self.transcription_check(),
        ]
        checks.extend(self._corpus_checks(corpus))
        checks.append(self._name_check(name))
        return Preflight(tuple(checks))

    def environment_check(self) -> Check:
        missing = self._paths().missing()
        if missing:
            return Check(
                CHECK_ENVIRONMENT, "訓練環境", FAIL,
                f"找不到 {'、'.join(missing)}；請執行 services/tts/scripts/setup-matcha-train.sh", {"missing": missing},
            )
        return Check(CHECK_ENVIRONMENT, "訓練環境", PASS, "訓練環境與底模權重已就緒")

    def other_job_check(self) -> Check:
        job = self._active_job()
        if job is not None and job.active:
            return Check(CHECK_OTHER_JOB, "其他訓練工作", FAIL, "已有一件進行中，同一時間只進行一件", {"job_id": job.id})
        return Check(CHECK_OTHER_JOB, "其他訓練工作", PASS, "沒有進行中的訓練工作")

    def transcription_check(self) -> Check:
        if self._transcription_active():
            return Check(
                CHECK_TRANSCRIPTION, "自動逐字稿", FAIL,
                "正在自動產生逐字稿，與訓練共用 GPU 與 CPU；請等它完成或取消後再開始",
            )
        return Check(CHECK_TRANSCRIPTION, "自動逐字稿", PASS, "沒有進行中的自動逐字稿")

    def _corpus_checks(self, slug: str | None) -> list[Check]:
        if slug is None:
            return [Check(CHECK_CORPUS, "逐字稿確認", FAIL, "尚未選擇訓練語料")]
        try:
            corpus = self._store().get(slug)
        except CorpusError as exc:
            return [Check(CHECK_CORPUS, "逐字稿確認", FAIL, exc.message)]
        checks: list[Check] = []
        is_edge = corpus.source == SOURCE_EDGE_TEST_TEACHER
        if is_edge:
            checks.append(self._edge_check(slug))
        reasons = list(corpus.trainability().reasons)
        if is_edge and not corpus.counts.confirmed:
            # The synthesis stage creates the lines; trainability is checked again after it.
            reasons = [reason for reason in reasons if reason != REASON_NO_CONFIRMED_LINES]
        counts = corpus.counts
        detail = {"pending": counts.pending, "confirmed": counts.confirmed, "excluded": counts.excluded, "reasons": reasons}
        if reasons:
            checks.append(Check(CHECK_CORPUS, "逐字稿確認", FAIL, explain(reasons, counts), detail))
        elif is_edge and not counts.confirmed:
            checks.append(Check(CHECK_CORPUS, "逐字稿確認", PASS, "合成後會再檢查一次", detail))
        else:
            checks.append(Check(CHECK_CORPUS, "逐字稿確認", PASS, f"已確認 {counts.confirmed} 句", detail))
        confirmed = [line for line in corpus.lines if line.review == REVIEW_CONFIRMED]
        if confirmed:
            seconds = sum(estimate_seconds(line.text) for line in confirmed)
            detail = {"estimated_seconds": round(seconds), "threshold_seconds": SMALL_CORPUS_SECONDS}
            if seconds < SMALL_CORPUS_SECONDS:
                checks.append(Check(
                    CHECK_SIZE, "語料份量", WARN,
                    f"估計約 {seconds / 60:.0f} 分鐘，低於約 15 分鐘；可以開始，但音質與穩定度通常較差", detail,
                ))
            else:
                checks.append(Check(CHECK_SIZE, "語料份量", PASS, f"估計約 {seconds / 60:.0f} 分鐘", detail))
        return checks

    def _edge_check(self, slug: str) -> Check:
        label = f"Edge 條文確認（{MSA_CLAUSE.reference}）"
        try:
            record = require_acknowledgement(self._store(), slug)
        except CorpusError as exc:
            return Check(CHECK_EDGE, label, FAIL, exc.message)
        return Check(CHECK_EDGE, label, PASS, "已確認", {"acknowledged_at": record.acknowledged_at})

    def _name_check(self, name: str | None) -> Check:
        try:
            cleaned = check_model_name(name, [model.name for model in list_voice_models(self._paths().voice_root)])
        except BundleError as exc:
            return Check(CHECK_NAME, "聲線模型名稱", FAIL, exc.message)
        return Check(CHECK_NAME, "聲線模型名稱", PASS, "有效且不重名", {"name": cleaned})
