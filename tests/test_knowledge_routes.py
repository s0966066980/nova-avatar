# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""HTTP route, auth, and lifecycle tests for local /api/knowledge/* endpoints."""
from __future__ import annotations

import asyncio
import base64
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from src.config.schema import Config
from src.knowledge import settings as knowledge_settings
from src.knowledge.config import KnowledgeError
from src.knowledge.schemas import (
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
from src.server.server import create_app
from src.server.state import state


def _mock_service():
    service = Mock()
    service.status.return_value = KnowledgeStatus(
        configured=True,
        ready=True,
        embedding_model="bge-m3",
        embedding_dim=1024,
        embedding_pooling="cls",
        embedding_url="http://127.0.0.1:11437/v1",
        storage_path="data/knowledge",
    )
    dataset = DatasetSummary(
        id="kb_alpha",
        name="Alpha KB",
        document_count=1,
        chunk_count=3,
        embedding_model="bge-m3",
        embedding_dim=1024,
        needs_reindex=False,
        created_at="2026-12-01T00:00:00Z",
    )
    doc = DocumentSummary(
        id="doc_1",
        dataset_id="kb_alpha",
        name="guide.txt",
        status="ready",
        chunk_count=3,
        size_bytes=12,
        created_at="2026-12-01T00:00:00Z",
    )
    service.list_datasets = AsyncMock(return_value=KnowledgeDatasets(datasets=(dataset,)))
    service.create_dataset = AsyncMock(return_value=dataset)
    service.update_dataset = AsyncMock(return_value=dataset.model_copy(update={"name": "Renamed KB"}))
    service.delete_dataset = AsyncMock(return_value=Outcome(done=True))
    service.reindex_dataset = AsyncMock(
        return_value=ReindexResult(
            dataset=dataset,
            indexed_documents=1,
            failed_documents=0,
            chunk_count=3,
        )
    )
    service.reindex_all = AsyncMock(
        return_value=ReindexAllResult(
            reindexed_datasets=1,
            indexed_documents=1,
            failed_documents=0,
            chunk_count=3,
            datasets=(dataset,),
        )
    )
    service.list_documents = AsyncMock(
        return_value=KnowledgeDocuments(
            dataset_id="kb_alpha",
            documents=(doc,),
            total=1,
            page=1,
            page_size=100,
            has_more=False,
        )
    )
    service.upload_document = AsyncMock(return_value=doc)
    service.create_text_document = AsyncMock(return_value=doc.model_copy(update={"name": "faq.md"}))
    service.get_document_content = AsyncMock(
        return_value=DocumentContent(
            dataset_id="kb_alpha",
            document_id="doc_1",
            name="guide.txt",
            content="園區開放時間為上午九點。",
            editable=True,
        )
    )
    service.update_document = AsyncMock(return_value=doc.model_copy(update={"name": "guide_v2.txt"}))
    service.get_document_chunks = AsyncMock(
        return_value=DocumentChunks(
            dataset_id="kb_alpha",
            document_id="doc_1",
            name="guide.txt",
            chunks=(
                DocumentChunk(index=0, content="園區開放時間為上午九點。", char_count=12),
            ),
        )
    )
    service.delete_document = AsyncMock(return_value=Outcome(done=True))
    model_info = EmbeddingModelInfo(
        id="bge-m3",
        name="BGE-M3",
        filename="bge-m3-f16.gguf",
        dim=1024,
        pooling="cls",
        downloaded=True,
        active=True,
        download_status="ready",
    )
    models_resp = EmbeddingModelsResponse(
        active_model_id="bge-m3",
        embedding_url="http://127.0.0.1:11437/v1",
        embedding_owned=True,
        embedding_pid=12345,
        ready=True,
        models=(model_info,),
    )
    service.list_embedding_models = AsyncMock(return_value=models_resp)
    service.download_embedding_model = AsyncMock(
        return_value=model_info.model_copy(
            update={"id": "nomic-embed-text-v1.5", "download_status": "downloading", "active": False}
        )
    )
    service.activate_embedding_model = AsyncMock(return_value=models_resp)
    service.delete_embedding_weight = AsyncMock(return_value=Outcome(done=True))
    service.ensure_embedding_server = Mock()
    service.close = Mock()
    service.retrieve = AsyncMock(
        return_value=Retrieval(
            status="matched",
            sources=(
                RetrievedChunk(
                    content="園區開放時間為上午九點。",
                    document_name="guide.txt",
                    document_id="doc_1",
                    dataset_id="kb_alpha",
                ),
            ),
        )
    )
    return service


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    from src.config import overrides

    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime_overrides.yaml")
    monkeypatch.setattr(knowledge_settings, "SETTINGS_FILE", tmp_path / "knowledge_settings.yaml")
    monkeypatch.setattr(knowledge_settings, "LEGACY_SETTINGS_FILE", tmp_path / "ragflow_settings.yaml")
    config = Config()
    for name, value in dict(
        config=config,
        server_ready=True,
        model_ready=True,
        model=object(),
        avatar=object(),
        switching=False,
        reply_prewarm_ready=True,
        avatar_streams={},
        voice_sessions={},
        session_roles={},
        pcs=set(),
        session_cleanups={},
        session_clients={},
    ).items():
        monkeypatch.setattr(state, name, value, raising=False)
    monkeypatch.delenv("NOVA_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("NOVA_ADMIN_SESSION_SECRET", raising=False)
    return tmp_path


@pytest.mark.anyio
async def test_knowledge_status_and_settings_routes(isolated_env):
    service = _mock_service()
    with patch("src.server.routes.knowledge.get_knowledge_service", return_value=service):
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            service.ensure_embedding_server.assert_not_called()

            resp = await client.get("/api/knowledge/status")
            assert resp.status == 200
            body = await resp.json()
            assert body["code"] == 0
            assert body["data"]["configured"] is True
            assert body["data"]["ready"] is True
            assert body["data"]["embedding_model"] == "bge-m3"
            assert body["data"]["embedding_dim"] == 1024

            resp = await client.get("/api/knowledge/settings?avatar_id=alpha")
            assert resp.status == 200
            body = await resp.json()
            assert body["data"] == {
                "avatar_id": "alpha",
                "enabled": False,
                "dataset_ids": [],
                "document_ids": [],
                "strict_grounding": True,
                "refusal_message": knowledge_settings.DEFAULT_REFUSAL_MESSAGE,
                "configured": True,
                "ready": True,
                "embedding_model": "bge-m3",
                "embedding_dim": 1024,
            }

            bad = await client.get("/api/knowledge/settings?avatar_id=../bad")
            assert bad.status == 400

            put = await client.put(
                "/api/knowledge/settings",
                json={
                    "avatar_id": "alpha",
                    "enabled": True,
                    "dataset_ids": ["kb_alpha"],
                    "document_ids": ["doc_1"],
                    "strict_grounding": False,
                    "refusal_message": "找不到相關文件，請洽客服。",
                },
            )
            assert put.status == 200
            assert (await put.json())["data"] == {
                "avatar_id": "alpha",
                "enabled": True,
                "dataset_ids": ["kb_alpha"],
                "document_ids": ["doc_1"],
                "strict_grounding": False,
                "refusal_message": "找不到相關文件，請洽客服。",
            }

            after = await client.get("/api/knowledge/settings?avatar_id=alpha")
            after_data = (await after.json())["data"]
            assert after_data["enabled"] is True
            assert after_data["dataset_ids"] == ["kb_alpha"]
            assert after_data["document_ids"] == ["doc_1"]
            assert after_data["strict_grounding"] is False
            assert after_data["refusal_message"] == "找不到相關文件，請洽客服。"

            # Invalid settings payloads
            for bad_put in (
                {"avatar_id": "../bad", "enabled": False, "dataset_ids": []},
                {"avatar_id": "alpha", "enabled": True, "dataset_ids": []},
                {"avatar_id": "alpha", "enabled": False, "dataset_ids": [], "strict_grounding": "yes"},
                {"avatar_id": "alpha", "enabled": False, "dataset_ids": [], "refusal_message": "x" * 301},
            ):
                bad_resp = await client.put("/api/knowledge/settings", json=bad_put)
                assert bad_resp.status == 400, bad_put


@pytest.mark.anyio
async def test_dataset_crud_reindex_and_reference_guard(isolated_env):
    service = _mock_service()
    with patch("src.server.routes.knowledge.get_knowledge_service", return_value=service):
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            resp = await client.get("/api/knowledge/datasets")
            assert resp.status == 200
            body = await resp.json()
            assert body["data"]["status"] == "ready"
            assert body["data"]["datasets"][0]["id"] == "kb_alpha"

            created = await client.post("/api/knowledge/datasets", json={"name": "  Alpha KB  "})
            assert created.status == 200
            assert (await created.json())["data"]["id"] == "kb_alpha"
            service.create_dataset.assert_awaited_once_with(CreateDatasetRequest(name="Alpha KB"))

            assert (await client.post("/api/knowledge/datasets", json={"name": "   "})).status == 400

            renamed = await client.patch(
                "/api/knowledge/datasets/kb_alpha",
                json={"name": "  Renamed KB  "},
            )
            assert renamed.status == 200
            assert (await renamed.json())["data"]["name"] == "Renamed KB"
            service.update_dataset.assert_awaited_once_with(
                UpdateDatasetRequest(dataset_id="kb_alpha", name="Renamed KB")
            )

            assert (
                await client.patch("/api/knowledge/datasets/bad..id", json={"name": "Valid"})
            ).status == 400
            assert (
                await client.patch("/api/knowledge/datasets/kb_alpha", json={"name": " "})
            ).status == 400

            reindexed = await client.post("/api/knowledge/datasets/kb_alpha/reindex")
            assert reindexed.status == 200
            assert (await reindexed.json())["data"]["indexed_documents"] == 1
            service.reindex_dataset.assert_awaited_once_with(
                ReindexDatasetRequest(dataset_id="kb_alpha")
            )

            reindexed_all = await client.post("/api/knowledge/reindex-all")
            assert reindexed_all.status == 200
            reindexed_all_body = await reindexed_all.json()
            assert reindexed_all_body["data"]["reindexed_datasets"] == 1
            assert reindexed_all_body["data"]["chunk_count"] == 3
            service.reindex_all.assert_awaited_once_with()

            # Dataset referenced by avatar in knowledge_settings.yaml -> 409
            knowledge_settings.save_avatar_settings("alpha", enabled=True, dataset_ids=["kb_alpha"])
            in_use = await client.delete("/api/knowledge/datasets/kb_alpha")
            assert in_use.status == 409
            assert "alpha" in (await in_use.json())["msg"]
            service.delete_dataset.assert_not_awaited()

            # Unreferenced dataset -> 200
            knowledge_settings.save_avatar_settings("alpha", enabled=False, dataset_ids=[])
            deleted = await client.delete("/api/knowledge/datasets/kb_alpha")
            assert deleted.status == 200
            assert (await deleted.json())["data"] == {"deleted": True}
            service.delete_dataset.assert_awaited_once_with(
                DeleteDatasetRequest(dataset_id="kb_alpha")
            )

            service.delete_dataset.return_value = Outcome(done=False)
            assert (await client.delete("/api/knowledge/datasets/kb_missing")).status == 404
            assert (await client.delete("/api/knowledge/datasets/bad..id")).status == 400

            service.list_datasets.side_effect = KnowledgeError("embedding down")
            unavailable = await client.get("/api/knowledge/datasets")
            assert unavailable.status == 503
            assert (await unavailable.json())["data"]["status"] == "unavailable"


@pytest.mark.anyio
async def test_document_list_upload_notes_content_update_chunks_and_delete(isolated_env):
    service = _mock_service()
    raw_bytes = "測試文件內容".encode("utf-8")
    expected_b64 = base64.b64encode(raw_bytes).decode("ascii")

    with patch("src.server.routes.knowledge.get_knowledge_service", return_value=service):
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            listed = await client.get("/api/knowledge/datasets/kb_alpha/documents?page=2")
            assert listed.status == 200
            assert (await listed.json())["data"]["dataset_id"] == "kb_alpha"
            service.list_documents.assert_awaited_once_with(
                DocumentsQuery(dataset_id="kb_alpha", page=2)
            )

            assert (
                await client.get("/api/knowledge/datasets/kb_alpha/documents?page=0")
            ).status == 400

            # Multipart upload
            form = aiohttp.FormData()
            form.add_field("file", raw_bytes, filename="guide.txt", content_type="text/plain")
            uploaded = await client.post("/api/knowledge/datasets/kb_alpha/documents", data=form)
            assert uploaded.status == 200
            assert (await uploaded.json())["data"]["id"] == "doc_1"
            service.upload_document.assert_awaited_with(
                UploadDocumentRequest(
                    dataset_id="kb_alpha", filename="guide.txt", content_b64=expected_b64
                )
            )

            # JSON upload (.md, .pdf, .docx)
            for ext in (".md", ".pdf", ".docx"):
                service.upload_document.reset_mock()
                resp = await client.post(
                    "/api/knowledge/datasets/kb_alpha/documents",
                    json={"filename": f"file{ext}", "content_b64": expected_b64},
                )
                assert resp.status == 200
                service.upload_document.assert_awaited_once_with(
                    UploadDocumentRequest(
                        dataset_id="kb_alpha", filename=f"file{ext}", content_b64=expected_b64
                    )
                )

            # Create note
            created_note = await client.post(
                "/api/knowledge/datasets/kb_alpha/notes",
                json={"name": "  faq.md  ", "content": "# 常見問題\n開放時間 09:00"},
            )
            assert created_note.status == 200
            assert (await created_note.json())["data"]["name"] == "faq.md"
            service.create_text_document.assert_awaited_once_with(
                CreateTextDocumentRequest(
                    dataset_id="kb_alpha",
                    name="faq.md",
                    content="# 常見問題\n開放時間 09:00",
                )
            )

            for bad_body in (
                {"name": "   ", "content": "hi"},
                {"name": "a" * 256, "content": "hi"},
                {"name": "../escape.md", "content": "hi"},
                {"name": "ok.md", "content": 123},
                {"name": "ok.md", "content": "x" * (5 * 1024 * 1024 + 1)},
            ):
                assert (
                    await client.post("/api/knowledge/datasets/kb_alpha/notes", json=bad_body)
                ).status == 400

            # Read document content
            content_resp = await client.get(
                "/api/knowledge/datasets/kb_alpha/documents/doc_1/content"
            )
            assert content_resp.status == 200
            content_body = await content_resp.json()
            assert content_body["data"]["content"] == "園區開放時間為上午九點。"
            assert content_body["data"]["editable"] is True
            service.get_document_content.assert_awaited_once_with(
                DocumentContentQuery(dataset_id="kb_alpha", document_id="doc_1")
            )
            assert (
                await client.get("/api/knowledge/datasets/kb_alpha/documents/bad..id/content")
            ).status == 400

            # Update document via JSON (rename + edit content)
            upd_json = await client.put(
                "/api/knowledge/datasets/kb_alpha/documents/doc_1",
                json={"name": "guide_v2.txt", "content": "新內容"},
            )
            assert upd_json.status == 200
            assert (await upd_json.json())["data"]["name"] == "guide_v2.txt"
            service.update_document.assert_awaited_with(
                UpdateDocumentRequest(
                    dataset_id="kb_alpha",
                    document_id="doc_1",
                    name="guide_v2.txt",
                    content="新內容",
                )
            )

            # Update document via multipart (name + file)
            upd_form = aiohttp.FormData()
            upd_form.add_field("name", "新檔名.pdf")
            upd_form.add_field("file", raw_bytes, filename="manual.pdf", content_type="application/pdf")
            upd_mp = await client.put(
                "/api/knowledge/datasets/kb_alpha/documents/doc_1",
                data=upd_form,
            )
            assert upd_mp.status == 200
            service.update_document.assert_awaited_with(
                UpdateDocumentRequest(
                    dataset_id="kb_alpha",
                    document_id="doc_1",
                    name="新檔名.pdf",
                    filename="manual.pdf",
                    content_b64=expected_b64,
                )
            )

            for bad_update in (
                {},
                {"filename": "manual.pdf"},
                {"content_b64": expected_b64},
                {"content": "text", "filename": "a.txt", "content_b64": expected_b64},
                {"filename": "bad.exe", "content_b64": expected_b64},
                {"name": "../bad.txt"},
            ):
                assert (
                    await client.put(
                        "/api/knowledge/datasets/kb_alpha/documents/doc_1",
                        json=bad_update,
                    )
                ).status == 400

            # Read document chunks
            chunks_resp = await client.get(
                "/api/knowledge/datasets/kb_alpha/documents/doc_1/chunks"
            )
            assert chunks_resp.status == 200
            chunks_body = await chunks_resp.json()
            assert len(chunks_body["data"]["chunks"]) == 1
            assert chunks_body["data"]["chunks"][0]["char_count"] == 12
            service.get_document_chunks.assert_awaited_once_with(
                DocumentChunksQuery(dataset_id="kb_alpha", document_id="doc_1")
            )

            service.get_document_chunks.side_effect = KnowledgeError("qdrant unavailable")
            assert (
                await client.get("/api/knowledge/datasets/kb_alpha/documents/doc_1/chunks")
            ).status == 503

            # Referenced document -> 409
            knowledge_settings.save_avatar_settings(
                "alpha",
                enabled=True,
                dataset_ids=["kb_alpha"],
                document_ids=["doc_1"],
            )
            in_use_doc = await client.delete("/api/knowledge/datasets/kb_alpha/documents/doc_1")
            assert in_use_doc.status == 409
            assert "alpha" in (await in_use_doc.json())["msg"]
            service.delete_document.assert_not_awaited()

            # Delete document
            knowledge_settings.save_avatar_settings("alpha", enabled=False, dataset_ids=[])
            deleted = await client.delete("/api/knowledge/datasets/kb_alpha/documents/doc_1")
            assert deleted.status == 200
            assert (await deleted.json())["data"] == {"deleted": True}
            service.delete_document.assert_awaited_once_with(
                DeleteDocumentRequest(dataset_id="kb_alpha", document_id="doc_1")
            )

            service.delete_document.return_value = Outcome(done=False)
            assert (
                await client.delete("/api/knowledge/datasets/kb_alpha/documents/doc_missing")
            ).status == 404


@pytest.mark.anyio
async def test_document_upload_rejects_bad_extension_traversal_and_oversized(isolated_env):
    service = _mock_service()
    small_b64 = base64.b64encode(b"hello").decode("ascii")

    with patch("src.server.routes.knowledge.get_knowledge_service", return_value=service):
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            for bad_name in ("script.py", "malware.exe", "README", "../escape.txt", "dir/doc.txt", "dir\\doc.txt", ".."):
                resp = await client.post(
                    "/api/knowledge/datasets/kb_alpha/documents",
                    json={"filename": bad_name, "content_b64": small_b64},
                )
                assert resp.status == 400, bad_name

            assert (
                await client.post(
                    "/api/knowledge/datasets/kb_alpha/documents",
                    json={"filename": "ok.txt", "content_b64": "!!!not-base64!!!"},
                )
            ).status == 400

            oversized = b"x" * (20 * 1024 * 1024 + 1)
            form = aiohttp.FormData()
            form.add_field("file", oversized, filename="huge.txt", content_type="text/plain")
            assert (
                await client.post("/api/knowledge/datasets/kb_alpha/documents", data=form)
            ).status == 400

            assert (
                await client.post(
                    "/api/knowledge/datasets/kb_alpha/documents",
                    json={
                        "filename": "huge.txt",
                        "content_b64": base64.b64encode(oversized).decode("ascii"),
                    },
                )
            ).status == 400

            service.upload_document.assert_not_awaited()


@pytest.mark.anyio
async def test_knowledge_retrieval_test_and_embedding_models_routes(isolated_env):
    service = _mock_service()
    with patch("src.server.routes.knowledge.get_knowledge_service", return_value=service):
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            # Direct workbench test (dataset_ids + optional document_ids)
            direct = await client.post(
                "/api/knowledge/test",
                json={"question": "營業時間", "dataset_ids": ["kb_alpha", "kb_beta"]},
            )
            assert direct.status == 200
            assert (await direct.json())["data"]["status"] == "matched"
            service.retrieve.assert_awaited_with(
                RetrievalRequest(question="營業時間", dataset_ids=("kb_alpha", "kb_beta"), document_ids=())
            )

            direct_docs = await client.post(
                "/api/knowledge/test",
                json={"question": "票價", "dataset_ids": ["kb_alpha"], "document_ids": ["doc_1"]},
            )
            assert direct_docs.status == 200
            service.retrieve.assert_awaited_with(
                RetrievalRequest(question="票價", dataset_ids=("kb_alpha",), document_ids=("doc_1",))
            )

            # Avatar-scoped test
            knowledge_settings.save_avatar_settings(
                "alpha", enabled=True, dataset_ids=["kb_alpha"], document_ids=["doc_1"]
            )
            avatar_resp = await client.post(
                "/api/knowledge/test",
                json={"avatar_id": "alpha", "question": "開放時間"},
            )
            assert avatar_resp.status == 200
            service.retrieve.assert_awaited_with(
                RetrievalRequest(question="開放時間", dataset_ids=("kb_alpha",), document_ids=("doc_1",))
            )

            for bad_test in (
                {"question": "   ", "dataset_ids": ["kb_alpha"]},
                {"question": "問題", "dataset_ids": []},
                {"question": "問題", "dataset_ids": ["../bad"]},
                {"question": "問題", "dataset_ids": ["kb_alpha", "kb_alpha"]},
                {"question": "問題", "dataset_ids": ["kb_alpha"], "document_ids": ["bad..doc"]},
                {"question": "問題", "dataset_ids": ["kb_alpha"], "document_ids": ["doc_1", "doc_1"]},
                {"avatar_id": "beta", "question": "尚未選庫"},
            ):
                assert (await client.post("/api/knowledge/test", json=bad_test)).status == 400, bad_test

            service.retrieve.side_effect = KnowledgeError("qdrant unavailable")
            down = await client.post(
                "/api/knowledge/test", json={"avatar_id": "alpha", "question": "開放時間"}
            )
            assert down.status == 503
            assert (await down.json())["data"]["status"] == "unavailable"

            # Models catalog
            listed = await client.get("/api/knowledge/models")
            assert listed.status == 200
            listed_body = await listed.json()
            assert listed_body["data"]["active_model_id"] == "bge-m3"
            assert listed_body["data"]["models"][0]["id"] == "bge-m3"
            service.list_embedding_models.assert_awaited_once_with()

            # Download model
            dl = await client.post(
                "/api/knowledge/models/download",
                json={"model_id": "nomic-embed-text-v1.5"},
            )
            assert dl.status == 200
            assert (await dl.json())["data"]["download_status"] == "downloading"
            service.download_embedding_model.assert_awaited_once_with(
                DownloadEmbeddingModelRequest(model_id="nomic-embed-text-v1.5")
            )
            assert (
                await client.post("/api/knowledge/models/download", json={"model_id": "../evil.gguf"})
            ).status == 400

            # Activate model
            act = await client.post(
                "/api/knowledge/models/activate",
                json={"model_id": "bge-m3", "dim": 1024, "pooling": "cls"},
            )
            assert act.status == 200
            service.activate_embedding_model.assert_awaited_with(
                ActivateEmbeddingModelRequest(model_id="bge-m3", dim=1024, pooling="cls")
            )

            act_min = await client.post(
                "/api/knowledge/models/activate",
                json={"model_id": "bge-m3"},
            )
            assert act_min.status == 200
            service.activate_embedding_model.assert_awaited_with(
                ActivateEmbeddingModelRequest(model_id="bge-m3")
            )

            for bad_act in (
                {"model_id": "bad..id"},
                {"model_id": "bge-m3", "pooling": "invalid"},
                {"model_id": "bge-m3", "dim": 32},
                {"model_id": "bge-m3", "dim": 9000},
                {"model_id": "bge-m3", "dim": True},
                {"model_id": "bge-m3", "dim": "1024"},
            ):
                assert (await client.post("/api/knowledge/models/activate", json=bad_act)).status == 400

            # Delete weight
            deleted = await client.delete("/api/knowledge/models/nomic-embed-text-v1.5")
            assert deleted.status == 200
            assert (await deleted.json())["data"] == {"deleted": True}
            service.delete_embedding_weight.assert_awaited_once_with(
                DeleteEmbeddingWeightRequest(model_id="nomic-embed-text-v1.5")
            )

            assert (await client.delete("/api/knowledge/models/bad..id")).status == 400

            service.delete_embedding_weight.return_value = Outcome(done=False)
            assert (await client.delete("/api/knowledge/models/missing-model")).status == 404

            service.delete_embedding_weight.side_effect = KnowledgeError(
                "無法刪除目前啟用中的嵌入模型", status_code=409
            )
            assert (await client.delete("/api/knowledge/models/bge-m3")).status == 409

            service.delete_embedding_weight.side_effect = KnowledgeError("disk io failure")
            assert (await client.delete("/api/knowledge/models/bge-m3")).status == 503


@pytest.mark.anyio
async def test_knowledge_routes_require_admin_auth_when_enabled(isolated_env, monkeypatch):
    monkeypatch.setenv("NOVA_ADMIN_PASSWORD", "pin-2026")
    service = _mock_service()
    with patch("src.server.routes.knowledge.get_knowledge_service", return_value=service):
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            for method, path, body in (
                ("GET", "/api/knowledge/status", None),
                ("GET", "/api/knowledge/settings?avatar_id=alpha", None),
                ("PUT", "/api/knowledge/settings", {"avatar_id": "alpha", "enabled": False, "dataset_ids": []}),
                ("GET", "/api/knowledge/datasets", None),
                ("POST", "/api/knowledge/datasets", {"name": "KB"}),
                ("PATCH", "/api/knowledge/datasets/kb_alpha", {"name": "KB2"}),
                ("DELETE", "/api/knowledge/datasets/kb_alpha", None),
                ("POST", "/api/knowledge/datasets/kb_alpha/reindex", {}),
                ("POST", "/api/knowledge/reindex-all", {}),
                ("GET", "/api/knowledge/datasets/kb_alpha/documents", None),
                ("POST", "/api/knowledge/datasets/kb_alpha/documents", {"filename": "a.txt", "content_b64": ""}),
                ("POST", "/api/knowledge/datasets/kb_alpha/notes", {"name": "a.md", "content": "x"}),
                ("GET", "/api/knowledge/datasets/kb_alpha/documents/doc_1/content", None),
                ("PUT", "/api/knowledge/datasets/kb_alpha/documents/doc_1", {"name": "b.txt"}),
                ("GET", "/api/knowledge/datasets/kb_alpha/documents/doc_1/chunks", None),
                ("DELETE", "/api/knowledge/datasets/kb_alpha/documents/doc_1", None),
                ("POST", "/api/knowledge/test", {"question": "hi", "dataset_ids": ["kb_alpha"]}),
                ("GET", "/api/knowledge/models", None),
                ("POST", "/api/knowledge/models/download", {"model_id": "bge-m3"}),
                ("POST", "/api/knowledge/models/activate", {"model_id": "bge-m3"}),
                ("DELETE", "/api/knowledge/models/bge-m3", None),
            ):
                resp = (
                    await client.request(method, path, json=body)
                    if body is not None
                    else await client.request(method, path)
                )
                assert resp.status == 401, f"{method} {path} returned {resp.status}"


@pytest.mark.anyio
async def test_knowledge_routes_run_blocking_work_off_the_event_loop(isolated_env):
    from src.server.routes import knowledge as knowledge_routes

    status_value = KnowledgeStatus(
        configured=True,
        ready=True,
        embedding_model="bge-m3",
        embedding_dim=1024,
        embedding_url="http://127.0.0.1:11437/v1",
        storage_path="data/knowledge",
    )

    class _Blocker:
        def __init__(self, result):
            self.entered = threading.Event()
            self.release = threading.Event()
            self.result = result

        def __call__(self, *_args, **_kwargs):
            self.entered.set()
            self.release.wait(2.0)
            return self.result

    async def assert_non_blocking(client, blocker, coro):
        pending = asyncio.ensure_future(coro)
        for _ in range(200):
            if blocker.entered.is_set():
                break
            await asyncio.sleep(0.01)
        assert blocker.entered.is_set()
        health = await asyncio.wait_for(client.get("/health"), 2.0)
        assert health.status == 200
        blocker.release.set()
        return await pending

    service = _mock_service()
    with patch("src.server.routes.knowledge.get_knowledge_service", return_value=service):
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            b_status = _Blocker(status_value)
            service.status = b_status
            assert (await assert_non_blocking(client, b_status, client.get("/api/knowledge/status"))).status == 200

            b_save = _Blocker({"enabled": True, "dataset_ids": ["kb_alpha"], "document_ids": [], "strict_grounding": True, "refusal_message": "r"})
            with patch.object(knowledge_routes, "save_avatar_settings", b_save):
                resp = await assert_non_blocking(
                    client,
                    b_save,
                    client.put(
                        "/api/knowledge/settings",
                        json={"avatar_id": "alpha", "enabled": True, "dataset_ids": ["kb_alpha"]},
                    ),
                )
                assert resp.status == 200


@pytest.mark.anyio
async def test_app_shutdown_closes_knowledge_service(isolated_env):
    with patch("src.server.server.close_knowledge_service") as close_mock:
        app = create_app()
        async with TestClient(TestServer(app)):
            pass
    close_mock.assert_called_once_with()


@pytest.mark.anyio
async def test_knowledge_status_ensure_and_put_settings_lazy_warm(isolated_env):
    service = _mock_service()
    ready_state = {"ready": False}
    warm_entered = threading.Event()
    warm_release = threading.Event()

    def dynamic_status():
        return KnowledgeStatus(
            configured=True,
            ready=ready_state["ready"],
            embedding_model="bge-m3",
            embedding_dim=1024,
            embedding_pooling="cls",
            embedding_url="http://127.0.0.1:11437/v1",
            storage_path="data/knowledge",
        )

    def ensure_server():
        warm_entered.set()
        warm_release.wait(timeout=2.0)
        ready_state["ready"] = True

    service.status = Mock(side_effect=dynamic_status)
    service.ensure_embedding_server = Mock(side_effect=ensure_server)

    with patch("src.server.routes.knowledge.get_knowledge_service", return_value=service):
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            # 1. Plain status check stays passive
            plain = await client.get("/api/knowledge/status")
            assert plain.status == 200
            assert (await plain.json())["data"]["ready"] is False
            service.ensure_embedding_server.assert_not_called()

            # 2. ?ensure=1 warms embedding server before returning updated status
            warm_release.set()
            ensured = await client.get("/api/knowledge/status?ensure=1")
            assert ensured.status == 200
            assert (await ensured.json())["data"]["ready"] is True
            assert service.ensure_embedding_server.call_count == 1

            # 3. PUT disabled does NOT warm
            service.ensure_embedding_server.reset_mock()
            disabled_put = await client.put(
                "/api/knowledge/settings",
                json={"avatar_id": "alpha", "enabled": False, "dataset_ids": ["kb_alpha"]},
            )
            assert disabled_put.status == 200
            await asyncio.sleep(0.05)
            service.ensure_embedding_server.assert_not_called()

            # 4. PUT enabled with datasets warms non-blockingly in background & tolerates errors
            warm_entered.clear()
            warm_release.clear()

            def failing_slow_warm():
                warm_entered.set()
                warm_release.wait(timeout=2.0)
                raise RuntimeError("warm failed")

            service.ensure_embedding_server = Mock(side_effect=failing_slow_warm)
            enabled_put = await asyncio.wait_for(
                client.put(
                    "/api/knowledge/settings",
                    json={"avatar_id": "alpha", "enabled": True, "dataset_ids": ["kb_alpha"]},
                ),
                timeout=1.0,
            )
            assert enabled_put.status == 200
            for _ in range(100):
                if warm_entered.is_set():
                    break
                await asyncio.sleep(0.01)
            assert warm_entered.is_set()
            warm_release.set()
            await asyncio.sleep(0.05)
