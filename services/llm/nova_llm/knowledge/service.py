# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Local Haystack 2.x + Qdrant disk-backed knowledge indexing and retrieval."""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import requests
from haystack import Document
from haystack.components.embedders import OpenAIDocumentEmbedder, OpenAITextEmbedder
from haystack.document_stores.types import DuplicatePolicy
from haystack.utils import Secret
from haystack_integrations.components.retrievers.qdrant import QdrantEmbeddingRetriever
from haystack_integrations.document_stores.qdrant import QdrantDocumentStore

from nova_contracts.llm import (
    ActivateEmbeddingModelRequest,
    CreateDatasetRequest,
    CreateTextDocumentRequest,
    DatasetSummary,
    DeleteDatasetRequest,
    DeleteDocumentRequest,
    DeleteEmbeddingWeightRequest,
    DocumentChunk,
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
    RetrievedChunk,
    UpdateDatasetRequest,
    UpdateDocumentRequest,
    UploadDocumentRequest,
)
from nova_llm.knowledge.config import KnowledgeConfig, KnowledgeError
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig, EmbeddingSupervisor
from nova_llm.knowledge.registry import KnowledgeRegistry
from nova_llm.knowledge.parsers import (
    DocumentParseError,
    normalize_filename,
    parse_document_bytes,
    split_document,
)
from nova_llm.knowledge.text_rules import (
    MAX_CHUNK_CHARS,
    MAX_CHUNKS,
    _EDITABLE_EXTENSIONS,
    _bounded_text,
    _empty_text_error,
    _normalize_rename,
    _normalize_text_filename,
    _read_raw_text,
    _utc_now_iso,
    retrieval_prompt,
)
from nova_llm.knowledge.vector_store import VectorIndex, scope_filter

__all__ = [
    "MAX_CHUNKS",
    "MAX_CHUNK_CHARS",
    "KnowledgeError",
    "KnowledgeService",
    "retrieval_prompt",
]


class KnowledgeService:
    """Thread-safe local Haystack + Qdrant knowledge base manager and retriever."""

    def __init__(
        self,
        config: KnowledgeConfig | None = None,
        *,
        supervisor: EmbeddingSupervisor | None = None,
    ) -> None:
        self._explicit_config = config is not None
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
            context_size=2048,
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
        return await asyncio.to_thread(self._list_datasets_sync)

    async def create_dataset(self, request: CreateDatasetRequest) -> DatasetSummary:
        return await asyncio.to_thread(self._create_dataset_sync, request)

    async def update_dataset(self, request: UpdateDatasetRequest) -> DatasetSummary:
        return await asyncio.to_thread(self._update_dataset_sync, request)

    async def delete_dataset(self, request: DeleteDatasetRequest) -> Outcome:
        return await asyncio.to_thread(self._delete_dataset_sync, request)

    async def reindex_dataset(self, request: ReindexDatasetRequest) -> ReindexResult:
        return await asyncio.to_thread(self._reindex_dataset_sync, request)

    async def reindex_all(self) -> ReindexAllResult:
        return await asyncio.to_thread(self._reindex_all_sync)

    async def list_documents(self, query: DocumentsQuery) -> KnowledgeDocuments:
        return await asyncio.to_thread(self._list_documents_sync, query)

    async def upload_document(self, request: UploadDocumentRequest) -> DocumentSummary:
        return await asyncio.to_thread(self._upload_document_sync, request)

    async def create_text_document(self, request: CreateTextDocumentRequest) -> DocumentSummary:
        return await asyncio.to_thread(self._create_text_document_sync, request)

    async def get_document_content(self, query: DocumentContentQuery) -> DocumentContent:
        return await asyncio.to_thread(self._get_document_content_sync, query)

    async def update_document(self, request: UpdateDocumentRequest) -> DocumentSummary:
        return await asyncio.to_thread(self._update_document_sync, request)

    async def get_document_chunks(self, query: DocumentChunksQuery) -> DocumentChunks:
        return await asyncio.to_thread(self._get_document_chunks_sync, query)

    async def delete_document(self, request: DeleteDocumentRequest) -> Outcome:
        return await asyncio.to_thread(self._delete_document_sync, request)

    async def retrieve(self, request: RetrievalRequest) -> Retrieval:
        return await asyncio.to_thread(self._retrieve_sync, request)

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

    # ------------------------------------------------------------ sync internals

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

    def _document_embedder(self, emb: ActiveEmbeddingConfig) -> OpenAIDocumentEmbedder:
        cfg = self._config
        return OpenAIDocumentEmbedder(
            api_key=Secret.from_token(cfg.embedding_api_key or "local"),
            model=emb.model_id,
            api_base_url=emb.url,
            progress_bar=False,
            timeout=cfg.index_timeout,
            max_retries=1,
            raise_on_failure=True,
        )

    def _text_embedder(self, emb: ActiveEmbeddingConfig) -> OpenAITextEmbedder:
        cfg = self._config
        return OpenAITextEmbedder(
            api_key=Secret.from_token(cfg.embedding_api_key or "local"),
            model=emb.model_id,
            api_base_url=emb.url,
            timeout=cfg.retrieval_timeout,
            max_retries=0,
        )

    def _list_datasets_sync(self) -> KnowledgeDatasets:
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            datasets = [
                self._registry.dataset_summary(record, emb)
                for record in registry["datasets"].values()
            ]
            datasets.sort(key=lambda item: (item.created_at, item.id))
            return KnowledgeDatasets(datasets=tuple(datasets))

    def _create_dataset_sync(self, request: CreateDatasetRequest) -> DatasetSummary:
        name = _bounded_text(request.name, 128)
        if not name:
            raise KnowledgeError("知識庫名稱不可為空白")
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            dataset_id = uuid4().hex
            record = {
                "id": dataset_id,
                "name": name,
                "embedding_model": emb.model_id,
                "embedding_dim": emb.dim,
                "created_at": _utc_now_iso(),
                "documents": {},
            }
            registry["datasets"][dataset_id] = record
            self._registry.save(registry)
            return self._registry.dataset_summary(record, emb)

    def _update_dataset_sync(self, request: UpdateDatasetRequest) -> DatasetSummary:
        name = _bounded_text(request.name, 128)
        if not name:
            raise KnowledgeError("知識庫名稱不可為空白")
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            record = registry["datasets"].get(request.dataset_id)
            if record is None:
                raise KnowledgeError("找不到指定的知識庫", status_code=404)
            record["name"] = name
            self._registry.save(registry)
            return self._registry.dataset_summary(record, emb)

    def _delete_qdrant_chunks(
        self,
        *,
        dataset_id: str,
        document_id: str | None = None,
        dims: set[int],
    ) -> None:
        self._index.delete_chunks(dataset_id=dataset_id, document_id=document_id, dims=dims)

    def _delete_dataset_sync(self, request: DeleteDatasetRequest) -> Outcome:
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            record = registry["datasets"].get(request.dataset_id)
            if record is None:
                return Outcome(done=False)
            dims = {emb.dim, int(record.get("embedding_dim") or 0)}
            self._delete_qdrant_chunks(dataset_id=request.dataset_id, dims=dims)
            dataset_files = self._registry.files_dir / request.dataset_id
            if dataset_files.is_dir():
                self._registry.move_to_deleted(dataset_files, request.dataset_id)
            del registry["datasets"][request.dataset_id]
            self._registry.save(registry)
            return Outcome(done=True)

    def _list_documents_sync(self, query: DocumentsQuery) -> KnowledgeDocuments:
        with self._lock:
            registry = self._registry.load()
            dataset = registry["datasets"].get(query.dataset_id)
            if dataset is None:
                raise KnowledgeError("找不到指定的知識庫", status_code=404)
            all_docs = [
                self._registry.document_summary(doc)
                for doc in (dataset.get("documents") or {}).values()
            ]
            all_docs.sort(key=lambda item: (item.created_at, item.id))
            page = max(1, int(query.page))
            page_size = max(1, min(200, int(query.page_size)))
            start = (page - 1) * page_size
            end = start + page_size
            sliced = all_docs[start:end]
            return KnowledgeDocuments(
                dataset_id=query.dataset_id,
                documents=tuple(sliced),
                total=len(all_docs),
                page=page,
                page_size=page_size,
                has_more=end < len(all_docs),
            )

    def _embed_chunks(
        self,
        *,
        dataset_id: str,
        document_id: str,
        document_name: str,
        text: str,
        emb: ActiveEmbeddingConfig,
    ) -> list[Document]:
        chunks = split_document(
            text,
            meta={
                "dataset_id": dataset_id,
                "document_id": document_id,
                "document_name": document_name,
            },
        )
        if not chunks:
            return []
        for idx, chunk in enumerate(chunks):
            chunk.meta["chunk_index"] = idx
        try:
            embedded = self._document_embedder(emb).run(documents=chunks)
        except Exception as exc:
            raise KnowledgeError(f"嵌入服務失敗：{type(exc).__name__}") from exc
        embedded_docs: list[Document] = list(embedded.get("documents") or [])
        if not embedded_docs:
            raise KnowledgeError("嵌入服務未回傳任何向量")
        expected_dim = emb.dim
        for doc in embedded_docs:
            if not doc.embedding or len(doc.embedding) != expected_dim:
                actual = len(doc.embedding) if doc.embedding else 0
                raise KnowledgeError(
                    f"嵌入向量維度不符：預期 {expected_dim}，實際 {actual}"
                )
        return embedded_docs

    def _embed_and_write_chunks(
        self,
        *,
        dataset_id: str,
        document_id: str,
        document_name: str,
        text: str,
        emb: ActiveEmbeddingConfig,
    ) -> int:
        embedded_docs = self._embed_chunks(
            dataset_id=dataset_id,
            document_id=document_id,
            document_name=document_name,
            text=text,
            emb=emb,
        )
        if not embedded_docs:
            return 0
        store = self._index.store(emb.dim)
        store.write_documents(embedded_docs)
        return len(embedded_docs)

    def _store_new_document(
        self,
        *,
        dataset_id: str,
        safe_name: str,
        ext: str,
        raw_bytes: bytes,
    ) -> DocumentSummary:
        if len(raw_bytes) > self._config.max_upload_bytes:
            raise KnowledgeError("檔案大小超過上限")

        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            dataset = registry["datasets"].get(dataset_id)
            if dataset is None:
                raise KnowledgeError("找不到指定的知識庫", status_code=404)
            if self._registry.dataset_needs_reindex(dataset, emb):
                if dataset.get("documents"):
                    raise KnowledgeError(
                        "此知識庫的嵌入模型與目前設定不符，請先執行重建索引後再上傳文件"
                    )
                dataset["embedding_model"] = emb.model_id
                dataset["embedding_dim"] = emb.dim

            try:
                text = parse_document_bytes(safe_name, raw_bytes)
            except DocumentParseError as exc:
                raise KnowledgeError(str(exc)) from exc

            doc_id = uuid4().hex
            stored_rel = f"{dataset_id}/{doc_id}{ext}"
            stored_path = self._registry.files_dir / stored_rel
            stored_path.parent.mkdir(parents=True, exist_ok=True)
            stored_path.write_bytes(raw_bytes)

            if not text:
                doc_record = {
                    "id": doc_id,
                    "dataset_id": dataset_id,
                    "name": safe_name,
                    "stored_rel": stored_rel,
                    "status": "empty",
                    "chunk_count": 0,
                    "size_bytes": len(raw_bytes),
                    "error": _empty_text_error(ext),
                    "created_at": _utc_now_iso(),
                }
                dataset.setdefault("documents", {})[doc_id] = doc_record
                self._registry.save(registry)
                return self._registry.document_summary(doc_record)

            try:
                chunk_count = self._embed_and_write_chunks(
                    dataset_id=dataset_id,
                    document_id=doc_id,
                    document_name=safe_name,
                    text=text,
                    emb=emb,
                )
            except Exception:
                stored_path.unlink(missing_ok=True)
                raise

            doc_record = {
                "id": doc_id,
                "dataset_id": dataset_id,
                "name": safe_name,
                "stored_rel": stored_rel,
                "status": "ready" if chunk_count > 0 else "empty",
                "chunk_count": chunk_count,
                "size_bytes": len(raw_bytes),
                "error": "",
                "created_at": _utc_now_iso(),
            }
            dataset.setdefault("documents", {})[doc_id] = doc_record
            self._registry.save(registry)
            return self._registry.document_summary(doc_record)

    def _upload_document_sync(self, request: UploadDocumentRequest) -> DocumentSummary:
        try:
            safe_name, ext = normalize_filename(request.filename)
        except DocumentParseError as exc:
            raise KnowledgeError(str(exc)) from exc
        try:
            raw_bytes = base64.b64decode(request.content_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise KnowledgeError("檔案內容不是有效的 Base64 編碼") from exc
        return self._store_new_document(
            dataset_id=request.dataset_id,
            safe_name=safe_name,
            ext=ext,
            raw_bytes=raw_bytes,
        )

    def _create_text_document_sync(self, request: CreateTextDocumentRequest) -> DocumentSummary:
        safe_name, ext = _normalize_text_filename(request.name, default_ext=".md")
        raw_bytes = request.content.encode("utf-8")
        return self._store_new_document(
            dataset_id=request.dataset_id,
            safe_name=safe_name,
            ext=ext,
            raw_bytes=raw_bytes,
        )

    def _get_document_content_sync(self, query: DocumentContentQuery) -> DocumentContent:
        with self._lock:
            registry = self._registry.load()
            dataset = registry["datasets"].get(query.dataset_id)
            if dataset is None:
                raise KnowledgeError("找不到指定的知識庫", status_code=404)
            doc_record = (dataset.get("documents") or {}).get(query.document_id)
            if doc_record is None:
                raise KnowledgeError("找不到指定的文件", status_code=404)

            name = str(doc_record["name"])
            ext = Path(name).suffix.lower()
            if ext not in _EDITABLE_EXTENSIONS:
                return DocumentContent(
                    dataset_id=query.dataset_id,
                    document_id=query.document_id,
                    name=name,
                    content="",
                    editable=False,
                )

            stored_rel = doc_record.get("stored_rel")
            stored_path = (
                self._registry.files_dir / stored_rel
                if isinstance(stored_rel, str) and stored_rel
                else None
            )
            if stored_path is None or not stored_path.is_file():
                raise KnowledgeError("找不到原始文件檔案", status_code=404)

            return DocumentContent(
                dataset_id=query.dataset_id,
                document_id=query.document_id,
                name=name,
                content=_read_raw_text(stored_path),
                editable=True,
            )

    def _update_document_sync(self, request: UpdateDocumentRequest) -> DocumentSummary:
        has_content = request.content is not None
        has_file = request.filename is not None or request.content_b64 is not None
        if has_content and has_file:
            raise KnowledgeError("不可同時以文字內容與檔案覆蓋更新文件")
        if (request.filename is not None) != (request.content_b64 is not None):
            raise KnowledgeError("覆蓋文件須同時提供檔名與檔案內容")
        if request.name is None and not has_content and not has_file:
            raise KnowledgeError("請提供要更新的名稱、文字內容或檔案")

        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            dataset = registry["datasets"].get(request.dataset_id)
            if dataset is None:
                raise KnowledgeError("找不到指定的知識庫", status_code=404)
            docs = dataset.get("documents") or {}
            doc_record = docs.get(request.document_id)
            if doc_record is None:
                raise KnowledgeError("找不到指定的文件", status_code=404)

            old_name = str(doc_record["name"])
            old_ext = Path(old_name).suffix.lower()
            old_stored_rel = doc_record.get("stored_rel")
            old_stored_path = (
                self._registry.files_dir / old_stored_rel
                if isinstance(old_stored_rel, str) and old_stored_rel
                else None
            )

            # Case 1: Rename only (no content or file replacement)
            if not has_content and not has_file:
                assert request.name is not None
                new_name, new_ext = _normalize_rename(request.name, old_ext=old_ext)
                new_stored_rel = old_stored_rel
                if (
                    old_stored_path is not None
                    and old_stored_path.is_file()
                    and new_ext != old_ext
                ):
                    new_stored_rel = f"{request.dataset_id}/{request.document_id}{new_ext}"
                    new_stored_path = self._registry.files_dir / new_stored_rel
                    shutil.move(str(old_stored_path), str(new_stored_path))

                # Keep Qdrant metadata in sync without calling the embedding server.
                doc_dim = int(dataset.get("embedding_dim") or 0) or emb.dim
                store = self._index.existing_store(doc_dim)
                if store is not None:
                    existing_chunks = store.filter_documents(
                        filters=scope_filter(request.dataset_id, request.document_id)
                    )
                    if existing_chunks:
                        for chunk in existing_chunks:
                            chunk.meta["document_name"] = new_name
                        store.write_documents(existing_chunks, policy=DuplicatePolicy.OVERWRITE)

                doc_record["name"] = new_name
                if new_stored_rel:
                    doc_record["stored_rel"] = new_stored_rel
                self._registry.save(registry)
                return self._registry.document_summary(doc_record)

            # Cases 2 & 3 require re-indexing into the active embedding space
            if self._registry.dataset_needs_reindex(dataset, emb):
                raise KnowledgeError(
                    "此知識庫的嵌入模型與目前設定不符，請先執行重建索引後再更新文件"
                )

            if has_file:
                assert request.filename is not None and request.content_b64 is not None
                try:
                    safe_name, new_ext = normalize_filename(request.filename)
                except DocumentParseError as exc:
                    raise KnowledgeError(str(exc)) from exc
                try:
                    raw_bytes = base64.b64decode(request.content_b64, validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise KnowledgeError("檔案內容不是有效的 Base64 編碼") from exc
                if len(raw_bytes) > self._config.max_upload_bytes:
                    raise KnowledgeError("檔案大小超過上限")
                display_name = safe_name
                if request.name is not None:
                    display_name, _ = _normalize_rename(request.name, old_ext=new_ext)
                try:
                    text = parse_document_bytes(safe_name, raw_bytes)
                except DocumentParseError as exc:
                    raise KnowledgeError(str(exc)) from exc
            else:
                assert request.content is not None
                if old_ext not in _EDITABLE_EXTENSIONS:
                    raise KnowledgeError("僅支援線上編輯 .txt 與 .md 文件")
                if request.name is not None:
                    display_name, new_ext = _normalize_text_filename(
                        request.name, default_ext=old_ext
                    )
                else:
                    display_name, new_ext = old_name, old_ext
                raw_bytes = request.content.encode("utf-8")
                if len(raw_bytes) > self._config.max_upload_bytes:
                    raise KnowledgeError("檔案大小超過上限")
                text = request.content.strip()

            # Compute new embeddings BEFORE deleting old chunks or replacing the raw file.
            embedded_docs: list[Document] = []
            if text:
                embedded_docs = self._embed_chunks(
                    dataset_id=request.dataset_id,
                    document_id=request.document_id,
                    document_name=display_name,
                    text=text,
                    emb=emb,
                )

            dims = {emb.dim, int(dataset.get("embedding_dim") or 0)}
            self._delete_qdrant_chunks(
                dataset_id=request.dataset_id,
                document_id=request.document_id,
                dims=dims,
            )
            if embedded_docs:
                store = self._index.store(emb.dim)
                store.write_documents(embedded_docs)

            new_stored_rel = f"{request.dataset_id}/{request.document_id}{new_ext}"
            new_stored_path = self._registry.files_dir / new_stored_rel
            new_stored_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_file = new_stored_path.with_name(f".{new_stored_path.name}.tmp")
            try:
                with tmp_file.open("wb") as handle:
                    handle.write(raw_bytes)
                    handle.flush()
                    os.fsync(handle.fileno())
                if old_stored_path is not None and old_stored_path.is_file():
                    if old_stored_path == new_stored_path:
                        # Archive previous version before atomic replacement so no user content is lost.
                        self._registry.archive(
                            old_stored_path,
                            request.document_id,
                            name=old_name,
                            copy=True,
                        )
                        os.replace(tmp_file, new_stored_path)
                    else:
                        os.replace(tmp_file, new_stored_path)
                        self._registry.archive(
                            old_stored_path,
                            request.document_id,
                            name=old_name,
                            copy=False,
                        )
                else:
                    os.replace(tmp_file, new_stored_path)
            except Exception:
                tmp_file.unlink(missing_ok=True)
                raise

            chunk_count = len(embedded_docs)
            doc_record["name"] = display_name
            doc_record["stored_rel"] = new_stored_rel
            doc_record["size_bytes"] = len(raw_bytes)
            doc_record["chunk_count"] = chunk_count
            if not text:
                doc_record["status"] = "empty"
                doc_record["error"] = _empty_text_error(new_ext)
            else:
                doc_record["status"] = "ready" if chunk_count > 0 else "empty"
                doc_record["error"] = ""
            self._registry.save(registry)
            return self._registry.document_summary(doc_record)

    def _get_document_chunks_sync(self, query: DocumentChunksQuery) -> DocumentChunks:
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            dataset = registry["datasets"].get(query.dataset_id)
            if dataset is None:
                raise KnowledgeError("找不到指定的知識庫", status_code=404)
            doc_record = (dataset.get("documents") or {}).get(query.document_id)
            if doc_record is None:
                raise KnowledgeError("找不到指定的文件", status_code=404)

            name = str(doc_record["name"])
            dim = int(dataset.get("embedding_dim") or 0) or emb.dim
            store = self._index.existing_store(dim)
            if store is None:
                return DocumentChunks(
                    dataset_id=query.dataset_id,
                    document_id=query.document_id,
                    name=name,
                    chunks=(),
                )

            docs = store.filter_documents(
                filters=scope_filter(query.dataset_id, query.document_id)
            )
            docs.sort(
                key=lambda d: (
                    int(d.meta["chunk_index"])
                    if isinstance((d.meta or {}).get("chunk_index"), int)
                    else 10**9,
                    str(d.id),
                )
            )
            items: list[DocumentChunk] = []
            for pos, doc in enumerate(docs):
                meta_idx = (doc.meta or {}).get("chunk_index")
                index = int(meta_idx) if isinstance(meta_idx, int) else pos
                content = str(doc.content or "")
                items.append(
                    DocumentChunk(
                        index=index,
                        content=content,
                        char_count=len(content),
                    )
                )
            return DocumentChunks(
                dataset_id=query.dataset_id,
                document_id=query.document_id,
                name=name,
                chunks=tuple(items),
            )

    def _delete_document_sync(self, request: DeleteDocumentRequest) -> Outcome:
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            dataset = registry["datasets"].get(request.dataset_id)
            if dataset is None:
                return Outcome(done=False)
            docs = dataset.get("documents") or {}
            doc_record = docs.get(request.document_id)
            if doc_record is None:
                return Outcome(done=False)
            dims = {emb.dim, int(dataset.get("embedding_dim") or 0)}
            self._delete_qdrant_chunks(
                dataset_id=request.dataset_id,
                document_id=request.document_id,
                dims=dims,
            )
            stored_rel = doc_record.get("stored_rel")
            if isinstance(stored_rel, str) and stored_rel:
                stored_path = self._registry.files_dir / stored_rel
                if stored_path.is_file():
                    self._registry.move_to_deleted(stored_path, request.document_id)
            del docs[request.document_id]
            self._registry.save(registry)
            return Outcome(done=True)

    def _reindex_dataset_sync(self, request: ReindexDatasetRequest) -> ReindexResult:
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            dataset = registry["datasets"].get(request.dataset_id)
            if dataset is None:
                raise KnowledgeError("找不到指定的知識庫", status_code=404)

            old_dim = int(dataset.get("embedding_dim") or 0)
            dims = {emb.dim, old_dim}
            self._delete_qdrant_chunks(dataset_id=request.dataset_id, dims=dims)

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
                    chunks = self._embed_and_write_chunks(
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
                dataset["embedding_model"] = emb.model_id
                dataset["embedding_dim"] = emb.dim
            self._registry.save(registry)
            return ReindexResult(
                dataset=self._registry.dataset_summary(dataset, emb),
                indexed_documents=indexed_documents,
                failed_documents=failed_documents,
                chunk_count=total_chunks,
            )

    def _reindex_all_sync(self) -> ReindexAllResult:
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
                res = self._reindex_dataset_sync(ReindexDatasetRequest(dataset_id=ds_id))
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

    def _retrieve_sync(self, request: RetrievalRequest) -> Retrieval:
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
                    f"知識庫（{names}）使用的嵌入模型與目前設定不符，請先至控制台重建索引"
                )

            try:
                embedded = self._text_embedder(emb).run(text=question)
            except Exception as exc:
                raise KnowledgeError(f"嵌入查詢失敗：{type(exc).__name__}") from exc
            query_embedding = embedded.get("embedding")
            if not isinstance(query_embedding, list) or len(query_embedding) != emb.dim:
                raise KnowledgeError("嵌入查詢回傳的向量維度與目前設定不符")

            store = self._index.existing_store(emb.dim)
            if store is None:
                return Retrieval(status="empty", sources=())

            filters = scope_filter(dataset_ids, document_ids or None)

            retriever = QdrantEmbeddingRetriever(
                document_store=store,
                top_k=MAX_CHUNKS,
                score_threshold=self._config.similarity_threshold,
            )
            result = retriever.run(query_embedding=query_embedding, filters=filters)
            documents: list[Document] = list(result.get("documents") or [])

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
                )
            )
        return Retrieval(status="matched" if sources else "empty", sources=tuple(sources))
