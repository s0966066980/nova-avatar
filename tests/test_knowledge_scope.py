# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Knowledge config, Pydantic DTOs, per-avatar scope rules, and ragflow migration."""
from __future__ import annotations

import fcntl
import threading

import pytest
import yaml
from pydantic import ValidationError

from src.knowledge import config as knowledge_config
from src.knowledge import schemas, settings


def test_knowledge_config_defaults_and_retrieval_budget_override(monkeypatch, tmp_path):
    assert knowledge_config.DEFAULT_EMBEDDING_PORT == 11437
    assert knowledge_config.DEFAULT_RETRIEVAL_BUDGET_SECONDS == 2.0
    assert knowledge_config.DEFAULT_STORAGE_DIR.name == "knowledge"
    assert knowledge_config.DEFAULT_MODELS_DIR.name == "knowledge"

    monkeypatch.delenv("NOVA_KNOWLEDGE_RETRIEVAL_BUDGET_SECONDS", raising=False)
    assert knowledge_config.retrieval_budget_seconds() == 2.0
    assert knowledge_config.KnowledgeConfig.from_environment().retrieval_budget_seconds == 2.0

    monkeypatch.setenv("NOVA_KNOWLEDGE_RETRIEVAL_BUDGET_SECONDS", "3.5")
    monkeypatch.setenv("NOVA_KNOWLEDGE_DIR", str(tmp_path / "custom_kb"))
    cfg = knowledge_config.KnowledgeConfig.from_environment()
    assert knowledge_config.retrieval_budget_seconds() == 3.5
    assert cfg.retrieval_budget_seconds == 3.5
    assert cfg.storage_dir == tmp_path / "custom_kb"

    monkeypatch.setenv("NOVA_KNOWLEDGE_RETRIEVAL_BUDGET_SECONDS", "not-a-number")
    assert knowledge_config.retrieval_budget_seconds() == 2.0


def test_knowledge_scope_uses_knowledge_settings_yaml():
    assert settings.SETTINGS_FILE.name == "knowledge_settings.yaml"
    assert settings.LEGACY_SETTINGS_FILE.name == "ragflow_settings.yaml"


@pytest.mark.parametrize("valid_id", ["kb1", "product-faq_2026", "A" * 64, "a" * 32])
def test_knowledge_id_accepts_safe_slugs_up_to_64_chars(valid_id):
    assert settings.knowledge_id(valid_id) == valid_id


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
        settings.knowledge_id(invalid_id)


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
    assert settings.model_id(valid_model_id) == valid_model_id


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
        settings.model_id(invalid_model_id)


def test_avatar_settings_defaults_and_round_trip(tmp_path, monkeypatch):
    settings_path = tmp_path / "knowledge_settings.yaml"
    monkeypatch.setattr(settings, "SETTINGS_FILE", settings_path)
    monkeypatch.setattr(settings, "LEGACY_SETTINGS_FILE", tmp_path / "ragflow_settings.yaml")

    assert settings.avatar_settings("alpha") == {
        "enabled": False,
        "dataset_ids": [],
        "document_ids": [],
        "strict_grounding": True,
        "refusal_message": settings.DEFAULT_REFUSAL_MESSAGE,
    }

    saved = settings.save_avatar_settings(
        "guide",
        enabled=True,
        dataset_ids=["venue-guide", "faq_2026"],
        document_ids=["doc-01", "doc_02"],
        strict_grounding=False,
        refusal_message="請洽櫃台人員。",
    )
    assert saved == {
        "enabled": True,
        "dataset_ids": ["venue-guide", "faq_2026"],
        "document_ids": ["doc-01", "doc_02"],
        "strict_grounding": False,
        "refusal_message": "請洽櫃台人員。",
    }
    assert settings.avatar_settings("guide") == saved
    assert settings.referencing_avatars("venue-guide") == ["guide"]
    assert "RAGFlow" not in settings_path.read_text(encoding="utf-8")


def test_avatar_settings_validation_bounds_and_refusal_localization(tmp_path, monkeypatch):
    settings_path = tmp_path / "knowledge_settings.yaml"
    monkeypatch.setattr(settings, "SETTINGS_FILE", settings_path)
    monkeypatch.setattr(settings, "LEGACY_SETTINGS_FILE", tmp_path / "ragflow_settings.yaml")

    assert (
        settings.resolve_refusal_message(settings.avatar_settings("guide"), "en-US")
        == settings.DEFAULT_ENGLISH_REFUSAL_MESSAGE
    )
    assert (
        settings.resolve_refusal_message({"refusal_message": "Custom refusal."}, "en-US")
        == "Custom refusal."
    )

    with pytest.raises(ValueError):
        settings.save_avatar_settings("alpha", enabled=True, dataset_ids=[])
    with pytest.raises(ValueError):
        settings.save_avatar_settings("alpha", enabled=False, dataset_ids=["../bad"])
    with pytest.raises(ValueError):
        settings.save_avatar_settings("../alpha", enabled=False, dataset_ids=[])
    with pytest.raises(ValueError):
        settings.save_avatar_settings("alpha", enabled=False, dataset_ids=[], strict_grounding="yes")
    with pytest.raises(ValueError):
        settings.save_avatar_settings("alpha", enabled=False, dataset_ids=[], refusal_message="x" * 301)
    with pytest.raises(ValueError):
        settings.save_avatar_settings(
            "alpha",
            enabled=True,
            dataset_ids=[f"ds_{i}" for i in range(9)],
        )
    with pytest.raises(ValueError):
        settings.save_avatar_settings(
            "alpha",
            enabled=True,
            dataset_ids=["ds_0"],
            document_ids=[f"doc_{i}" for i in range(201)],
        )
    with pytest.raises(ValueError):
        settings.save_avatar_settings(
            "alpha",
            enabled=False,
            dataset_ids=[],
            document_ids=["doc_1"],
        )


def test_one_time_migration_from_legacy_ragflow_settings(tmp_path, monkeypatch):
    settings_path = tmp_path / "knowledge_settings.yaml"
    legacy_path = tmp_path / "ragflow_settings.yaml"
    legacy_path.write_text(
        yaml.safe_dump(
            {
                "avatars": {
                    "musetalk_avatar": {
                        "enabled": True,
                        "dataset_ids": ["a" * 32, "b" * 32],
                        "strict_grounding": False,
                        "refusal_message": "目前無法確認，請洽服務台。",
                    },
                    "second_avatar": {
                        "enabled": True,
                        "dataset_ids": ["c" * 32],
                    },
                }
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "SETTINGS_FILE", settings_path)
    monkeypatch.setattr(settings, "LEGACY_SETTINGS_FILE", legacy_path)

    migrated = settings.avatar_settings("musetalk_avatar")
    assert migrated == {
        "enabled": False,
        "dataset_ids": [],
        "document_ids": [],
        "strict_grounding": False,
        "refusal_message": "目前無法確認，請洽服務台。",
    }
    assert settings.avatar_settings("second_avatar") == {
        "enabled": False,
        "dataset_ids": [],
        "document_ids": [],
        "strict_grounding": True,
        "refusal_message": settings.DEFAULT_REFUSAL_MESSAGE,
    }
    assert settings_path.is_file()

    # Migration is strictly one-time: subsequent edits are not overwritten by legacy file
    settings.save_avatar_settings(
        "musetalk_avatar",
        enabled=True,
        dataset_ids=["new-kb"],
        strict_grounding=True,
        refusal_message="新版拒答訊息",
    )
    assert settings.avatar_settings("musetalk_avatar")["enabled"] is True
    assert settings.avatar_settings("musetalk_avatar")["dataset_ids"] == ["new-kb"]


def test_save_avatar_settings_preserves_other_top_level_keys(tmp_path, monkeypatch):
    settings_path = tmp_path / "knowledge_settings.yaml"
    settings_path.write_text(
        yaml.safe_dump(
            {
                "embedding": {
                    "model_id": "bge-m3",
                    "filename": "bge-m3-f16.gguf",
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
    monkeypatch.setattr(settings, "SETTINGS_FILE", settings_path)
    monkeypatch.setattr(settings, "LEGACY_SETTINGS_FILE", tmp_path / "ragflow_settings.yaml")

    settings.save_avatar_settings("guide", enabled=True, dataset_ids=["kb_new"])

    loaded = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
    assert loaded["embedding"] == {
        "model_id": "bge-m3",
        "filename": "bge-m3-f16.gguf",
        "dim": 1024,
        "pooling": "cls",
    }
    assert loaded["avatars"]["existing"] == {"enabled": True, "dataset_ids": ["kb_old"]}
    assert loaded["avatars"]["guide"]["enabled"] is True
    assert loaded["avatars"]["guide"]["dataset_ids"] == ["kb_new"]


def test_save_avatar_settings_serializes_with_sibling_flock(tmp_path, monkeypatch):
    settings_path = tmp_path / "knowledge_settings.yaml"
    lock_path = settings_path.with_name(f".{settings_path.name}.lock")
    monkeypatch.setattr(settings, "SETTINGS_FILE", settings_path)
    monkeypatch.setattr(settings, "LEGACY_SETTINGS_FILE", tmp_path / "ragflow_settings.yaml")

    finished = threading.Event()
    errors: list[BaseException] = []

    def writer() -> None:
        try:
            settings.save_avatar_settings("guide", enabled=True, dataset_ids=["kb_1"])
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            finished.set()

    with lock_path.open("a+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            thread = threading.Thread(target=writer)
            thread.start()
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
    assert loaded["avatars"]["guide"]["enabled"] is True
    assert loaded["avatars"]["guide"]["dataset_ids"] == ["kb_1"]


def test_validate_selection_accepts_generic_dataset_and_document_ids():
    selection = settings.validate_selection(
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


def test_knowledge_schema_models_validate_and_reject_unknown_fields():
    status = schemas.KnowledgeStatus(
        configured=True,
        ready=True,
        embedding_model="bge-m3",
        embedding_dim=1024,
        embedding_url="http://127.0.0.1:11437/v1",
        storage_path="data/knowledge/qdrant",
    )
    dataset = schemas.DatasetSummary(
        id="venue-guide",
        name="場域導覽",
        document_count=2,
        chunk_count=10,
        embedding_model="bge-m3",
        embedding_dim=1024,
        needs_reindex=False,
    )
    datasets = schemas.KnowledgeDatasets(datasets=(dataset,))
    doc = schemas.DocumentSummary(
        id="doc-01",
        dataset_id="venue-guide",
        name="guide.pdf",
        status="ready",
        chunk_count=5,
        size_bytes=2048,
    )
    docs = schemas.KnowledgeDocuments(
        dataset_id="venue-guide",
        documents=(doc,),
        total=1,
        page=1,
        page_size=100,
        has_more=False,
    )
    reindex = schemas.ReindexResult(
        dataset=dataset, indexed_documents=2, failed_documents=0, chunk_count=10
    )
    retrieval = schemas.Retrieval(
        status="matched",
        sources=(
            schemas.RetrievedChunk(
                content="開放時間 09:00",
                document_name="guide.pdf",
                document_id="doc-01",
                dataset_id="venue-guide",
            ),
        ),
    )

    assert status.ready is True
    assert datasets.datasets[0].id == "venue-guide"
    assert docs.documents[0].name == "guide.pdf"
    assert reindex.chunk_count == 10
    assert retrieval.sources[0].dataset_id == "venue-guide"
    assert schemas.CreateDatasetRequest(name="場域導覽").name == "場域導覽"
    assert schemas.DeleteDatasetRequest(dataset_id="venue-guide").dataset_id == "venue-guide"
    assert schemas.ReindexDatasetRequest(dataset_id="venue-guide").dataset_id == "venue-guide"
    assert schemas.DocumentsQuery(dataset_id="venue-guide").page == 1
    assert (
        schemas.UploadDocumentRequest(
            dataset_id="venue-guide", filename="a.txt", content_b64="YQ=="
        ).filename
        == "a.txt"
    )
    assert (
        schemas.DeleteDocumentRequest(dataset_id="venue-guide", document_id="doc-01").document_id
        == "doc-01"
    )
    assert (
        schemas.RetrievalRequest(question="何時開放？", dataset_ids=("venue-guide",)).document_ids
        == ()
    )

    with pytest.raises(ValidationError):
        schemas.KnowledgeStatus(configured=True, unknown_field="nope")
    with pytest.raises(ValidationError):
        schemas.CreateDatasetRequest(name="")


def test_load_and_save_embedding_section_migrates_legacy_and_preserves_avatars(tmp_path):
    settings_path = tmp_path / "knowledge_settings.yaml"
    legacy_path = tmp_path / "ragflow_settings.yaml"
    legacy_path.write_text(
        yaml.safe_dump(
            {
                "avatars": {
                    "guide": {
                        "enabled": True,
                        "dataset_ids": ["old-uuid"],
                        "strict_grounding": False,
                        "refusal_message": "自訂拒答",
                    }
                }
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    assert settings.load_embedding_section(settings_path=settings_path) == {}
    saved = settings.save_embedding_section(
        model_id="local-custom",
        dim=768,
        pooling="mean",
        context_size=2048,
        is_local=True,
        settings_path=settings_path,
    )
    assert saved["model_id"] == "local-custom"
    assert saved["local_models"]["local-custom"] == {
        "dim": 768,
        "pooling": "mean",
        "context_size": 2048,
    }

    loaded = settings.load_embedding_section(settings_path=settings_path)
    assert loaded == saved

    doc = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
    assert doc["avatars"]["guide"] == {
        "enabled": False,
        "dataset_ids": [],
        "document_ids": [],
        "strict_grounding": False,
        "refusal_message": "自訂拒答",
    }


def test_archive_to_deleted_moves_copies_and_disambiguates_collisions(tmp_path):
    deleted_root = tmp_path / ".deleted"
    src_file = tmp_path / "sample.txt"
    src_file.write_text("hello", encoding="utf-8")

    copied = knowledge_config.archive_to_deleted(
        src_file, deleted_root, item_id="doc1", name="sample.txt", copy=True
    )
    assert copied.is_file()
    assert src_file.is_file()
    assert copied.parent == deleted_root
    assert copied.name.endswith("-doc1-sample.txt")

    copied_again = knowledge_config.archive_to_deleted(
        src_file, deleted_root, item_id="doc1", name="sample.txt", copy=True
    )
    assert copied_again.is_file()
    assert copied_again != copied

    moved = knowledge_config.archive_to_deleted(src_file, deleted_root)
    assert moved.is_file()
    assert not src_file.exists()
    assert moved.name.endswith("-sample.txt")
