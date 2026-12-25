# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Chunk sizes follow the active embedding model's context window."""
from __future__ import annotations

from pathlib import Path

import pytest
from haystack import Document

from nova_llm.knowledge.config import KnowledgeConfig
from nova_llm.knowledge.embedding import ChunkEmbedder
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig
from nova_llm.knowledge.parsers import MAX_SPLIT_CHARS

pytestmark = pytest.mark.llm

# No whitespace or punctuation, so only the length bound decides where to split.
DENSE_CJK = "國立台灣博物館展示自然史與人文典藏資料" * 200


class _RecordingEmbedder:
    def __init__(self, dim: int) -> None:
        self.dim = dim
        self.inputs: list[str] = []

    def run(self, documents: list[Document]) -> dict[str, list[Document]]:
        self.inputs.extend(doc.content or "" for doc in documents)
        for doc in documents:
            doc.embedding = [0.0] * self.dim
        return {"documents": documents}


def _embed(tmp_path: Path, context_size: int) -> list[str]:
    emb = ActiveEmbeddingConfig(
        model_id="m", dim=4, pooling="cls", context_size=context_size,
        url="http://127.0.0.1:1/v1", owned=False, pid=None,
    )
    embedder = ChunkEmbedder(KnowledgeConfig(storage_dir=tmp_path), index=None)  # type: ignore[arg-type]
    recorder = _RecordingEmbedder(emb.dim)
    embedder.document_embedder = lambda _emb: recorder  # type: ignore[method-assign]
    embedder.embed_chunks(
        dataset_id="ds", document_id="doc", document_name="long.txt", text=DENSE_CJK, emb=emb
    )
    return recorder.inputs


def test_small_context_model_gets_chunks_that_fit_its_window(tmp_path: Path) -> None:
    # BERT-style Chinese tokenizers spend one token per character plus [CLS]/[SEP].
    chunks = _embed(tmp_path, context_size=512)

    assert chunks
    assert max(len(chunk) for chunk in chunks) < 512 // 2


def test_default_context_keeps_the_existing_chunk_size(tmp_path: Path) -> None:
    chunks = _embed(tmp_path, context_size=2048)

    assert max(len(chunk) for chunk in chunks) == MAX_SPLIT_CHARS


def test_a_whole_indexed_chunk_reaches_the_model():
    from nova_llm.knowledge.parsers import MAX_SPLIT_CHARS
    from nova_llm.knowledge.text_rules import retrieval_prompt

    chunk = "票" * (MAX_SPLIT_CHARS - 1) + "尾"
    assert chunk in retrieval_prompt([{"document_name": "票價", "content": chunk}])
