# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Configuration for the embedded Haystack + Qdrant knowledge engine."""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from src.utils.files import move_to_trash, utc_trash_stamp
from src.utils.paths import get_data_dir, get_models_dir

DEFAULT_EMBEDDING_HOST = "127.0.0.1"
DEFAULT_EMBEDDING_PORT = 11437
DEFAULT_EMBEDDING_URL = f"http://{DEFAULT_EMBEDDING_HOST}:{DEFAULT_EMBEDDING_PORT}/v1"
DEFAULT_EMBEDDING_MODEL = "bge-m3"
DEFAULT_EMBEDDING_DIM = 1024
DEFAULT_EMBEDDING_POOLING = "cls"
DEFAULT_EMBEDDING_API_KEY = "local"
DEFAULT_SIMILARITY_THRESHOLD = 0.2
DEFAULT_MAX_UPLOAD_BYTES = 20 * 1024 * 1024
DEFAULT_RETRIEVAL_BUDGET_SECONDS = 2.0

DEFAULT_STORAGE_DIR = get_data_dir() / "knowledge"
DEFAULT_MODELS_DIR = get_models_dir() / "knowledge"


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


def _env_float(name: str, default: float, *, minimum: float = 0.0, maximum: float = 1.0) -> float:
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


def retrieval_budget_seconds() -> float:
    """Return the per-turn retrieval wait budget in seconds (env-overridable)."""
    return _env_float(
        "NOVA_KNOWLEDGE_RETRIEVAL_BUDGET_SECONDS",
        DEFAULT_RETRIEVAL_BUDGET_SECONDS,
        minimum=0.1,
        maximum=30.0,
    )


@dataclass(frozen=True)
class KnowledgeConfig:
    """Resolved settings for the local knowledge store and embedding endpoint."""

    embedding_url: str = DEFAULT_EMBEDDING_URL
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_dim: int = DEFAULT_EMBEDDING_DIM
    storage_dir: Path = DEFAULT_STORAGE_DIR
    embedding_api_key: str = DEFAULT_EMBEDDING_API_KEY
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD
    retrieval_budget_seconds: float = DEFAULT_RETRIEVAL_BUDGET_SECONDS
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
                DEFAULT_SIMILARITY_THRESHOLD,
                minimum=0.0,
                maximum=1.0,
            ),
            retrieval_budget_seconds=retrieval_budget_seconds(),
        )

    @property
    def configured(self) -> bool:
        return bool(self.embedding_url and self.embedding_model and self.embedding_dim > 0)


def archive_to_deleted(
    source: Path,
    deleted_root: Path,
    *,
    item_id: str = "",
    name: str | None = None,
    copy: bool = False,
) -> Path:
    """Archive a deleted or superseded file or directory into ``deleted_root``."""
    stamp = utc_trash_stamp()
    if name:
        safe_name = Path(re.sub(r"[\x00-\x1f\x7f/\\]", "_", name)).name or source.name
        prefix = f"{stamp}-{item_id}-" if item_id else f"{stamp}-"
        entry_name = f"{prefix}{safe_name}"
        if (deleted_root / entry_name).exists():
            entry_name = f"{prefix}{uuid4().hex[:6]}-{safe_name}"
    elif item_id:
        suffix = source.suffix if source.is_file() else ""
        base_name = f"{stamp}-{item_id}"
        entry_name = f"{base_name}{suffix}"
        if (deleted_root / entry_name).exists():
            entry_name = f"{base_name}-{uuid4().hex[:6]}{suffix}"
    else:
        entry_name = f"{stamp}-{source.name}"
        if (deleted_root / entry_name).exists():
            entry_name = f"{stamp}-{uuid4().hex[:6]}-{source.name}"

    if copy:
        deleted_root.mkdir(parents=True, exist_ok=True)
        dest = deleted_root / entry_name
        shutil.copy2(str(source), str(dest))
        return dest
    return move_to_trash(source, deleted_root, name=entry_name)
