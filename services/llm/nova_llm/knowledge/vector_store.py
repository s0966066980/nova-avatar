# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Per-dimension Qdrant stores for the knowledge base.

One store lives in ``qdrant/d<dim>``. There is no lock here: the caller
(``KnowledgeService``) holds its single re-entrant lock around every use.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from haystack_integrations.document_stores.qdrant import QdrantDocumentStore


def scope_filter(
    dataset_id: str | list[str],
    document_id: str | list[str] | None = None,
) -> dict[str, Any]:
    """Build a Haystack filter; lists match with ``in``, single ids with ``==``."""

    def condition(field: str, value: str | list[str]) -> dict[str, Any]:
        operator = "in" if isinstance(value, list) else "=="
        return {"field": f"meta.{field}", "operator": operator, "value": value}

    conditions = [condition("dataset_id", dataset_id)]
    if document_id:
        conditions.append(condition("document_id", document_id))
    return {"operator": "AND", "conditions": conditions}


class VectorIndex:
    """Lazily opened Qdrant stores, one per embedding dimension."""

    def __init__(self, qdrant_root: Path) -> None:
        self._root = qdrant_root
        self._stores: dict[int, QdrantDocumentStore] = {}

    def has_dim(self, dim: int) -> bool:
        """True when a store for ``dim`` is open or exists on disk."""
        return dim > 0 and (dim in self._stores or (self._root / f"d{dim}").is_dir())

    def store(self, dim: int) -> QdrantDocumentStore:
        if dim in self._stores:
            return self._stores[dim]
        dim_dir = self._root / f"d{dim}"
        dim_dir.mkdir(parents=True, exist_ok=True)
        store = QdrantDocumentStore(
            path=str(dim_dir),
            index=f"nova_knowledge_{dim}",
            embedding_dim=dim,
            similarity="cosine",
            progress_bar=False,
            force_disable_check_same_thread=True,
        )
        self._stores[dim] = store
        return store

    def existing_store(self, dim: int) -> QdrantDocumentStore | None:
        """The store for ``dim`` when it already exists, else ``None`` (never creates one)."""
        return self.store(dim) if self.has_dim(dim) else None

    def delete_chunks(
        self, *, dataset_id: str, document_id: str | None = None, dims: set[int]
    ) -> None:
        filters = scope_filter(dataset_id, document_id)
        for dim in dims:
            store = self.existing_store(dim)
            if store is not None:
                store.delete_by_filter(filters=filters)

    def close(self) -> None:
        for store in self._stores.values():
            try:
                store.close()
            except Exception:
                pass
        self._stores.clear()
