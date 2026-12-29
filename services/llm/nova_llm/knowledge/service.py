# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Local Haystack 2.x + Qdrant disk-backed knowledge indexing and retrieval."""
from __future__ import annotations

import asyncio
import threading

import requests

from nova_contracts.llm import (
    ActivateEmbeddingModelRequest,
    CreateDatasetRequest,
    CreateTextDocumentRequest,
    DatasetSummary,
    DeleteDatasetRequest,
    DeleteDocumentRequest,
    DeleteEmbeddingWeightRequest,
    DocumentChunks,
    DocumentChunksQuery,
    DocumentContent,
    DocumentContentQuery,
    DocumentSummary,
    DocumentsQuery,
    DownloadEmbeddingModelRequest,
    EmbeddingModelInfo,
    EmbeddingModelsResponse,
    KnowledgeDatasets,
    KnowledgeDocuments,
    KnowledgeStatus,
    Outcome,
    ReindexAllResult,
    ReindexDatasetRequest,
    ReindexResult,
    Retrieval,
    RetrievalRequest,
    UpdateDatasetRequest,
    UpdateDocumentRequest,
    UploadDocumentRequest,
)
from nova_llm.knowledge.config import (
    DEFAULT_EMBEDDING_CONTEXT,
    KnowledgeConfig,
    KnowledgeError,
)
from nova_llm.knowledge.documents import DocumentOperations
from nova_llm.knowledge.embedding import ChunkEmbedder
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig, EmbeddingSupervisor
from nova_llm.knowledge.registry import KnowledgeRegistry
from nova_llm.knowledge.reindex import Reindexer
from nova_llm.knowledge.retrieval import Retriever
from nova_llm.knowledge.site import SiteLibrary
from nova_llm.knowledge.text_rules import MAX_CHUNK_CHARS, MAX_CHUNKS, SMALL_TALK, retrieval_prompt
from nova_llm.knowledge.vector_store import VectorIndex

__all__ = [
    "MAX_CHUNKS",
    "MAX_CHUNK_CHARS",
    "KnowledgeError",
    "KnowledgeService",
    "retrieval_prompt",
]


class KnowledgeService:
    """Thread-safe local Haystack + Qdrant knowledge base manager and retriever.

    Facade over the registry, vector index, document, reindex and retrieval
    collaborators. It owns the single re-entrant lock they all share.
    """

    def __init__(
        self,
        config: KnowledgeConfig | None = None,
        *,
        supervisor: EmbeddingSupervisor | None = None,
    ) -> None:
        self._config = config or KnowledgeConfig.from_environment()
        if supervisor is not None:
            self._supervisor: EmbeddingSupervisor | None = supervisor
        elif config is None:
            self._supervisor = EmbeddingSupervisor()
        else:
            self._supervisor = None
        self._lock = threading.RLock()
        self._registry = KnowledgeRegistry(self._config)
        self._index = VectorIndex(self._registry.qdrant_root)
        embedder = ChunkEmbedder(self._config, self._index)
        self._documents = DocumentOperations(
            self._config, self._registry, self._index, embedder, self._lock,
            self._active_embedding,
        )
        self._reindexer = Reindexer(
            self._registry, self._index, embedder, self._lock, self._active_embedding
        )
        self._retriever = Retriever(
            self._config, self._registry, self._index, embedder, self._lock,
            self._active_embedding,
        )
        self._sites = SiteLibrary(self._config, embedder, self._active_embedding)

    @property
    def config(self) -> KnowledgeConfig:
        return self._config

    @property
    def supervisor(self) -> EmbeddingSupervisor | None:
        return self._supervisor

    def _require_supervisor(self) -> EmbeddingSupervisor:
        if self._supervisor is None:
            self._supervisor = EmbeddingSupervisor()
        return self._supervisor

    def _active_embedding(self) -> ActiveEmbeddingConfig:
        if self._supervisor is not None:
            return self._supervisor.active_config()
        cfg = self._config
        return ActiveEmbeddingConfig(
            model_id=cfg.embedding_model,
            dim=cfg.embedding_dim,
            pooling="",
            context_size=DEFAULT_EMBEDDING_CONTEXT,
            url=cfg.embedding_url,
            owned=False,
            pid=None,
            external=True,
        )

    # ------------------------------------------------------------ public API

    def status(self) -> KnowledgeStatus:
        emb = self._active_embedding()
        configured = bool(emb.url and emb.model_id and emb.dim > 0)
        with self._lock:
            dataset_count, document_count, chunk_count = self._registry.counts()
        if not configured:
            return KnowledgeStatus(
                configured=False,
                ready=False,
                engine="Haystack + Qdrant",
                dataset_count=dataset_count,
                document_count=document_count,
                chunk_count=chunk_count,
                embedding_model=emb.model_id,
                embedding_dim=emb.dim,
                embedding_pooling=emb.pooling,
                embedding_url=emb.url,
                embedding_owned=emb.owned,
                embedding_pid=emb.pid,
                storage_path=str(self._config.storage_dir),
                error="尚未設定嵌入服務位址或模型",
            )
        ready, error = self._probe_embedding_endpoint(emb)
        return KnowledgeStatus(
            configured=True,
            ready=ready,
            engine="Haystack + Qdrant",
            dataset_count=dataset_count,
            document_count=document_count,
            chunk_count=chunk_count,
            embedding_model=emb.model_id,
            embedding_dim=emb.dim,
            embedding_pooling=emb.pooling,
            embedding_url=emb.url,
            embedding_owned=emb.owned,
            embedding_pid=emb.pid,
            storage_path=str(self._config.storage_dir),
            error=error,
        )

    async def list_datasets(self) -> KnowledgeDatasets:
        return await asyncio.to_thread(self._documents.list_datasets)

    async def create_dataset(self, request: CreateDatasetRequest) -> DatasetSummary:
        return await asyncio.to_thread(self._documents.create_dataset, request)

    async def update_dataset(self, request: UpdateDatasetRequest) -> DatasetSummary:
        return await asyncio.to_thread(self._documents.update_dataset, request)

    async def delete_dataset(self, request: DeleteDatasetRequest) -> Outcome:
        return await asyncio.to_thread(self._documents.delete_dataset, request)

    async def reindex_dataset(self, request: ReindexDatasetRequest) -> ReindexResult:
        return await asyncio.to_thread(self._reindexer.reindex_dataset, request)

    async def reindex_all(self) -> ReindexAllResult:
        return await asyncio.to_thread(self._reindexer.reindex_all)

    async def list_documents(self, query: DocumentsQuery) -> KnowledgeDocuments:
        return await asyncio.to_thread(self._documents.list_documents, query)

    async def upload_document(self, request: UploadDocumentRequest) -> DocumentSummary:
        return await asyncio.to_thread(self._documents.upload_document, request)

    async def create_text_document(self, request: CreateTextDocumentRequest) -> DocumentSummary:
        return await asyncio.to_thread(self._documents.create_text_document, request)

    async def get_document_content(self, query: DocumentContentQuery) -> DocumentContent:
        return await asyncio.to_thread(self._documents.get_document_content, query)

    async def update_document(self, request: UpdateDocumentRequest) -> DocumentSummary:
        return await asyncio.to_thread(self._documents.update_document, request)

    async def get_document_chunks(self, query: DocumentChunksQuery) -> DocumentChunks:
        return await asyncio.to_thread(self._documents.get_document_chunks, query)

    async def delete_document(self, request: DeleteDocumentRequest) -> Outcome:
        return await asyncio.to_thread(self._documents.delete_document, request)

    async def retrieve(self, request: RetrievalRequest) -> Retrieval:
        """The best passages of the datasets and the administrator's own sites together."""
        if SMALL_TALK.fullmatch(request.question.strip()):
            return Retrieval(status="empty")

        def both() -> tuple[Retrieval, Retrieval]:
            # One after the other: the second finds the question's vector already made.
            return self._retriever.retrieve(request), self._sites.retrieve(request)

        found, site = await asyncio.to_thread(both)
        if not site.sources:
            return site if not found.sources and site.status == "unavailable" else found
        ranked = sorted((*found.sources, *site.sources), key=lambda chunk: chunk.score or 0, reverse=True)
        # Beside passages that surely fit, a doubtful one only misleads a small model.
        sure = [source for source in ranked if source.confident]
        return Retrieval(status="matched", sources=tuple((sure or ranked)[:MAX_CHUNKS]))

    async def list_embedding_models(self) -> EmbeddingModelsResponse:
        return await asyncio.to_thread(self._require_supervisor().list_models)

    async def download_embedding_model(
        self, request: DownloadEmbeddingModelRequest
    ) -> EmbeddingModelInfo:
        return await asyncio.to_thread(
            self._require_supervisor().start_download, request.model_id
        )

    async def activate_embedding_model(
        self, request: ActivateEmbeddingModelRequest
    ) -> EmbeddingModelsResponse:
        return await asyncio.to_thread(
            self._require_supervisor().activate_model,
            request.model_id,
            dim=request.dim,
            pooling=request.pooling,
        )

    async def delete_embedding_weight(
        self, request: DeleteEmbeddingWeightRequest
    ) -> Outcome:
        return await asyncio.to_thread(
            self._require_supervisor().delete_weight, request.model_id
        )

    def ensure_embedding_server(self) -> None:
        if self._supervisor is not None:
            self._supervisor.ensure_running()

    def close(self) -> None:
        with self._lock:
            self._index.close()
        if self._supervisor is not None:
            self._supervisor.close()

    def _probe_embedding_endpoint(self, emb: ActiveEmbeddingConfig) -> tuple[bool, str]:
        if self._supervisor is not None:
            return self._supervisor.probe_ready()
        url = f"{emb.url}/models"
        try:
            response = requests.get(url, timeout=1.5)
            if response.status_code < 400:
                return True, ""
            return False, f"嵌入服務回應 HTTP {response.status_code}"
        except requests.RequestException:
            return False, "無法連線至本機嵌入服務"
