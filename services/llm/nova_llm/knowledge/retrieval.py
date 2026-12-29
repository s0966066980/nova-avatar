# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Question retrieval over the knowledge base.

The caller's single re-entrant lock is passed in and held while embedding and
searching; result shaping runs outside it.
"""
from __future__ import annotations

import threading
from collections.abc import Callable

from haystack import Document
from haystack_integrations.components.retrievers.qdrant import QdrantEmbeddingRetriever

from nova_contracts.llm import Retrieval, RetrievalRequest, RetrievedChunk
from nova_llm.knowledge.config import MODEL_CONFIDENT_SCORES, KnowledgeConfig, KnowledgeError
from nova_llm.knowledge.embedding import ChunkEmbedder
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig
from nova_llm.knowledge.registry import KnowledgeRegistry
from nova_llm.knowledge.text_rules import MAX_CHUNK_CHARS, MAX_CHUNKS, _bounded_text
from nova_llm.knowledge.vector_store import VectorIndex, scope_filter


class Retriever:
    def __init__(
        self,
        config: KnowledgeConfig,
        registry: KnowledgeRegistry,
        index: VectorIndex,
        embedder: ChunkEmbedder,
        lock: threading.RLock,
        active_embedding: Callable[[], ActiveEmbeddingConfig],
    ) -> None:
        self._config = config
        self._registry = registry
        self._index = index
        self._embedder = embedder
        self._lock = lock
        self._active_embedding = active_embedding

    def retrieve(self, request: RetrievalRequest) -> Retrieval:
        question = (request.question or "").strip()[:2000]
        dataset_ids = [item for item in request.dataset_ids if item]
        document_ids = [item for item in request.document_ids if item]
        if not question or not dataset_ids:
            return Retrieval(status="empty", sources=())

        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            mismatched: list[str] = []
            for dataset_id in dataset_ids:
                record = registry["datasets"].get(dataset_id)
                if record is not None and self._registry.dataset_needs_reindex(record, emb):
                    mismatched.append(str(record.get("name") or dataset_id))
            if mismatched:
                names = "、".join(mismatched)
                raise KnowledgeError(
                    f"知識庫（{names}）索引不完整或嵌入模型與目前設定不符，請先至控制台重建索引"
                )

            query_embedding = self._embed(question, emb)
            store = self._index.existing_store(emb.dim)
            if store is None:
                return Retrieval(status="empty", sources=())

            filters = scope_filter(dataset_ids, document_ids or None)

            retriever = QdrantEmbeddingRetriever(
                document_store=store,
                top_k=MAX_CHUNKS,
                score_threshold=self._config.threshold_for(emb.model_id),
            )

            def search(embedding: list[float]) -> list[Document]:
                return list(retriever.run(query_embedding=embedding, filters=filters)
                            .get("documents") or [])

            documents = search(query_embedding)
            previous = (request.previous_question or "").strip()[:2000]
            if documents and previous:
                best = {doc.id: doc for doc in documents}
                for doc in search(self._embed(f"{previous}\n{question}", emb)):
                    if doc.id not in best or (doc.score or 0) > (best[doc.id].score or 0):
                        best[doc.id] = doc
                documents = sorted(best.values(), key=lambda doc: doc.score or 0, reverse=True)

        confident = MODEL_CONFIDENT_SCORES.get(emb.model_id, 0)
        sources: list[RetrievedChunk] = []
        for doc in documents[:MAX_CHUNKS]:
            content = _bounded_text(doc.content, MAX_CHUNK_CHARS)
            if not content:
                continue
            meta = doc.meta or {}
            score = round(float(doc.score), 4) if doc.score is not None else None
            sources.append(
                RetrievedChunk(
                    content=content,
                    document_name=_bounded_text(meta.get("document_name"), 160),
                    document_id=_bounded_text(meta.get("document_id"), 64),
                    dataset_id=_bounded_text(meta.get("dataset_id"), 64),
                    score=score,
                    confident=score is None or score >= confident,
                )
            )
        return Retrieval(status="matched" if sources else "empty", sources=tuple(sources))

    def _embed(self, text: str, emb: ActiveEmbeddingConfig) -> list[float]:
        try:
            embedding = self._embedder.text_embedder(emb).run(text=text).get("embedding")
        except Exception as exc:
            raise KnowledgeError(f"嵌入查詢失敗：{type(exc).__name__}") from exc
        if not isinstance(embedding, list) or len(embedding) != emb.dim:
            raise KnowledgeError("嵌入查詢回傳的向量維度與目前設定不符")
        return embedding
