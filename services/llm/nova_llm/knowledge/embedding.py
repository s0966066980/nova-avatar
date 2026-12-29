# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Embedding clients and chunk embedding for the knowledge base.

No lock here: the caller (``KnowledgeService``) holds its single re-entrant lock
around every use, including the embedding HTTP calls.
"""
from __future__ import annotations

from collections import OrderedDict

from haystack import Document
from haystack.components.embedders import OpenAIDocumentEmbedder, OpenAITextEmbedder
from haystack.utils import Secret

from nova_llm.knowledge.config import KnowledgeConfig, KnowledgeError
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig
from nova_llm.knowledge.parsers import max_chars_for_context, split_document
from nova_llm.knowledge.vector_store import VectorIndex


class ChunkEmbedder:
    """Splits text into chunks, embeds them and writes them to the vector index."""

    def __init__(self, config: KnowledgeConfig, index: VectorIndex) -> None:
        self._config = config
        self._index = index
        self._questions: OrderedDict[tuple[str, str, str], list[float]] = OrderedDict()

    def document_embedder(self, emb: ActiveEmbeddingConfig) -> OpenAIDocumentEmbedder:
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

    def text_embedder(self, emb: ActiveEmbeddingConfig) -> OpenAITextEmbedder:
        cfg = self._config
        return OpenAITextEmbedder(
            api_key=Secret.from_token(cfg.embedding_api_key or "local"),
            model=emb.model_id,
            api_base_url=emb.url,
            timeout=cfg.retrieval_timeout,
            max_retries=0,
        )

    def question_vector(self, text: str, emb: ActiveEmbeddingConfig) -> list[float]:
        """The vector of a question; the datasets and the sites of one turn ask for the same ones."""
        key = (emb.url, emb.model_id, text)
        vector = self._questions.get(key)
        if vector is None:
            vector = self.text_embedder(emb).run(text=text).get("embedding")
            self._questions[key] = vector
            while len(self._questions) > 8:
                self._questions.popitem(last=False)
        return vector

    def embed_chunks(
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
            max_chars=max_chars_for_context(emb.context_size),
        )
        if not chunks:
            return []
        for idx, chunk in enumerate(chunks):
            chunk.meta["chunk_index"] = idx
        try:
            embedded = self.document_embedder(emb).run(documents=chunks)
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

    def embed_and_write_chunks(
        self,
        *,
        dataset_id: str,
        document_id: str,
        document_name: str,
        text: str,
        emb: ActiveEmbeddingConfig,
    ) -> int:
        embedded_docs = self.embed_chunks(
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
