# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Chunk sizes follow the active embedding model's context window."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

from haystack import Document

from src.knowledge.config import KnowledgeConfig
from src.knowledge.embedding_supervisor import ActiveEmbeddingConfig
from src.knowledge.parsers import MAX_SPLIT_CHARS, max_chars_for_context
from src.knowledge.schemas import CreateDatasetRequest, CreateTextDocumentRequest
from src.knowledge.service import KnowledgeService

# No whitespace or punctuation, so only the length bound decides where to split.
DENSE_CJK = "國立台灣博物館展示自然史與人文典藏資料" * 200


class _StubSupervisor:
    def __init__(self, emb: ActiveEmbeddingConfig) -> None:
        self._emb = emb

    def active_config(self) -> ActiveEmbeddingConfig:
        return self._emb

    def ensure_running(self) -> None:
        return None


class _RecordingEmbedder:
    def __init__(self, dim: int) -> None:
        self.dim = dim
        self.inputs: list[str] = []

    def run(self, documents: list[Document]) -> dict[str, list[Document]]:
        self.inputs.extend(doc.content or "" for doc in documents)
        return {
            "documents": [replace(doc, embedding=[0.25] * self.dim) for doc in documents]
        }


def _index_with_context(tmp_path: Path, context_size: int) -> list[str]:
    emb = ActiveEmbeddingConfig(
        model_id="m",
        dim=4,
        pooling="cls",
        context_size=context_size,
        url="http://127.0.0.1:1/v1",
        owned=False,
        pid=None,
    )
    service = KnowledgeService(
        config=KnowledgeConfig(storage_dir=tmp_path),
        supervisor=_StubSupervisor(emb),  # type: ignore[arg-type]
    )
    recorder = _RecordingEmbedder(emb.dim)
    service._document_embedder = lambda _emb: recorder  # type: ignore[method-assign]
    async def _run() -> None:
        ds = await service.create_dataset(CreateDatasetRequest(name="ctx-test"))
        await service.create_text_document(
            CreateTextDocumentRequest(
                dataset_id=ds.id,
                name="long.txt",
                content=DENSE_CJK,
            )
        )

    asyncio.run(_run())
    return recorder.inputs


def test_small_context_model_gets_chunks_that_fit_its_window(tmp_path: Path) -> None:
    # BERT-style Chinese tokenizers spend one token per character plus [CLS]/[SEP].
    chunks = _index_with_context(tmp_path, context_size=512)

    assert chunks
    assert max(len(chunk) for chunk in chunks) < 512 // 2


def test_default_context_keeps_the_existing_chunk_size(tmp_path: Path) -> None:
    chunks = _index_with_context(tmp_path, context_size=2048)

    assert max(len(chunk) for chunk in chunks) == MAX_SPLIT_CHARS


def test_max_chars_for_context_clamps_bounds() -> None:
    assert max_chars_for_context(64) == 64
    assert max_chars_for_context(512) == 232
    assert max_chars_for_context(2048) == MAX_SPLIT_CHARS
    assert max_chars_for_context(8192) == MAX_SPLIT_CHARS
