# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""HTTP routes and retrieval stage behavior for local knowledge management."""
from __future__ import annotations

import asyncio
import base64
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
import pytest

from nova_contracts.common import ServiceError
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
from nova_core.profiles import knowledge_scope
from nova_core.server.answer_stages.context import AnswerInputs, StageContext
from nova_core.server.answer_stages.retrieval import retrieval_stage
from nova_core.server.state import state
from access_helpers import access_client

pytestmark = pytest.mark.llm


def _mock_llm():
    llm = Mock()
    llm.knowledge_status.return_value = KnowledgeStatus(
        configured=True,
        ready=True,
        embedding_model="bge-m3",
        embedding_dim=1024,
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
        created_at="2026-11-30T00:00:00Z",
    )
    doc = DocumentSummary(
        id="doc_1",
        dataset_id="kb_alpha",
        name="guide.txt",
        status="ready",
        chunk_count=3,
        size_bytes=12,
        created_at="2026-11-30T00:00:00Z",
    )
    llm.list_datasets = AsyncMock(return_value=KnowledgeDatasets(datasets=(dataset,)))
    llm.create_dataset = AsyncMock(return_value=dataset)
    llm.update_dataset = AsyncMock(return_value=dataset.model_copy(update={"name": "Renamed KB"}))
    llm.delete_dataset = AsyncMock(return_value=Outcome(done=True))
    llm.reindex_dataset = AsyncMock(
        return_value=ReindexResult(
            dataset=dataset,
            indexed_documents=1,
            failed_documents=0,
            chunk_count=3,
        )
    )
    llm.reindex_all = AsyncMock(
        return_value=ReindexAllResult(
            reindexed_datasets=1,
            indexed_documents=1,
            failed_documents=0,
            chunk_count=3,
            datasets=(dataset,),
        )
    )
    llm.list_documents = AsyncMock(
        return_value=KnowledgeDocuments(
            dataset_id="kb_alpha",
            documents=(doc,),
            total=1,
            page=1,
            page_size=100,
            has_more=False,
        )
    )
    llm.upload_document = AsyncMock(return_value=doc)
    llm.create_text_document = AsyncMock(return_value=doc.model_copy(update={"name": "faq.md"}))
    llm.get_document_content = AsyncMock(
        return_value=DocumentContent(
            dataset_id="kb_alpha",
            document_id="doc_1",
            name="guide.txt",
            content="園區開放時間為上午九點。",
            editable=True,
        )
    )
    llm.update_document = AsyncMock(return_value=doc.model_copy(update={"name": "guide_v2.txt"}))
    llm.get_document_chunks = AsyncMock(
        return_value=DocumentChunks(
            dataset_id="kb_alpha",
            document_id="doc_1",
            name="guide.txt",
            chunks=(
                DocumentChunk(index=0, content="園區開放時間為上午九點。", char_count=12),
            ),
        )
    )
    llm.delete_document = AsyncMock(return_value=Outcome(done=True))
    model_info = EmbeddingModelInfo(
        id="bge-m3",
        name="BGE-M3",
        filename="bge-m3-q8_0.gguf",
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
    llm.list_embedding_models = AsyncMock(return_value=models_resp)
    llm.download_embedding_model = AsyncMock(
        return_value=model_info.model_copy(
            update={"id": "nomic-embed-text-v1.5", "download_status": "downloading", "active": False}
        )
    )
    llm.activate_embedding_model = AsyncMock(return_value=models_resp)
    llm.delete_embedding_weight = AsyncMock(return_value=Outcome(done=True))
    llm.ensure_embedding_server = Mock()
    llm.close_connections = AsyncMock()
    llm.stop_local_server = Mock()
    llm.retrieve = AsyncMock(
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
    return llm


@pytest.fixture
def isolated_settings(tmp_path):
    path = tmp_path / "knowledge_settings.yaml"
    with patch.object(knowledge_scope, "SETTINGS_FILE", path):
        yield path


def test_knowledge_status_and_settings_routes(isolated_settings):
    llm = _mock_llm()

    async def run():
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client() as client:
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
                    "configured": True,
                    "ready": True,
                    "embedding_model": "bge-m3",
                    "embedding_dim": 1024,
                }

                bad = await client.get("/api/knowledge/settings?avatar_id=../bad")
                assert bad.status == 400

                put = await client.put(
                    "/api/knowledge/settings",
                    json={"avatar_id": "alpha", "enabled": True, "dataset_ids": ["kb_alpha"]},
                )
                assert put.status == 200
                assert (await put.json())["data"] == {
                    "avatar_id": "alpha",
                    "enabled": True,
                    "dataset_ids": ["kb_alpha"],
                }

                after = await client.get("/api/knowledge/settings?avatar_id=alpha")
                assert (await after.json())["data"]["enabled"] is True
                assert (await after.json())["data"]["dataset_ids"] == ["kb_alpha"]

    asyncio.run(run())


def test_put_knowledge_settings_blocked_when_profiles_applied(isolated_settings):
    llm = _mock_llm()
    roles = SimpleNamespace(profiles_applied=True, enabled=False, close=AsyncMock())

    async def run():
        with patch.object(state, "llm", llm), patch.object(state, "roles", roles):
            async with access_client() as client:
                resp = await client.put(
                    "/api/knowledge/settings",
                    json={"avatar_id": "alpha", "enabled": True, "dataset_ids": ["kb_alpha"]},
                )
                assert resp.status == 409

    asyncio.run(run())


def test_dataset_crud_and_reindex_routes():
    llm = _mock_llm()

    async def run():
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client() as client:
                resp = await client.get("/api/knowledge/datasets")
                assert resp.status == 200
                body = await resp.json()
                assert body["data"]["status"] == "ready"
                assert body["data"]["datasets"][0]["id"] == "kb_alpha"

                created = await client.post("/api/knowledge/datasets", json={"name": "  Alpha KB  "})
                assert created.status == 200
                assert (await created.json())["data"]["id"] == "kb_alpha"
                llm.create_dataset.assert_awaited_once_with(CreateDatasetRequest(name="Alpha KB"))

                bad_name = await client.post("/api/knowledge/datasets", json={"name": "   "})
                assert bad_name.status == 400

                renamed = await client.patch(
                    "/api/knowledge/datasets/kb_alpha",
                    json={"name": "  Renamed KB  "},
                )
                assert renamed.status == 200
                assert (await renamed.json())["data"]["name"] == "Renamed KB"
                llm.update_dataset.assert_awaited_once_with(
                    UpdateDatasetRequest(dataset_id="kb_alpha", name="Renamed KB")
                )

                bad_rename_id = await client.patch(
                    "/api/knowledge/datasets/bad..id",
                    json={"name": "Valid Name"},
                )
                assert bad_rename_id.status == 400

                bad_rename_name = await client.patch(
                    "/api/knowledge/datasets/kb_alpha",
                    json={"name": " "},
                )
                assert bad_rename_name.status == 400

                reindexed = await client.post("/api/knowledge/datasets/kb_alpha/reindex")
                assert reindexed.status == 200
                assert (await reindexed.json())["data"]["indexed_documents"] == 1
                llm.reindex_dataset.assert_awaited_once_with(ReindexDatasetRequest(dataset_id="kb_alpha"))

                reindexed_all = await client.post("/api/knowledge/reindex-all")
                assert reindexed_all.status == 200
                reindexed_all_body = await reindexed_all.json()
                assert reindexed_all_body["data"]["reindexed_datasets"] == 1
                assert reindexed_all_body["data"]["chunk_count"] == 3
                llm.reindex_all.assert_awaited_once_with()

                deleted = await client.delete("/api/knowledge/datasets/kb_alpha")
                assert deleted.status == 200
                assert (await deleted.json())["data"] == {"deleted": True}
                llm.delete_dataset.assert_awaited_once_with(DeleteDatasetRequest(dataset_id="kb_alpha"))

                llm.delete_dataset.return_value = Outcome(done=False)
                missing = await client.delete("/api/knowledge/datasets/kb_missing")
                assert missing.status == 404

                bad_id = await client.delete("/api/knowledge/datasets/bad..id")
                assert bad_id.status == 400

                llm.list_datasets.side_effect = ServiceError("embedding down")
                unavailable = await client.get("/api/knowledge/datasets")
                assert unavailable.status == 503
                assert (await unavailable.json())["data"]["status"] == "unavailable"

    asyncio.run(run())


def test_document_list_upload_and_delete_routes():
    llm = _mock_llm()
    raw_bytes = "測試文件內容".encode("utf-8")
    expected_b64 = base64.b64encode(raw_bytes).decode("ascii")

    async def run():
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client() as client:
                listed = await client.get("/api/knowledge/datasets/kb_alpha/documents?page=2")
                assert listed.status == 200
                assert (await listed.json())["data"]["dataset_id"] == "kb_alpha"
                llm.list_documents.assert_awaited_once_with(DocumentsQuery(dataset_id="kb_alpha", page=2))

                bad_page = await client.get("/api/knowledge/datasets/kb_alpha/documents?page=0")
                assert bad_page.status == 400

                # Multipart upload
                form = aiohttp.FormData()
                form.add_field("file", raw_bytes, filename="guide.txt", content_type="text/plain")
                uploaded = await client.post("/api/knowledge/datasets/kb_alpha/documents", data=form)
                assert uploaded.status == 200
                assert (await uploaded.json())["data"]["id"] == "doc_1"
                llm.upload_document.assert_awaited_with(
                    UploadDocumentRequest(dataset_id="kb_alpha", filename="guide.txt", content_b64=expected_b64)
                )

                # JSON upload
                llm.upload_document.reset_mock()
                uploaded_json = await client.post(
                    "/api/knowledge/datasets/kb_alpha/documents",
                    json={"filename": "notes.md", "content_b64": expected_b64},
                )
                assert uploaded_json.status == 200
                llm.upload_document.assert_awaited_once_with(
                    UploadDocumentRequest(dataset_id="kb_alpha", filename="notes.md", content_b64=expected_b64)
                )

                # Allowed extensions (.pdf, .docx)
                for ext in (".pdf", ".docx"):
                    resp = await client.post(
                        "/api/knowledge/datasets/kb_alpha/documents",
                        json={"filename": f"file{ext}", "content_b64": expected_b64},
                    )
                    assert resp.status == 200

                # Delete document
                deleted = await client.delete("/api/knowledge/datasets/kb_alpha/documents/doc_1")
                assert deleted.status == 200
                assert (await deleted.json())["data"] == {"deleted": True}
                llm.delete_document.assert_awaited_once_with(
                    DeleteDocumentRequest(dataset_id="kb_alpha", document_id="doc_1")
                )

                llm.delete_document.return_value = Outcome(done=False)
                missing = await client.delete("/api/knowledge/datasets/kb_alpha/documents/doc_missing")
                assert missing.status == 404

    asyncio.run(run())


def test_document_upload_rejects_bad_extension_path_traversal_and_oversized():
    llm = _mock_llm()
    small_b64 = base64.b64encode(b"hello").decode("ascii")

    async def run():
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client() as client:
                for bad_name in ("script.py", "malware.exe", "README", "../escape.txt", "dir/doc.txt", "dir\\doc.txt", ".."):
                    resp = await client.post(
                        "/api/knowledge/datasets/kb_alpha/documents",
                        json={"filename": bad_name, "content_b64": small_b64},
                    )
                    assert resp.status == 400, bad_name

                bad_b64 = await client.post(
                    "/api/knowledge/datasets/kb_alpha/documents",
                    json={"filename": "ok.txt", "content_b64": "!!!not-base64!!!"},
                )
                assert bad_b64.status == 400

                oversized = b"x" * (20 * 1024 * 1024 + 1)
                form = aiohttp.FormData()
                form.add_field("file", oversized, filename="huge.txt", content_type="text/plain")
                too_big_multipart = await client.post("/api/knowledge/datasets/kb_alpha/documents", data=form)
                assert too_big_multipart.status == 400

                too_big_json = await client.post(
                    "/api/knowledge/datasets/kb_alpha/documents",
                    json={"filename": "huge.txt", "content_b64": base64.b64encode(oversized).decode("ascii")},
                )
                assert too_big_json.status == 400

                llm.upload_document.assert_not_awaited()

    asyncio.run(run())


def test_document_notes_content_update_and_chunks_routes():
    llm = _mock_llm()
    raw_bytes = "更新後的 PDF 內容".encode("utf-8")
    expected_b64 = base64.b64encode(raw_bytes).decode("ascii")

    async def run():
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client() as client:
                # Create note
                created_note = await client.post(
                    "/api/knowledge/datasets/kb_alpha/notes",
                    json={"name": "  faq.md  ", "content": "# 常見問題\n開放時間 09:00"},
                )
                assert created_note.status == 200
                assert (await created_note.json())["data"]["name"] == "faq.md"
                llm.create_text_document.assert_awaited_once_with(
                    CreateTextDocumentRequest(
                        dataset_id="kb_alpha",
                        name="faq.md",
                        content="# 常見問題\n開放時間 09:00",
                    )
                )

                # Invalid note inputs
                for bad_body in (
                    {"name": "   ", "content": "hi"},
                    {"name": "a" * 256, "content": "hi"},
                    {"name": "../escape.md", "content": "hi"},
                    {"name": "ok.md", "content": 123},
                    {"name": "ok.md", "content": "x" * (5 * 1024 * 1024 + 1)},
                ):
                    resp = await client.post("/api/knowledge/datasets/kb_alpha/notes", json=bad_body)
                    assert resp.status == 400, bad_body

                # Read document content
                content_resp = await client.get(
                    "/api/knowledge/datasets/kb_alpha/documents/doc_1/content"
                )
                assert content_resp.status == 200
                content_body = await content_resp.json()
                assert content_body["data"]["content"] == "園區開放時間為上午九點。"
                assert content_body["data"]["editable"] is True
                llm.get_document_content.assert_awaited_once_with(
                    DocumentContentQuery(dataset_id="kb_alpha", document_id="doc_1")
                )

                bad_content = await client.get(
                    "/api/knowledge/datasets/kb_alpha/documents/bad..id/content"
                )
                assert bad_content.status == 400

                # Update document via JSON (rename + edit content)
                upd_json = await client.put(
                    "/api/knowledge/datasets/kb_alpha/documents/doc_1",
                    json={"name": "guide_v2.txt", "content": "新內容"},
                )
                assert upd_json.status == 200
                assert (await upd_json.json())["data"]["name"] == "guide_v2.txt"
                llm.update_document.assert_awaited_with(
                    UpdateDocumentRequest(
                        dataset_id="kb_alpha",
                        document_id="doc_1",
                        name="guide_v2.txt",
                        content="新內容",
                    )
                )

                # Update document via JSON (file replacement with content_b64)
                upd_b64 = await client.put(
                    "/api/knowledge/datasets/kb_alpha/documents/doc_1",
                    json={"filename": "manual.pdf", "content_b64": expected_b64},
                )
                assert upd_b64.status == 200
                llm.update_document.assert_awaited_with(
                    UpdateDocumentRequest(
                        dataset_id="kb_alpha",
                        document_id="doc_1",
                        filename="manual.pdf",
                        content_b64=expected_b64,
                    )
                )

                # Update document via multipart (name + file)
                form = aiohttp.FormData()
                form.add_field("name", "新檔名.pdf")
                form.add_field("file", raw_bytes, filename="manual.pdf", content_type="application/pdf")
                upd_mp = await client.put(
                    "/api/knowledge/datasets/kb_alpha/documents/doc_1",
                    data=form,
                )
                assert upd_mp.status == 200
                llm.update_document.assert_awaited_with(
                    UpdateDocumentRequest(
                        dataset_id="kb_alpha",
                        document_id="doc_1",
                        name="新檔名.pdf",
                        filename="manual.pdf",
                        content_b64=expected_b64,
                    )
                )

                # Invalid document updates
                for bad_update in (
                    {},
                    {"filename": "manual.pdf"},
                    {"content_b64": expected_b64},
                    {"content": "text", "filename": "a.txt", "content_b64": expected_b64},
                    {"filename": "bad.exe", "content_b64": expected_b64},
                    {"name": "../bad.txt"},
                ):
                    resp = await client.put(
                        "/api/knowledge/datasets/kb_alpha/documents/doc_1",
                        json=bad_update,
                    )
                    assert resp.status == 400, bad_update

                oversized = b"x" * (20 * 1024 * 1024 + 1)
                bad_form = aiohttp.FormData()
                bad_form.add_field("file", oversized, filename="huge.pdf", content_type="application/pdf")
                assert (
                    await client.put("/api/knowledge/datasets/kb_alpha/documents/doc_1", data=bad_form)
                ).status == 400

                # Read document chunks
                chunks_resp = await client.get(
                    "/api/knowledge/datasets/kb_alpha/documents/doc_1/chunks"
                )
                assert chunks_resp.status == 200
                chunks_body = await chunks_resp.json()
                assert len(chunks_body["data"]["chunks"]) == 1
                assert chunks_body["data"]["chunks"][0]["char_count"] == 12
                llm.get_document_chunks.assert_awaited_once_with(
                    DocumentChunksQuery(dataset_id="kb_alpha", document_id="doc_1")
                )

                # ServiceError -> 503
                llm.get_document_chunks.side_effect = ServiceError("qdrant unavailable")
                assert (
                    await client.get("/api/knowledge/datasets/kb_alpha/documents/doc_1/chunks")
                ).status == 503

    asyncio.run(run())


def test_knowledge_test_retrieval_route(isolated_settings):
    llm = _mock_llm()
    saved_selection = {
        "enabled": True,
        "dataset_ids": ["kb_alpha"],
        "document_scope": "selected",
        "document_ids": ["doc_1"],
    }
    profile = {"id": "main", "avatar_id": "shared_visual", "rag": saved_selection}
    roles = SimpleNamespace(
        store=SimpleNamespace(load=lambda: {"profiles": [profile]}),
        profiles_applied=False,
        enabled=False,
        close=AsyncMock(),
    )

    async def run():
        with patch.object(state, "llm", llm), patch.object(state, "roles", roles):
            async with access_client() as client:
                # Saved profile scope
                resp = await client.post("/api/knowledge/test", json={"profile_id": "main", "question": "開放時間"})
                assert resp.status == 200
                body = await resp.json()
                assert body["data"]["status"] == "matched"
                llm.retrieve.assert_awaited_with(
                    RetrievalRequest(question="開放時間", dataset_ids=("kb_alpha",), document_ids=("doc_1",))
                )

                # Draft selection
                draft = {**saved_selection, "dataset_ids": ["kb_beta"], "document_ids": ["doc_2"]}
                resp = await client.post(
                    "/api/knowledge/test",
                    json={"profile_id": "new_role", "question": "草稿問題", "selection": draft},
                )
                assert resp.status == 200
                llm.retrieve.assert_awaited_with(
                    RetrievalRequest(question="草稿問題", dataset_ids=("kb_beta",), document_ids=("doc_2",))
                )

                # Empty explicit document scope rejected
                bad = await client.post(
                    "/api/knowledge/test",
                    json={
                        "profile_id": "main",
                        "question": "問題",
                        "selection": {
                            "enabled": False,
                            "dataset_ids": ["kb_alpha"],
                            "document_scope": "selected",
                            "document_ids": [],
                        },
                    },
                )
                assert bad.status == 400

                # Direct workbench dataset_ids (+ optional document_ids) without profile/avatar
                direct = await client.post(
                    "/api/knowledge/test",
                    json={"question": "營業時間", "dataset_ids": ["kb_alpha", "kb_beta"]},
                )
                assert direct.status == 200
                llm.retrieve.assert_awaited_with(
                    RetrievalRequest(question="營業時間", dataset_ids=("kb_alpha", "kb_beta"), document_ids=())
                )

                direct_docs = await client.post(
                    "/api/knowledge/test",
                    json={
                        "question": "票價",
                        "dataset_ids": ["kb_alpha"],
                        "document_ids": ["doc_1"],
                    },
                )
                assert direct_docs.status == 200
                llm.retrieve.assert_awaited_with(
                    RetrievalRequest(question="票價", dataset_ids=("kb_alpha",), document_ids=("doc_1",))
                )

                for bad_direct in (
                    {"question": "問題", "dataset_ids": []},
                    {"question": "問題", "dataset_ids": ["../bad"]},
                    {"question": "問題", "dataset_ids": ["kb_alpha", "kb_alpha"]},
                    {"question": "問題", "dataset_ids": ["kb_alpha"], "document_ids": ["bad..doc"]},
                    {"question": "問題", "dataset_ids": ["kb_alpha"], "document_ids": ["doc_1", "doc_1"]},
                ):
                    resp = await client.post("/api/knowledge/test", json=bad_direct)
                    assert resp.status == 400, bad_direct

                # ServiceError -> 503
                llm.retrieve.side_effect = ServiceError("qdrant unavailable")
                down = await client.post("/api/knowledge/test", json={"profile_id": "main", "question": "開放時間"})
                assert down.status == 503
                assert (await down.json())["data"]["status"] == "unavailable"

    asyncio.run(run())


def test_embedding_models_routes():
    llm = _mock_llm()

    async def run():
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client() as client:
                # List models
                listed = await client.get("/api/knowledge/models")
                assert listed.status == 200
                listed_body = await listed.json()
                assert listed_body["data"]["active_model_id"] == "bge-m3"
                assert listed_body["data"]["models"][0]["id"] == "bge-m3"
                llm.list_embedding_models.assert_awaited_once_with()

                # Download model
                dl = await client.post(
                    "/api/knowledge/models/download",
                    json={"model_id": "nomic-embed-text-v1.5"},
                )
                assert dl.status == 200
                assert (await dl.json())["data"]["download_status"] == "downloading"
                llm.download_embedding_model.assert_awaited_once_with(
                    DownloadEmbeddingModelRequest(model_id="nomic-embed-text-v1.5")
                )

                bad_dl = await client.post(
                    "/api/knowledge/models/download",
                    json={"model_id": "../evil.gguf"},
                )
                assert bad_dl.status == 400

                # Activate model (with optional dim + pooling)
                act = await client.post(
                    "/api/knowledge/models/activate",
                    json={"model_id": "bge-m3", "dim": 1024, "pooling": "cls"},
                )
                assert act.status == 200
                llm.activate_embedding_model.assert_awaited_with(
                    ActivateEmbeddingModelRequest(model_id="bge-m3", dim=1024, pooling="cls")
                )

                act_min = await client.post(
                    "/api/knowledge/models/activate",
                    json={"model_id": "bge-m3"},
                )
                assert act_min.status == 200
                llm.activate_embedding_model.assert_awaited_with(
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
                    resp = await client.post("/api/knowledge/models/activate", json=bad_act)
                    assert resp.status == 400, bad_act

                # Delete weight
                deleted = await client.delete("/api/knowledge/models/nomic-embed-text-v1.5")
                assert deleted.status == 200
                assert (await deleted.json())["data"] == {"deleted": True}
                llm.delete_embedding_weight.assert_awaited_once_with(
                    DeleteEmbeddingWeightRequest(model_id="nomic-embed-text-v1.5")
                )

                # Invalid model_id -> 400
                assert (await client.delete("/api/knowledge/models/bad..id")).status == 400

                # Not found -> 404
                llm.delete_embedding_weight.return_value = Outcome(done=False)
                assert (await client.delete("/api/knowledge/models/missing-model")).status == 404

                # Active / in-use ServiceError -> 409
                llm.delete_embedding_weight.side_effect = ServiceError("模型目前啟用中，無法刪除")
                in_use = await client.delete("/api/knowledge/models/bge-m3")
                assert in_use.status == 409

                llm.delete_embedding_weight.side_effect = ServiceError("Cannot delete active model")
                in_use_en = await client.delete("/api/knowledge/models/bge-m3")
                assert in_use_en.status == 409

                # Other ServiceError -> 503
                llm.delete_embedding_weight.side_effect = ServiceError("disk io failure")
                err = await client.delete("/api/knowledge/models/bge-m3")
                assert err.status == 503

    asyncio.run(run())


def test_retrieval_stage_timeout_and_failure_log_generic_wording(caplog):
    def make_ctx(llm, budget=0.05):
        session = SimpleNamespace(
            _llm=llm,
            config=SimpleNamespace(),
            _rag_snapshot={
                "enabled": True,
                "dataset_ids": ["kb_alpha"],
                "document_scope": "all",
                "document_ids": [],
            },
            _is_current=lambda _tid, _gen: True,
            _emit=lambda *a, **kw: None,
            mark_stage_start=lambda _name: None,
            mark_stage_end=lambda _name: None,
        )
        return StageContext(session, "t1", 1, retrieval_budget=budget)

    async def slow_retrieve(_req):
        await asyncio.sleep(5)
        return Retrieval(status="matched", sources=())

    async def failing_retrieve(_req):
        raise ServiceError("down")

    async def run():
        caplog.set_level(logging.INFO)
        out_timeout = await retrieval_stage(
            make_ctx(SimpleNamespace(retrieve=slow_retrieve), budget=0.02),
            AnswerInputs(text="問題", rag_result=None),
        )
        assert out_timeout is not None
        assert out_timeout.rag_result == {"status": "timeout", "sources": []}

        out_fail = await retrieval_stage(
            make_ctx(SimpleNamespace(retrieve=failing_retrieve), budget=0.3),
            AnswerInputs(text="問題", rag_result=None),
        )
        assert out_fail is not None
        assert out_fail.rag_result == {"status": "unavailable", "sources": []}

    asyncio.run(run())
    combined_logs = "\n".join(record.getMessage() for record in caplog.records)
    assert "RAGFlow" not in combined_logs
    assert "retrieval" in combined_logs.lower()


def test_delete_dataset_and_document_reject_in_use_references_with_409(isolated_settings):
    llm = _mock_llm()
    profile = {
        "id": "guide_role",
        "name": "場域導覽員",
        "rag": {
            "enabled": True,
            "dataset_ids": ["kb_alpha"],
            "document_scope": "selected",
            "document_ids": ["doc_1"],
        },
    }
    roles = SimpleNamespace(
        store=SimpleNamespace(load=lambda: {"profiles": [profile]}),
        profiles={"guide_role": profile},
        profiles_applied=False,
        enabled=False,
        close=AsyncMock(),
    )

    async def run():
        with patch.object(state, "llm", llm), patch.object(state, "roles", roles):
            async with access_client() as client:
                ds_resp = await client.delete("/api/knowledge/datasets/kb_alpha")
                assert ds_resp.status == 409
                ds_body = await ds_resp.json()
                assert ds_body["code"] == -1
                assert "場域導覽員" in ds_body["msg"]
                llm.delete_dataset.assert_not_awaited()

                doc_resp = await client.delete("/api/knowledge/datasets/kb_alpha/documents/doc_1")
                assert doc_resp.status == 409
                doc_body = await doc_resp.json()
                assert doc_body["code"] == -1
                assert "場域導覽員" in doc_body["msg"]
                llm.delete_document.assert_not_awaited()

        # Also guard references stored in knowledge_settings.yaml when roles is None
        knowledge_scope.save_avatar_settings("alpha_avatar", enabled=True, dataset_ids=["kb_alpha"])
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client() as client:
                ds_resp = await client.delete("/api/knowledge/datasets/kb_alpha")
                assert ds_resp.status == 409
                ds_body = await ds_resp.json()
                assert "alpha_avatar" in ds_body["msg"]
                llm.delete_dataset.assert_not_awaited()

    asyncio.run(run())


def test_knowledge_routes_run_blocking_work_off_the_event_loop(isolated_settings):
    import threading
    from nova_core.server.routes import knowledge as knowledge_routes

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

    async def run():
        llm = _mock_llm()
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client() as client:
                # 1. GET /api/knowledge/status
                b_status = _Blocker(status_value)
                llm.knowledge_status = b_status
                resp = await assert_non_blocking(client, b_status, client.get("/api/knowledge/status"))
                assert resp.status == 200

                # 2. GET /api/knowledge/settings
                b_settings = _Blocker(status_value)
                llm.knowledge_status = b_settings
                resp = await assert_non_blocking(
                    client, b_settings, client.get("/api/knowledge/settings?avatar_id=alpha")
                )
                assert resp.status == 200

                # 3. PUT /api/knowledge/settings
                b_save = _Blocker({"enabled": True, "dataset_ids": ["kb_alpha"]})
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

                # 4. POST /api/knowledge/datasets/{id}/documents (JSON b64 validation off-loop)
                raw_b64 = base64.b64encode(b"hello world").decode("ascii")
                b_validate = _Blocker(raw_b64)
                with patch.object(knowledge_routes, "_validate_document_b64", b_validate):
                    resp = await assert_non_blocking(
                        client,
                        b_validate,
                        client.post(
                            "/api/knowledge/datasets/kb_alpha/documents",
                            json={"filename": "notes.txt", "content_b64": raw_b64},
                        ),
                    )
                    assert resp.status == 200

                # 5. POST /api/knowledge/datasets/{id}/notes (text validation off-loop)
                b_text = _Blocker("hello note")
                with patch.object(knowledge_routes, "_validate_text_content", b_text):
                    resp = await assert_non_blocking(
                        client,
                        b_text,
                        client.post(
                            "/api/knowledge/datasets/kb_alpha/notes",
                            json={"name": "note.md", "content": "hello note"},
                        ),
                    )
                    assert resp.status == 200

    asyncio.run(run())


def test_startup_launches_embedding_server_non_blocking_and_logs_failures(caplog):
    import threading

    entered = threading.Event()
    release = threading.Event()

    def slow_ensure():
        entered.set()
        release.wait(2.0)

    async def run_non_blocking():
        llm = _mock_llm()
        llm.ensure_embedding_server = slow_ensure
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client(admin=False) as client:
                # Server must already be serving /health even while ensure_embedding_server blocks
                for _ in range(200):
                    if entered.is_set():
                        break
                    await asyncio.sleep(0.01)
                assert entered.is_set()
                health = await asyncio.wait_for(client.get("/health"), 2.0)
                assert health.status == 200
                release.set()

    asyncio.run(run_non_blocking())

    async def run_failure():
        llm = _mock_llm()
        done = threading.Event()

        def failing_ensure():
            try:
                raise RuntimeError("llama-server missing")
            finally:
                done.set()

        llm.ensure_embedding_server = failing_ensure
        caplog.clear()
        caplog.set_level(logging.WARNING)
        with patch.object(state, "llm", llm), patch.object(state, "roles", None):
            async with access_client(admin=False) as client:
                for _ in range(200):
                    if done.is_set():
                        break
                    await asyncio.sleep(0.01)
                assert done.is_set()
                await asyncio.sleep(0.02)
                health = await client.get("/health")
                assert health.status == 200

    asyncio.run(run_failure())
    warnings = "\n".join(r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING)
    assert "llama-server missing" in warnings
