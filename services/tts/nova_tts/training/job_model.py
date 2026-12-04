# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
# Adapted from core/nova_core/server/tts_training_jobs.py on the jetson-orin branch.
# Modified by HongXian0903, 2026.

"""The vocabulary and data of a training job: ids, settings, request, log and ``Job``.

Split out of ``jobs`` unchanged; ``jobs`` re-exports every name here."""

from __future__ import annotations

import collections
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nova_tts.training.asr import DEFAULT_MODEL as DEFAULT_WHISPER_MODEL
from nova_tts.training.asr import UTTERANCE_TIMEOUT_SECONDS
from nova_tts.training.gpu_guard import DEFAULT_MIN_FREE_VRAM_GB, FAIL, Check
from nova_tts.training.processes import DEFAULT_GRACE_SECONDS
from nova_tts.training.transcript_check import DEFAULT_MIN_SIMILARITY
from nova_tts.voice_models import VOICE_MODELS_ROOT
from nova_core.utils.paths import get_project_root

# ------------------------------------------------------------------ vocabulary

STAGE_ENVIRONMENT = "environment"
STAGE_SYNTHESIS = "synthesis"
STAGE_PREPARATION = "preparation"
STAGE_QUALITY = "quality"
STAGE_TRAINING = "training"
STAGE_EXPORT = "export"
STAGE_LABELS = {
    STAGE_ENVIRONMENT: "準備訓練環境",
    STAGE_SYNTHESIS: "合成語料（Edge 測試用老師）",
    STAGE_PREPARATION: "整理語料",
    STAGE_QUALITY: "品質檢查",
    STAGE_TRAINING: "訓練（以底模為起點）",
    STAGE_EXPORT: "寫入聲線模型清單",
}
# Share of the overall progress bar; the Whisper check and the training run dominate.
STAGE_WEIGHTS = {
    STAGE_ENVIRONMENT: 2,
    STAGE_SYNTHESIS: 20,
    STAGE_PREPARATION: 8,
    STAGE_QUALITY: 15,
    STAGE_TRAINING: 55,
    STAGE_EXPORT: 5,
}

STAGE_PENDING, STAGE_RUNNING, STAGE_DONE, STAGE_FAILED, STAGE_CANCELLED = (
    "pending", "running", "done", "failed", "cancelled",
)
JOB_RUNNING, JOB_CANCELLING, JOB_DONE, JOB_FAILED, JOB_CANCELLED = (
    "running", "cancelling", "done", "failed", "cancelled",
)
ACTIVE_STATUSES = (JOB_RUNNING, JOB_CANCELLING)

CHECK_ENVIRONMENT = "environment"
CHECK_OTHER_JOB = "other_job"
CHECK_TRANSCRIPTION = "transcription"
CHECK_EDGE = "edge_acknowledgement"
CHECK_CORPUS = "corpus"
CHECK_NAME = "model_name"
CHECK_SIZE = "corpus_size"

# Below about 15 minutes of speech a corpus only gets a reminder (spec decision 15).
SMALL_CORPUS_SECONDS = 15 * 60
LOG_MEMORY_LINES = 2000
LOG_LINE_CHARS = 2000
LOG_PAGE_LINES = 500
KEEP_JOB_FILES = 20
JOBS_DIR_NAME = ".jobs"
LOG_FILE = "log.txt"
STEP_PATTERN = re.compile(r"step=(\d+)/(\d+)(?:\s+loss=([0-9.]+))?")
INTERRUPTED_MESSAGE = "伺服器重新啟動，訓練工作已中斷"


# ------------------------------------------------------------------ data

class TrainingError(Exception):
    """A request problem; ``status`` is the HTTP status a route should answer with."""

    def __init__(
        self,
        message: str,
        status: int = 400,
        *,
        preflight: Preflight | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.preflight = preflight
        self.extra = extra or {}


@dataclass(frozen=True)
class Preflight:
    checks: tuple[Check, ...]

    @property
    def can_start(self) -> bool:
        return not any(check.status == FAIL for check in self.checks)

    def to_dict(self) -> dict[str, Any]:
        return {"can_start": self.can_start, "checks": [check.to_dict() for check in self.checks]}


@dataclass(frozen=True)
class TrainingSettings:
    min_free_vram_gb: float = DEFAULT_MIN_FREE_VRAM_GB
    whisper_model: str = DEFAULT_WHISPER_MODEL
    min_similarity: float = DEFAULT_MIN_SIMILARITY
    cancel_grace_seconds: float = DEFAULT_GRACE_SECONDS
    whisper_utterance_timeout_seconds: float = UTTERANCE_TIMEOUT_SECONDS


@dataclass(frozen=True)
class TrainingParams:
    """Hyper-parameters of the fine-tuning run (not part of the request)."""

    batch_size: int = 16
    epochs: int = 35
    max_steps: int = 0
    learning_rate: float = 1e-4
    encoder_lr_scale: float = 0.2
    num_workers: int = 2
    vram_sample_seconds: float = 15.0


@dataclass(frozen=True)
class TrainingPaths:
    root: Path
    training_python: Path
    base_checkpoint: Path
    base_assets: Path
    tools_dir: Path
    voice_root: Path

    @classmethod
    def default(cls, voice_root: Path | None = None) -> TrainingPaths:
        root = get_project_root()
        return cls(
            root=root,
            training_python=root / ".local" / "matcha-train" / "venv" / "bin" / "python",
            base_checkpoint=root / ".local" / "matcha-base" / "pytorch_model_sherpa.bin",
            base_assets=root / "models" / "tts" / "matcha-icefall-zh-en",
            tools_dir=root / "integrations" / "matcha-train" / "scripts",
            voice_root=VOICE_MODELS_ROOT if voice_root is None else voice_root,
        )

    def missing(self) -> list[str]:
        needed = {
            "訓練環境 .local/matcha-train/venv/": self.training_python,
            "底模權重 .local/matcha-base/pytorch_model_sherpa.bin": self.base_checkpoint,
            "底模資源 models/tts/matcha-icefall-zh-en/tokens.txt": self.base_assets / "tokens.txt",
            "底模資源 models/tts/matcha-icefall-zh-en/lexicon.txt": self.base_assets / "lexicon.txt",
            "底模資源 models/tts/matcha-icefall-zh-en/vocos-16khz-univ.onnx": self.base_assets / "vocos-16khz-univ.onnx",
        }
        return [label for label, path in needed.items() if not path.is_file()]


@dataclass(frozen=True)
class StartRequest:
    corpus: str
    name: str
    voice: str | None = None
    preset: str | None = None
    sentences: str | None = None


class JobCancelled(Exception):
    pass


class JobFailed(Exception):
    pass


@dataclass
class StageState:
    id: str
    status: str = STAGE_PENDING
    detail: str = ""
    progress: float = 0.0
    started_at: float | None = None
    seconds: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": STAGE_LABELS[self.id],
            "status": self.status,
            "detail": self.detail,
            "progress": round(self.progress, 3),
            "seconds": None if self.seconds is None else round(self.seconds, 1),
        }


class JobLog:
    """Bounded in-memory log with absolute line numbers, mirrored to a file."""

    def __init__(self, path: Path | None, capacity: int = LOG_MEMORY_LINES) -> None:
        self._lines: collections.deque[str] = collections.deque(maxlen=capacity)
        self._total = 0
        self._lock = threading.Lock()
        self._file = None
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._file = path.open("a", encoding="utf-8")

    def append(self, line: str) -> None:
        line = line.rstrip("\r\n")[:LOG_LINE_CHARS]
        with self._lock:
            self._lines.append(line)
            self._total += 1
            if self._file is not None:
                self._file.write(line + "\n")
                self._file.flush()

    def read(self, offset: int = 0, limit: int = LOG_PAGE_LINES) -> dict[str, Any]:
        """Lines from absolute line number ``offset``; ``start`` is the first one returned.

        ``start`` is later than ``offset`` when the memory buffer has already dropped
        the older lines (the full log is in the file).
        """
        with self._lock:
            first = self._total - len(self._lines)
            start = min(max(offset, first), self._total)
            lines = list(self._lines)[start - first : start - first + limit]
            return {"start": start, "lines": lines, "next": start + len(lines), "total": self._total}

    def close(self) -> None:
        with self._lock:
            if self._file is not None:
                self._file.close()
                self._file = None


@dataclass
class Job:
    id: str
    corpus: str
    name: str
    voice_id: str
    usage: str
    source: str
    stages: list[StageState]
    log: JobLog
    status: str = JOB_RUNNING
    error: str = ""
    message: str = ""
    started_at: float = 0.0
    finished_at: float | None = None
    process: Any = None  # the running child (training, export or Whisper), if any
    metrics: dict[str, Any] = field(default_factory=dict)
    cancel: threading.Event = field(default_factory=threading.Event)
    lock: threading.RLock = field(default_factory=threading.RLock)

    @property
    def active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    @property
    def pid(self) -> int | None:
        process = self.process
        return getattr(process, "pid", None) if process is not None else None

    def note(self, **metrics: Any) -> None:
        with self.lock:
            self.metrics.update(metrics)

    def stage(self, stage_id: str) -> StageState:
        return next(stage for stage in self.stages if stage.id == stage_id)

    def progress(self) -> int:
        total = sum(STAGE_WEIGHTS[stage.id] for stage in self.stages)
        done = sum(
            STAGE_WEIGHTS[stage.id] * (1.0 if stage.status == STAGE_DONE else stage.progress)
            for stage in self.stages
        )
        return 100 if self.status == JOB_DONE else min(99, int(100 * done / total))

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            current = next((s.id for s in self.stages if s.status == STAGE_RUNNING), None)
            return {
                "id": self.id,
                "corpus": self.corpus,
                "name": self.name,
                "voice_id": self.voice_id,
                "usage": self.usage,
                "source": self.source,
                "status": self.status,
                "stage": current,
                "stages": [stage.to_dict() for stage in self.stages],
                "progress": self.progress(),
                "message": self.message,
                "error": self.error,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "metrics": dict(self.metrics),
                "log_lines": self.log.read(0, 0)["total"],
            }
