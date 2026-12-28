# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Registry JSON persistence, summaries and recycle-bin archiving for the knowledge base.

Pure file IO over the storage directory. It takes no lock: the caller
(``KnowledgeService``) holds its single re-entrant lock around every use.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

from nova_contracts.llm import DatasetSummary, DocumentSummary
from nova_core.utils.files import atomic_write_text, utc_trash_stamp
from nova_llm.knowledge.config import KnowledgeConfig, KnowledgeError
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig

_REGISTRY_VERSION = 1


class KnowledgeRegistry:
    """Owns registry.json, the stored-files directory and the ``.deleted`` bin."""

    def __init__(self, config: KnowledgeConfig) -> None:
        self._config = config

    @property
    def registry_path(self) -> Path:
        return self._config.storage_dir / "registry.json"

    @property
    def files_dir(self) -> Path:
        return self._config.storage_dir / "files"

    @property
    def qdrant_root(self) -> Path:
        return self._config.storage_dir / "qdrant"

    @property
    def deleted_dir(self) -> Path:
        return self._config.storage_dir / ".deleted"

    def stored_path(self, stored_rel: str) -> Path:
        """Resolve a server-recorded ``stored_rel`` (never a request string)."""
        return self.files_dir / stored_rel

    def ensure_dirs(self) -> None:
        self._config.storage_dir.mkdir(parents=True, exist_ok=True)
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self.qdrant_root.mkdir(parents=True, exist_ok=True)

    def load(self) -> dict[str, Any]:
        if not self.registry_path.is_file():
            return {"version": _REGISTRY_VERSION, "datasets": {}}
        try:
            data = json.loads(self.registry_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise KnowledgeError("知識庫中繼資料損毀或無法讀取") from exc
        if not isinstance(data, dict) or not isinstance(data.get("datasets"), dict):
            raise KnowledgeError("知識庫中繼資料格式不正確")
        return data

    def save(self, registry: dict[str, Any]) -> None:
        self.ensure_dirs()
        atomic_write_text(
            self.registry_path,
            json.dumps(registry, ensure_ascii=False, indent=2),
            fsync=True,
        )

    def counts(self) -> tuple[int, int, int]:
        """Return ``(datasets, documents, chunks)``; zeros when the registry is unreadable."""
        try:
            registry = self.load()
        except KnowledgeError:
            return 0, 0, 0
        datasets = registry.get("datasets") or {}
        document_count = 0
        chunk_count = 0
        for record in datasets.values():
            docs = record.get("documents") or {}
            document_count += len(docs)
            chunk_count += sum(int(doc.get("chunk_count") or 0) for doc in docs.values())
        return len(datasets), document_count, chunk_count

    def archive(
        self,
        source: Path,
        item_id: str,
        *,
        name: str | None = None,
        copy: bool = False,
    ) -> Path:
        """Archive a deleted or superseded dataset/document into ``.deleted/``."""
        self.deleted_dir.mkdir(parents=True, exist_ok=True)
        stamp = utc_trash_stamp()
        if name:
            safe_name = Path(re.sub(r"[\x00-\x1f\x7f/\\]", "_", name)).name or source.name
            # Reserve room for the timestamp, ID and optional collision suffix.
            suffix = Path(safe_name).suffix
            limit = 255 - len(f"{stamp}-{item_id}-abcdef-{suffix}".encode())
            stem = Path(safe_name).stem.encode()[:limit].decode(errors="ignore")
            tail = f"-{stem}{suffix}"
        else:
            tail = source.suffix if source.is_file() else ""
        base_name = f"{stamp}-{item_id}"
        dest = self.deleted_dir / f"{base_name}{tail}"
        if dest.exists():
            dest = self.deleted_dir / f"{base_name}-{uuid4().hex[:6]}{tail}"
        if copy:
            shutil.copy2(str(source), str(dest))
        else:
            shutil.move(str(source), str(dest))
        return dest

    def move_to_deleted(self, source: Path, item_id: str) -> Path:
        """Move a deleted dataset directory or document file into ``.deleted/``."""
        return self.archive(source, item_id, copy=False)

    @staticmethod
    def dataset_needs_reindex(record: dict[str, Any], emb: ActiveEmbeddingConfig) -> bool:
        return (
            bool(record.get("index_incomplete"))
            or any(doc.get("status") == "failed" for doc in record.get("documents", {}).values())
            or record.get("embedding_model") != emb.model_id
            or int(record.get("embedding_dim") or 0) != emb.dim
        )

    def dataset_summary(
        self, record: dict[str, Any], emb: ActiveEmbeddingConfig
    ) -> DatasetSummary:
        docs = record.get("documents") or {}
        chunk_count = sum(int(doc.get("chunk_count") or 0) for doc in docs.values())
        return DatasetSummary(
            id=str(record["id"]),
            name=str(record["name"]),
            document_count=len(docs),
            chunk_count=chunk_count,
            embedding_model=str(record.get("embedding_model") or ""),
            embedding_dim=int(record.get("embedding_dim") or 0),
            needs_reindex=self.dataset_needs_reindex(record, emb),
            created_at=str(record.get("created_at") or ""),
        )

    @staticmethod
    def document_summary(record: dict[str, Any]) -> DocumentSummary:
        status = record.get("status")
        if status not in ("ready", "empty", "failed"):
            status = "failed"
        return DocumentSummary(
            id=str(record["id"]),
            dataset_id=str(record["dataset_id"]),
            name=str(record["name"]),
            status=status,
            chunk_count=int(record.get("chunk_count") or 0),
            size_bytes=int(record.get("size_bytes") or 0),
            error=str(record.get("error") or ""),
            created_at=str(record.get("created_at") or ""),
        )
