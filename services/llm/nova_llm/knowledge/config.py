# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Configuration for the embedded Haystack + Qdrant knowledge engine."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_EMBEDDING_HOST = "127.0.0.1"
DEFAULT_EMBEDDING_PORT = 11437
DEFAULT_EMBEDDING_URL = f"http://{DEFAULT_EMBEDDING_HOST}:{DEFAULT_EMBEDDING_PORT}/v1"
DEFAULT_EMBEDDING_MODEL = "bge-m3"
DEFAULT_EMBEDDING_DIM = 1024
DEFAULT_EMBEDDING_POOLING = "cls"
# Context window assumed for an embedding model without a curated or saved size.
DEFAULT_EMBEDDING_CONTEXT = 2048
DEFAULT_EMBEDDING_API_KEY = "local"
DEFAULT_SIMILARITY_THRESHOLD = 0.2
# Scores are only comparable within one model. bge-m3, measured 2026-12-25: questions a
# passage answers score 0.47 or more, unrelated ones mostly below 0.43. Chunks cut at headings
# keep every answer above it too (50 questions, lowest 0.48).
# shortcut: other models keep the permissive default, measure one before adding it here.
MODEL_SIMILARITY_THRESHOLDS = {"bge-m3": 0.42}
MODEL_CONFIDENT_SCORES = {"bge-m3": 0.47}
DEFAULT_MAX_UPLOAD_BYTES = 20 * 1024 * 1024

_REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_STORAGE_DIR = _REPO_ROOT / "data" / "knowledge"
DEFAULT_MODELS_DIR = _REPO_ROOT / "models" / "knowledge"


class KnowledgeError(RuntimeError):
    """Safe, operator-facing failure description for knowledge operations."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = int(status_code)


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


def _env_float(name: str, default: float | None, *, minimum: float = 0.0,
               maximum: float = 1.0) -> float | None:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if value < minimum or value > maximum:
        return default
    return value


@dataclass(frozen=True)
class KnowledgeConfig:
    """Resolved settings for the local knowledge store and embedding endpoint."""

    embedding_url: str = DEFAULT_EMBEDDING_URL
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_dim: int = DEFAULT_EMBEDDING_DIM
    storage_dir: Path = DEFAULT_STORAGE_DIR
    embedding_api_key: str = DEFAULT_EMBEDDING_API_KEY
    # ``None`` uses the threshold of the active embedding model.
    similarity_threshold: float | None = None
    retrieval_timeout: float = 8.0
    index_timeout: float = 60.0
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES

    @classmethod
    def from_environment(cls) -> "KnowledgeConfig":
        raw_dir = (os.getenv("NOVA_KNOWLEDGE_DIR") or "").strip()
        storage_dir = Path(raw_dir).expanduser() if raw_dir else DEFAULT_STORAGE_DIR
        return cls(
            embedding_url=(os.getenv("NOVA_EMBEDDING_URL") or DEFAULT_EMBEDDING_URL)
            .strip()
            .rstrip("/"),
            embedding_model=(os.getenv("NOVA_EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL).strip(),
            embedding_dim=_env_int("NOVA_EMBEDDING_DIM", DEFAULT_EMBEDDING_DIM, minimum=1),
            storage_dir=storage_dir,
            embedding_api_key=(
                os.getenv("NOVA_EMBEDDING_API_KEY") or DEFAULT_EMBEDDING_API_KEY
            ).strip(),
            similarity_threshold=_env_float(
                "NOVA_KNOWLEDGE_SIMILARITY_THRESHOLD",
                None,
                minimum=0.0,
                maximum=1.0,
            ),
        )

    def threshold_for(self, model_id: str) -> float:
        """The lowest similarity that counts as a match for this embedding model."""
        if self.similarity_threshold is not None:
            return self.similarity_threshold
        return MODEL_SIMILARITY_THRESHOLDS.get(model_id, DEFAULT_SIMILARITY_THRESHOLD)

    @property
    def configured(self) -> bool:
        return bool(self.embedding_url and self.embedding_model and self.embedding_dim > 0)
