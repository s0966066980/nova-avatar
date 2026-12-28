# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Rebuild vector indexes for datasets embedded with a different model.

The caller's single re-entrant lock is passed in: ``reindex_all`` re-enters it
through ``reindex_dataset``, so it must stay an ``RLock``.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from nova_contracts.llm import (
    ReindexAllResult,
    ReindexDatasetRequest,
    ReindexResult,
)
from nova_llm.knowledge.config import KnowledgeError
from nova_llm.knowledge.embedding import ChunkEmbedder
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig
from nova_llm.knowledge.parsers import DocumentParseError, parse_document_bytes
from nova_llm.knowledge.registry import KnowledgeRegistry
from nova_llm.knowledge.text_rules import _empty_text_error
from nova_llm.knowledge.vector_store import VectorIndex


class Reindexer:
    def __init__(
        self,
        registry: KnowledgeRegistry,
        index: VectorIndex,
        embedder: ChunkEmbedder,
        lock: threading.RLock,
        active_embedding: Callable[[], ActiveEmbeddingConfig],
    ) -> None:
        self._registry = registry
        self._index = index
        self._embedder = embedder
        self._lock = lock
        self._active_embedding = active_embedding

    def reindex_dataset(self, request: ReindexDatasetRequest) -> ReindexResult:
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            dataset = registry["datasets"].get(request.dataset_id)
            if dataset is None:
                raise KnowledgeError("找不到指定的知識庫", status_code=404)

            old_dim = int(dataset.get("embedding_dim") or 0)
            dims = {emb.dim, old_dim}
            # Persist before the first destructive write. A restart or switching
            # back to the old model must not make a partial index searchable.
            dataset["index_incomplete"] = True
            self._registry.save(registry)
            self._index.delete_chunks(dataset_id=request.dataset_id, dims=dims)

            indexed_documents = 0
            failed_documents = 0
            total_chunks = 0
            docs = dataset.get("documents") or {}
            for doc_id, doc_record in docs.items():
                stored_rel = doc_record.get("stored_rel")
                stored_path = (
                    self._registry.files_dir / stored_rel
                    if isinstance(stored_rel, str) and stored_rel
                    else None
                )
                if stored_path is None or not stored_path.is_file():
                    doc_record["status"] = "failed"
                    doc_record["chunk_count"] = 0
                    doc_record["error"] = "找不到原始上傳檔案"
                    failed_documents += 1
                    continue
                try:
                    raw_bytes = stored_path.read_bytes()
                    text = parse_document_bytes(str(doc_record["name"]), raw_bytes)
                except (OSError, DocumentParseError) as exc:
                    doc_record["status"] = "failed"
                    doc_record["chunk_count"] = 0
                    doc_record["error"] = str(exc)
                    failed_documents += 1
                    continue

                if not text:
                    ext = Path(str(doc_record["name"])).suffix.lower()
                    doc_record["status"] = "empty"
                    doc_record["chunk_count"] = 0
                    doc_record["error"] = _empty_text_error(ext)
                    continue

                try:
                    chunks = self._embedder.embed_and_write_chunks(
                        dataset_id=request.dataset_id,
                        document_id=doc_id,
                        document_name=str(doc_record["name"]),
                        text=text,
                        emb=emb,
                    )
                except KnowledgeError as exc:
                    doc_record["status"] = "failed"
                    doc_record["chunk_count"] = 0
                    doc_record["error"] = str(exc)
                    failed_documents += 1
                    continue

                doc_record["status"] = "ready"
                doc_record["chunk_count"] = chunks
                doc_record["error"] = ""
                indexed_documents += 1
                total_chunks += chunks

            if failed_documents == 0:
                dataset.pop("index_incomplete", None)
                dataset["embedding_model"] = emb.model_id
                dataset["embedding_dim"] = emb.dim
            self._registry.save(registry)
            return ReindexResult(
                dataset=self._registry.dataset_summary(dataset, emb),
                indexed_documents=indexed_documents,
                failed_documents=failed_documents,
                chunk_count=total_chunks,
            )

    def reindex_all(self) -> ReindexAllResult:
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            stale_ids = [
                ds_id
                for ds_id, record in sorted(
                    registry["datasets"].items(),
                    key=lambda item: (str(item[1].get("created_at") or ""), item[0]),
                )
                if self._registry.dataset_needs_reindex(record, emb)
            ]
            reindexed_datasets = 0
            indexed_documents = 0
            failed_documents = 0
            total_chunks = 0
            for ds_id in stale_ids:
                res = self.reindex_dataset(ReindexDatasetRequest(dataset_id=ds_id))
                reindexed_datasets += 1
                indexed_documents += res.indexed_documents
                failed_documents += res.failed_documents
                total_chunks += res.chunk_count

            final_registry = self._registry.load()
            summaries = [
                self._registry.dataset_summary(record, emb)
                for record in final_registry["datasets"].values()
            ]
            summaries.sort(key=lambda item: (item.created_at, item.id))
            return ReindexAllResult(
                reindexed_datasets=reindexed_datasets,
                indexed_documents=indexed_documents,
                failed_documents=failed_documents,
                chunk_count=total_chunks,
                datasets=tuple(summaries),
            )
