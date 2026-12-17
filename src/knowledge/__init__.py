# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Embedded Haystack + Qdrant local knowledge engine and scope settings."""
from __future__ import annotations

from src.knowledge.config import (
    DEFAULT_EMBEDDING_API_KEY,
    DEFAULT_EMBEDDING_DIM,
    DEFAULT_EMBEDDING_HOST,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_EMBEDDING_POOLING,
    DEFAULT_EMBEDDING_PORT,
    DEFAULT_EMBEDDING_URL,
    DEFAULT_MAX_UPLOAD_BYTES,
    DEFAULT_MODELS_DIR,
    DEFAULT_RETRIEVAL_BUDGET_SECONDS,
    DEFAULT_SIMILARITY_THRESHOLD,
    DEFAULT_STORAGE_DIR,
    KnowledgeConfig,
    KnowledgeError,
    retrieval_budget_seconds,
)
from src.knowledge.embedding_supervisor import (
    CURATED_MODELS,
    ActiveEmbeddingConfig,
    CuratedEmbeddingModel,
    EmbeddingSupervisor,
)
from src.knowledge.service import (
    KnowledgeService,
    close_knowledge_service,
    get_knowledge_service,
    retrieval_prompt,
)

__all__ = [
    "ActiveEmbeddingConfig",
    "CURATED_MODELS",
    "CuratedEmbeddingModel",
    "DEFAULT_EMBEDDING_API_KEY",
    "DEFAULT_EMBEDDING_DIM",
    "DEFAULT_EMBEDDING_HOST",
    "DEFAULT_EMBEDDING_MODEL",
    "DEFAULT_EMBEDDING_POOLING",
    "DEFAULT_EMBEDDING_PORT",
    "DEFAULT_EMBEDDING_URL",
    "DEFAULT_MAX_UPLOAD_BYTES",
    "DEFAULT_MODELS_DIR",
    "DEFAULT_RETRIEVAL_BUDGET_SECONDS",
    "DEFAULT_SIMILARITY_THRESHOLD",
    "DEFAULT_STORAGE_DIR",
    "EmbeddingSupervisor",
    "KnowledgeConfig",
    "KnowledgeError",
    "KnowledgeService",
    "close_knowledge_service",
    "get_knowledge_service",
    "retrieval_budget_seconds",
    "retrieval_prompt",
]
