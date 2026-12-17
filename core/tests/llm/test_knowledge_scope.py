# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Knowledge contract DTOs, OpenAPI operations, and per-avatar knowledge scope rules."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from nova_contracts.llm import (
    HTTP_API,
    CreateDatasetRequest,
    DatasetSummary,
    DeleteDatasetRequest,
    DeleteDocumentRequest,
    DocumentSummary,
    DocumentsQuery,
    KnowledgeDatasets,
    KnowledgeDocuments,
    KnowledgeStatus,
    LlmService,
    ReindexDatasetRequest,
    ReindexResult,
    Retrieval,
    RetrievalRequest,
    RetrievedChunk,
    UploadDocumentRequest,
)
from nova_core.profiles import knowledge_scope

pytestmark = pytest.mark.llm


def test_knowledge_scope_uses_knowledge_settings_yaml():
    assert knowledge_scope.SETTINGS_FILE.name == "knowledge_settings.yaml"


@pytest.mark.parametrize("valid_id", ["kb1", "product-faq_2026", "A" * 64, "a" * 32])
def test_knowledge_id_accepts_safe_slugs_up_to_64_chars(valid_id):
    assert knowledge_scope.knowledge_id(valid_id) == valid_id


@pytest.mark.parametrize(
    "invalid_id",
    [
        "",
        "../secret",
        "dir/sub",
        "dir\\sub",
        ".hidden",
        "-leading-dash",
        "_leading_underscore",
        "has space",
        "bad!char",
        "a" * 65,
        123,
        None,
    ],
)
def test_knowledge_id_rejects_path_traversal_and_unsafe_values(invalid_id):
    with pytest.raises(ValueError):
        knowledge_scope.knowledge_id(invalid_id)


def test_avatar_settings_round_trip_with_generic_knowledge_ids(tmp_path, monkeypatch):
    settings_path = tmp_path / "knowledge_settings.yaml"
    monkeypatch.setattr(knowledge_scope, "SETTINGS_FILE", settings_path)

    saved = knowledge_scope.save_avatar_settings(
        "guide", enabled=True, dataset_ids=["venue-guide", "faq_2026"]
    )
    assert saved == {"enabled": True, "dataset_ids": ["venue-guide", "faq_2026"]}
    assert knowledge_scope.avatar_settings("guide") == saved
    assert "RAGFlow" not in settings_path.read_text(encoding="utf-8")


def test_save_avatar_settings_preserves_other_top_level_keys(tmp_path, monkeypatch):
    import yaml

    settings_path = tmp_path / "knowledge_settings.yaml"
    settings_path.write_text(
        yaml.safe_dump(
            {
                "embedding": {
                    "model_id": "bge-m3",
                    "filename": "bge-m3-q8_0.gguf",
                    "dim": 1024,
                    "pooling": "cls",
                },
                "avatars": {
                    "existing": {"enabled": True, "dataset_ids": ["kb_old"]},
                },
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(knowledge_scope, "SETTINGS_FILE", settings_path)

    knowledge_scope.save_avatar_settings("guide", enabled=True, dataset_ids=["kb_new"])

    loaded = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
    assert loaded["embedding"] == {
        "model_id": "bge-m3",
        "filename": "bge-m3-q8_0.gguf",
        "dim": 1024,
        "pooling": "cls",
    }
    assert loaded["avatars"]["existing"] == {"enabled": True, "dataset_ids": ["kb_old"]}
    assert loaded["avatars"]["guide"] == {"enabled": True, "dataset_ids": ["kb_new"]}


def test_save_avatar_settings_serializes_with_sibling_flock(tmp_path, monkeypatch):
    import fcntl
    import threading
    import yaml

    settings_path = tmp_path / "knowledge_settings.yaml"
    lock_path = settings_path.with_name(f".{settings_path.name}.lock")
    monkeypatch.setattr(knowledge_scope, "SETTINGS_FILE", settings_path)

    finished = threading.Event()
    errors: list[BaseException] = []

    def writer() -> None:
        try:
            knowledge_scope.save_avatar_settings("guide", enabled=True, dataset_ids=["kb_1"])
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            finished.set()

    with lock_path.open("a+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            thread = threading.Thread(target=writer)
            thread.start()
            # Must block while another writer holds .knowledge_settings.yaml.lock
            assert not finished.wait(timeout=0.15)
            settings_path.write_text(
                yaml.safe_dump(
                    {"embedding": {"model_id": "qwen3-embedding-0.6b", "dim": 1024, "pooling": "last"}},
                    allow_unicode=True,
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        thread.join(timeout=2.0)

    assert not errors
    assert finished.is_set()
    loaded = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
    assert loaded["embedding"] == {
        "model_id": "qwen3-embedding-0.6b",
        "dim": 1024,
        "pooling": "last",
    }
    assert loaded["avatars"]["guide"] == {"enabled": True, "dataset_ids": ["kb_1"]}


@pytest.mark.parametrize(
    "valid_model_id",
    [
        "bge-m3",
        "nomic-embed-text-v1.5",
        "local_custom.gguf",
        "Qwen3-Embedding-0.6B_Q8_0",
        "A" * 128,
    ],
)
def test_model_id_accepts_safe_identifiers(valid_model_id):
    assert knowledge_scope.model_id(valid_model_id) == valid_model_id


@pytest.mark.parametrize(
    "invalid_model_id",
    [
        "",
        "..",
        "../secret.gguf",
        "foo..bar",
        "dir/model.gguf",
        "dir\\model.gguf",
        ".hidden.gguf",
        "-leading-dash",
        "_leading_underscore",
        "has space.gguf",
        "bad!char",
        "a" * 129,
        123,
        None,
    ],
)
def test_model_id_rejects_path_traversal_and_unsafe_values(invalid_model_id):
    with pytest.raises(ValueError):
        knowledge_scope.model_id(invalid_model_id)


def test_validate_selection_accepts_generic_dataset_and_document_ids():
    selection = knowledge_scope.validate_selection(
        {
            "enabled": True,
            "dataset_ids": ["venue-guide"],
            "document_scope": "selected",
            "document_ids": ["doc-01", "policy_v2"],
        }
    )
    assert selection == {
        "enabled": True,
        "dataset_ids": ["venue-guide"],
        "document_scope": "selected",
        "document_ids": ["doc-01", "policy_v2"],
    }


def test_knowledge_contract_models_validate_and_reject_unknown_fields():
    status = KnowledgeStatus(
        configured=True,
        ready=True,
        embedding_model="bge-m3",
        embedding_dim=1024,
        embedding_url="http://127.0.0.1:11437/v1",
        storage_path="data/knowledge/qdrant",
    )
    dataset = DatasetSummary(
        id="venue-guide",
        name="場域導覽",
        document_count=2,
        chunk_count=10,
        embedding_model="bge-m3",
        embedding_dim=1024,
        needs_reindex=False,
    )
    datasets = KnowledgeDatasets(datasets=(dataset,))
    doc = DocumentSummary(
        id="doc-01",
        dataset_id="venue-guide",
        name="guide.pdf",
        status="ready",
        chunk_count=5,
        size_bytes=2048,
    )
    docs = KnowledgeDocuments(
        dataset_id="venue-guide",
        documents=(doc,),
        total=1,
        page=1,
        page_size=100,
        has_more=False,
    )
    reindex = ReindexResult(dataset=dataset, indexed_documents=2, failed_documents=0, chunk_count=10)
    retrieval = Retrieval(
        status="matched",
        sources=(RetrievedChunk(content="開放時間 09:00", document_name="guide.pdf", document_id="doc-01", dataset_id="venue-guide"),),
    )

    assert status.ready is True
    assert datasets.datasets[0].id == "venue-guide"
    assert docs.documents[0].name == "guide.pdf"
    assert reindex.chunk_count == 10
    assert retrieval.sources[0].dataset_id == "venue-guide"
    assert CreateDatasetRequest(name="場域導覽").name == "場域導覽"
    assert DeleteDatasetRequest(dataset_id="venue-guide").dataset_id == "venue-guide"
    assert ReindexDatasetRequest(dataset_id="venue-guide").dataset_id == "venue-guide"
    assert DocumentsQuery(dataset_id="venue-guide").page == 1
    assert UploadDocumentRequest(dataset_id="venue-guide", filename="a.txt", content_b64="YQ==").filename == "a.txt"
    assert DeleteDocumentRequest(dataset_id="venue-guide", document_id="doc-01").document_id == "doc-01"
    assert RetrievalRequest(question="何時開放？", dataset_ids=("venue-guide",)).document_ids == ()

    with pytest.raises(ValidationError):
        KnowledgeStatus(configured=True, unknown_field="nope")
    with pytest.raises(ValidationError):
        CreateDatasetRequest(name="")


def test_llm_service_and_http_api_expose_knowledge_operations():
    expected_ops = {
        "knowledge_status": ("GET", "/knowledge"),
        "list_datasets": ("GET", "/knowledge/datasets"),
        "create_dataset": ("POST", "/knowledge/datasets"),
        "delete_dataset": ("DELETE", "/knowledge/datasets"),
        "reindex_dataset": ("POST", "/knowledge/datasets/reindex"),
        "list_documents": ("GET", "/knowledge/documents"),
        "upload_document": ("POST", "/knowledge/documents"),
        "delete_document": ("DELETE", "/knowledge/documents"),
        "retrieve": ("POST", "/knowledge/retrieval"),
    }
    by_id = {op.operation_id: (op.method, op.path) for op in HTTP_API.operations}
    for op_id, expected in expected_ops.items():
        assert by_id.get(op_id) == expected
        assert hasattr(LlmService, op_id)
