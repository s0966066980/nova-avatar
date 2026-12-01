# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Pydantic DTOs for the embedded Haystack + Qdrant knowledge engine."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeModel(BaseModel):
    """Strict, immutable DTO base for local knowledge operations."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Outcome(KnowledgeModel):
    """Whether an operation found a target record or file to change."""

    done: bool


class RetrievedChunk(KnowledgeModel):
    content: str
    document_name: str = ""
    document_id: str = ""
    dataset_id: str = ""
    score: Optional[float] = None


class KnowledgeStatus(KnowledgeModel):
    """Local knowledge store and embedding service readiness."""

    configured: bool
    ready: bool = False
    engine: str = "Haystack + Qdrant"
    dataset_count: int = 0
    document_count: int = 0
    chunk_count: int = 0
    embedding_model: str = ""
    embedding_dim: int = 0
    embedding_pooling: str = ""
    embedding_url: str = ""
    embedding_owned: bool = False
    embedding_pid: Optional[int] = None
    storage_path: str = ""
    error: str = ""


class DatasetSummary(KnowledgeModel):
    """One local knowledge base and the embedding model that indexed it."""

    id: str
    name: str
    document_count: int = 0
    chunk_count: int = 0
    embedding_model: str = ""
    embedding_dim: int = 0
    needs_reindex: bool = False
    created_at: str = ""


class KnowledgeDatasets(KnowledgeModel):
    datasets: tuple[DatasetSummary, ...] = ()


class CreateDatasetRequest(KnowledgeModel):
    name: str = Field(min_length=1, max_length=128)


class UpdateDatasetRequest(KnowledgeModel):
    dataset_id: str
    name: str = Field(min_length=1, max_length=128)


class DeleteDatasetRequest(KnowledgeModel):
    dataset_id: str


class ReindexDatasetRequest(KnowledgeModel):
    dataset_id: str


class ReindexResult(KnowledgeModel):
    dataset: DatasetSummary
    indexed_documents: int = 0
    failed_documents: int = 0
    chunk_count: int = 0


class ReindexAllResult(KnowledgeModel):
    reindexed_datasets: int = 0
    indexed_documents: int = 0
    failed_documents: int = 0
    chunk_count: int = 0
    datasets: tuple[DatasetSummary, ...] = ()


class DocumentsQuery(KnowledgeModel):
    dataset_id: str
    page: int = 1
    page_size: int = 100


class DocumentSummary(KnowledgeModel):
    """One uploaded document inside a knowledge base."""

    id: str
    dataset_id: str
    name: str
    status: Literal["ready", "empty", "failed"] = "ready"
    chunk_count: int = 0
    size_bytes: int = 0
    error: str = ""
    created_at: str = ""


class KnowledgeDocuments(KnowledgeModel):
    """One page of a dataset's documents."""

    dataset_id: str
    documents: tuple[DocumentSummary, ...] = ()
    total: int = 0
    page: int = 1
    page_size: int = 100
    has_more: bool = False


class UploadDocumentRequest(KnowledgeModel):
    dataset_id: str
    filename: str = Field(min_length=1, max_length=255)
    content_b64: str


class CreateTextDocumentRequest(KnowledgeModel):
    dataset_id: str
    name: str = Field(min_length=1, max_length=255)
    content: str


class DocumentContentQuery(KnowledgeModel):
    dataset_id: str
    document_id: str


class DocumentContent(KnowledgeModel):
    dataset_id: str
    document_id: str
    name: str
    content: str
    editable: bool = True


class UpdateDocumentRequest(KnowledgeModel):
    dataset_id: str
    document_id: str
    name: Optional[str] = None
    content: Optional[str] = None
    filename: Optional[str] = None
    content_b64: Optional[str] = None


class DocumentChunksQuery(KnowledgeModel):
    dataset_id: str
    document_id: str


class DocumentChunk(KnowledgeModel):
    index: int
    content: str
    char_count: int


class DocumentChunks(KnowledgeModel):
    dataset_id: str
    document_id: str
    name: str
    chunks: tuple[DocumentChunk, ...] = ()


class DeleteDocumentRequest(KnowledgeModel):
    dataset_id: str
    document_id: str


class EmbeddingModelInfo(KnowledgeModel):
    """One curated or local GGUF embedding model weight and its status."""

    id: str
    name: str
    filename: str
    dim: int
    pooling: str
    context_size: int = 2048
    languages: str = ""
    license: str = ""
    size_label: str = ""
    source: Literal["curated", "local"] = "curated"
    downloaded: bool = False
    active: bool = False
    download_status: Literal["idle", "downloading", "ready", "failed"] = "idle"
    downloaded_bytes: int = 0
    total_bytes: int = 0
    error: str = ""
    repo_id: str = ""


class EmbeddingModelsResponse(KnowledgeModel):
    """Catalog of curated and local embedding weights plus server status."""

    active_model_id: str = ""
    embedding_url: str = ""
    embedding_owned: bool = False
    embedding_pid: Optional[int] = None
    ready: bool = False
    error: str = ""
    models: tuple[EmbeddingModelInfo, ...] = ()


class DownloadEmbeddingModelRequest(KnowledgeModel):
    model_id: str


class ActivateEmbeddingModelRequest(KnowledgeModel):
    model_id: str
    dim: Optional[int] = None
    pooling: Optional[str] = None


class DeleteEmbeddingWeightRequest(KnowledgeModel):
    model_id: str


class RetrievalRequest(KnowledgeModel):
    question: str
    dataset_ids: tuple[str, ...]
    document_ids: tuple[str, ...] = ()


class Retrieval(KnowledgeModel):
    status: str
    sources: tuple[RetrievedChunk, ...] = ()
