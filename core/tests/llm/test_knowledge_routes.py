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
    CreateDatasetRequest,
    DatasetSummary,
    DeleteDatasetRequest,
    DeleteDocumentRequest,
    DocumentSummary,
    DocumentsQuery,
    KnowledgeDatasets,
    KnowledgeDocuments,
    KnowledgeStatus,
    Outcome,
    ReindexDatasetRequest,
    ReindexResult,
    Retrieval,
    RetrievalRequest,
    RetrievedChunk,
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
    llm.delete_dataset = AsyncMock(return_value=Outcome(done=True))
    llm.reindex_dataset = AsyncMock(
        return_value=ReindexResult(
            dataset=dataset,
            indexed_documents=1,
            failed_documents=0,
            chunk_count=3,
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
    llm.delete_document = AsyncMock(return_value=Outcome(done=True))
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

                reindexed = await client.post("/api/knowledge/datasets/kb_alpha/reindex")
                assert reindexed.status == 200
                assert (await reindexed.json())["data"]["indexed_documents"] == 1
                llm.reindex_dataset.assert_awaited_once_with(ReindexDatasetRequest(dataset_id="kb_alpha"))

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

                # ServiceError -> 503
                llm.retrieve.side_effect = ServiceError("qdrant unavailable")
                down = await client.post("/api/knowledge/test", json={"profile_id": "main", "question": "開放時間"})
                assert down.status == 503
                assert (await down.json())["data"]["status"] == "unavailable"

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

    asyncio.run(run())
