# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Dataset and document operations of the knowledge base.

The caller's single re-entrant lock is passed in and held across every
operation, including embedding HTTP calls. Document ids and stored paths come
from the registry, never from request strings.
"""
from __future__ import annotations

import base64
import binascii
import os
import shutil
import threading
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from uuid import uuid4

from haystack import Document
from haystack.document_stores.types import DuplicatePolicy

from nova_contracts.llm import (
    CreateDatasetRequest,
    CreateTextDocumentRequest,
    DatasetSummary,
    DeleteDatasetRequest,
    DeleteDocumentRequest,
    DocumentChunk,
    DocumentChunks,
    DocumentChunksQuery,
    DocumentContent,
    DocumentContentQuery,
    DocumentSummary,
    DocumentsQuery,
    KnowledgeDatasets,
    KnowledgeDocuments,
    Outcome,
    UpdateDatasetRequest,
    UpdateDocumentRequest,
    UploadDocumentRequest,
)
from nova_llm.knowledge.config import KnowledgeConfig, KnowledgeError
from nova_llm.knowledge.embedding import ChunkEmbedder
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig
from nova_llm.knowledge.parsers import (
    DocumentParseError,
    normalize_filename,
    parse_document_bytes,
)
from nova_llm.knowledge.registry import KnowledgeRegistry
from nova_llm.knowledge.text_rules import (
    _EDITABLE_EXTENSIONS,
    _bounded_text,
    _empty_text_error,
    _normalize_rename,
    _normalize_text_filename,
    _read_raw_text,
    _utc_now_iso,
)
from nova_llm.knowledge.vector_store import VectorIndex, scope_filter


class _Replacement:
    """Parsed replacement payload of a document update."""

    __slots__ = ("display_name", "new_ext", "raw_bytes", "text")

    def __init__(self, display_name: str, new_ext: str, raw_bytes: bytes, text: str) -> None:
        self.display_name = display_name
        self.new_ext = new_ext
        self.raw_bytes = raw_bytes
        self.text = text


class DocumentOperations:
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

    # ------------------------------------------------------------ datasets

    def list_datasets(self) -> KnowledgeDatasets:
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            datasets = [
                self._registry.dataset_summary(record, emb)
                for record in registry["datasets"].values()
            ]
            datasets.sort(key=lambda item: (item.created_at, item.id))
            return KnowledgeDatasets(datasets=tuple(datasets))

    def create_dataset(self, request: CreateDatasetRequest) -> DatasetSummary:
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

    def update_dataset(self, request: UpdateDatasetRequest) -> DatasetSummary:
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

    def delete_dataset(self, request: DeleteDatasetRequest) -> Outcome:
        with self._lock:
            emb = self._active_embedding()
            registry = self._registry.load()
            record = registry["datasets"].get(request.dataset_id)
            if record is None:
                return Outcome(done=False)
            dims = {emb.dim, int(record.get("embedding_dim") or 0)}
            self._index.delete_chunks(dataset_id=request.dataset_id, dims=dims)
            dataset_files = self._registry.files_dir / request.dataset_id
            if dataset_files.is_dir():
                self._registry.move_to_deleted(dataset_files, request.dataset_id)
            del registry["datasets"][request.dataset_id]
            self._registry.save(registry)
            return Outcome(done=True)

    # ------------------------------------------------------------ documents

    def list_documents(self, query: DocumentsQuery) -> KnowledgeDocuments:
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
                        "此知識庫索引不完整或嵌入模型與目前設定不符，請先執行重建索引後再上傳文件"
                    )
                dataset.pop("index_incomplete", None)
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
                chunk_count = self._embedder.embed_and_write_chunks(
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

    def upload_document(self, request: UploadDocumentRequest) -> DocumentSummary:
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

    def create_text_document(self, request: CreateTextDocumentRequest) -> DocumentSummary:
        safe_name, ext = _normalize_text_filename(request.name, default_ext=".md")
        raw_bytes = request.content.encode("utf-8")
        return self._store_new_document(
            dataset_id=request.dataset_id,
            safe_name=safe_name,
            ext=ext,
            raw_bytes=raw_bytes,
        )

    def get_document_content(self, query: DocumentContentQuery) -> DocumentContent:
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

            stored_path = self._recorded_path(doc_record)
            if stored_path is None or not stored_path.is_file():
                raise KnowledgeError("找不到原始文件檔案", status_code=404)

            return DocumentContent(
                dataset_id=query.dataset_id,
                document_id=query.document_id,
                name=name,
                content=_read_raw_text(stored_path),
                editable=True,
            )

    def update_document(self, request: UpdateDocumentRequest) -> DocumentSummary:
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

            # Case 1: rename only (no content or file replacement).
            if not has_content and not has_file:
                self._rename_only(request, registry, dataset, doc_record, emb)
                return self._registry.document_summary(doc_record)

            # Cases 2 & 3 require re-indexing into the active embedding space.
            if self._registry.dataset_needs_reindex(dataset, emb):
                raise KnowledgeError(
                    "此知識庫索引不完整或嵌入模型與目前設定不符，請先執行重建索引後再更新文件"
                )

            old_name = str(doc_record["name"])
            old_ext = Path(old_name).suffix.lower()
            old_stored_path = self._recorded_path(doc_record)

            replacement = self._parse_replacement(
                request, has_file=has_file, old_name=old_name, old_ext=old_ext
            )
            display_name = replacement.display_name
            new_ext = replacement.new_ext
            text = replacement.text

            # Compute new embeddings BEFORE deleting old chunks or replacing the raw file.
            embedded_docs: list[Document] = []
            if text:
                embedded_docs = self._embedder.embed_chunks(
                    dataset_id=request.dataset_id,
                    document_id=request.document_id,
                    document_name=display_name,
                    text=text,
                    emb=emb,
                )

            store = self._index.store(emb.dim)
            filters = scope_filter(request.dataset_id, request.document_id)
            previous = store.filter_documents(filters=filters)

            def restore_vectors():
                store.delete_by_filter(filters=filters)
                if previous:
                    store.write_documents(previous)

            # The on-disk guard survives an interrupted update or failed rollback.
            dataset["index_incomplete"] = True
            self._registry.save(registry)
            rollback = ExitStack()
            try:
                rel = self._swap_stored_file(
                    request, new_ext=new_ext, raw_bytes=replacement.raw_bytes,
                    old_stored_path=old_stored_path, old_name=old_name, rollback=rollback,
                )
                rollback.callback(restore_vectors)
                store.delete_by_filter(filters=filters)
                if embedded_docs:
                    store.write_documents(embedded_docs)
                doc_record.update(
                    name=display_name, stored_rel=rel,
                    size_bytes=len(replacement.raw_bytes), chunk_count=len(embedded_docs),
                    status="ready" if embedded_docs else "empty",
                    error="" if text else _empty_text_error(new_ext),
                )
                dataset.pop("index_incomplete")
                self._registry.save(registry)
            except Exception as exc:
                rollback.close()
                original = self._registry.load()
                original["datasets"][request.dataset_id].pop("index_incomplete", None)
                self._registry.save(original)
                raise KnowledgeError("文件更新失敗，已還原原始內容。", status_code=500) from exc
            return self._registry.document_summary(doc_record)

    def _rename_only(
        self,
        request: UpdateDocumentRequest,
        registry: dict[str, Any],
        dataset: dict[str, Any],
        doc_record: dict[str, Any],
        emb: ActiveEmbeddingConfig,
    ) -> None:
        """Rename a document and keep Qdrant metadata in sync without embedding."""
        assert request.name is not None
        old_name = str(doc_record["name"])
        old_ext = Path(old_name).suffix.lower()
        old_stored_rel = doc_record.get("stored_rel")
        old_stored_path = self._recorded_path(doc_record)

        new_name, new_ext = _normalize_rename(request.name, old_ext=old_ext)
        new_stored_rel = old_stored_rel
        if old_stored_path is not None and old_stored_path.is_file() and new_ext != old_ext:
            new_stored_rel = f"{request.dataset_id}/{request.document_id}{new_ext}"
            new_stored_path = self._registry.files_dir / new_stored_rel
            shutil.move(str(old_stored_path), str(new_stored_path))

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

    def _parse_replacement(
        self,
        request: UpdateDocumentRequest,
        *,
        has_file: bool,
        old_name: str,
        old_ext: str,
    ) -> _Replacement:
        """Validate and parse the replacement file or text of an update."""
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
            return _Replacement(display_name, new_ext, raw_bytes, text)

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
        return _Replacement(display_name, new_ext, raw_bytes, request.content.strip())

    def _swap_stored_file(
        self,
        request: UpdateDocumentRequest,
        *,
        new_ext: str,
        raw_bytes: bytes,
        old_stored_path: Path | None,
        old_name: str,
        rollback: ExitStack,
    ) -> str:
        """Archive the original and restore it if the index or registry write fails."""
        rel = f"{request.dataset_id}/{request.document_id}{new_ext}"
        path = self._registry.files_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        backup = None
        try:
            with tmp.open("wb") as handle:
                handle.write(raw_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            if old_stored_path is not None and old_stored_path.is_file():
                backup = self._registry.archive(
                    old_stored_path, request.document_id, name=old_name, copy=True,
                )
            os.replace(tmp, path)
            if old_stored_path != path or backup is None:
                rollback.callback(path.unlink, missing_ok=True)
            if backup is not None:
                rollback.callback(os.replace, backup, old_stored_path)
                if old_stored_path != path:
                    old_stored_path.unlink()
            return rel
        finally:
            tmp.unlink(missing_ok=True)

    def get_document_chunks(self, query: DocumentChunksQuery) -> DocumentChunks:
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

    def delete_document(self, request: DeleteDocumentRequest) -> Outcome:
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
            self._index.delete_chunks(
                dataset_id=request.dataset_id,
                document_id=request.document_id,
                dims=dims,
            )
            stored_path = self._recorded_path(doc_record)
            if stored_path is not None and stored_path.is_file():
                self._registry.move_to_deleted(stored_path, request.document_id)
            del docs[request.document_id]
            self._registry.save(registry)
            return Outcome(done=True)

    def _recorded_path(self, doc_record: dict[str, Any]) -> Path | None:
        """Resolve the server-recorded stored file of a document, if any."""
        stored_rel = doc_record.get("stored_rel")
        if isinstance(stored_rel, str) and stored_rel:
            return self._registry.files_dir / stored_rel
        return None
