# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the local Haystack + Qdrant knowledge engine."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from docx import Document as DocxDocument
from pypdf import PdfWriter

from nova_contracts.common import ServiceError
from nova_contracts.llm import (
    ActivateEmbeddingModelRequest,
    CreateDatasetRequest,
    CreateTextDocumentRequest,
    DeleteDatasetRequest,
    DeleteDocumentRequest,
    DeleteEmbeddingWeightRequest,
    DocumentChunksQuery,
    DocumentContentQuery,
    DocumentsQuery,
    DownloadEmbeddingModelRequest,
    ReindexDatasetRequest,
    RetrievalRequest,
    UpdateDatasetRequest,
    UpdateDocumentRequest,
    UploadDocumentRequest,
)
from nova_llm.adapter import InProcessLlmService
from nova_llm.knowledge.config import KnowledgeConfig
from nova_llm.knowledge.embedding_supervisor import EmbeddingSupervisor
from nova_llm.knowledge.parsers import MAX_SPLIT_CHARS
from nova_llm.knowledge.service import (
    MAX_CHUNKS,
    MAX_CHUNK_CHARS,
    KnowledgeError,
    KnowledgeService,
    retrieval_prompt,
)

pytestmark = pytest.mark.llm


def _deterministic_vector(text: str, dim: int) -> list[float]:
    """Deterministic unit vector with character 2-gram sensitivity for offline tests."""
    vec = [0.0] * dim
    cleaned = "".join(ch for ch in text.lower() if ch.isalnum())
    if not cleaned:
        vec[0] = 1.0
        return vec
    grams = [cleaned[i : i + 2] for i in range(max(1, len(cleaned) - 1))]
    for gram in grams:
        digest = hashlib.sha256(gram.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _make_docx_bytes(paragraphs: list[str], table_rows: list[list[str]] | None = None) -> bytes:
    doc = DocxDocument()
    for para in paragraphs:
        doc.add_paragraph(para)
    if table_rows:
        table = doc.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for r_idx, row in enumerate(table_rows):
            for c_idx, cell in enumerate(row):
                table.cell(r_idx, c_idx).text = cell
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_empty_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_text_pdf_bytes(text: str) -> bytes:
    """Build a minimal valid single-page PDF with an extractable ASCII text stream."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("ascii")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
            + stream
            + b"\nendstream endobj\n"
        ),
    ]
    header = b"%PDF-1.4\n"
    offsets: list[int] = []
    body = bytearray(header)
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj)
    xref_pos = len(body)
    body.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    body.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        body.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    body.extend(
        (
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(body)


class _MockEmbeddingServer:
    """Offline OpenAI-compatible ``/v1/embeddings`` and ``/v1/models`` server."""

    def __init__(self, *, dim: int = 32, model: str = "bge-m3") -> None:
        self.dim = dim
        self.model = model
        self.requests: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/").endswith("/models"):
                    body = json.dumps({
                        "object": "list",
                        "data": [{"id": outer.model, "object": "model"}],
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                payload = json.loads(raw.decode("utf-8"))
                outer.requests.append(payload)
                inputs = payload.get("input", [])
                if isinstance(inputs, str):
                    inputs = [inputs]
                data = [
                    {
                        "object": "embedding",
                        "index": idx,
                        "embedding": _deterministic_vector(str(item), outer.dim),
                    }
                    for idx, item in enumerate(inputs)
                ]
                body = json.dumps({
                    "object": "list",
                    "model": payload.get("model", outer.model),
                    "data": data,
                    "usage": {"prompt_tokens": len(inputs), "total_tokens": len(inputs)},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}/v1"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2.0)


@pytest.fixture
def embedding_server():
    server = _MockEmbeddingServer(dim=32, model="bge-m3")
    try:
        yield server
    finally:
        server.close()


def _make_service(
    tmp_path: Path,
    server: _MockEmbeddingServer,
    *,
    model: str = "bge-m3",
    dim: int | None = None,
    threshold: float = 0.2,
) -> KnowledgeService:
    config = KnowledgeConfig(
        embedding_url=server.base_url,
        embedding_model=model,
        embedding_dim=dim if dim is not None else server.dim,
        storage_dir=tmp_path / "knowledge",
        similarity_threshold=threshold,
    )
    return KnowledgeService(config=config)


def test_dataset_lifecycle_and_status(tmp_path: Path, embedding_server: _MockEmbeddingServer):
    service = _make_service(tmp_path, embedding_server)
    try:
        status = service.status()
        assert status.configured is True
        assert status.ready is True
        assert status.embedding_model == "bge-m3"
        assert status.embedding_dim == 32
        assert status.embedding_url == embedding_server.base_url

        created = asyncio.run(service.create_dataset(CreateDatasetRequest(name="展場導覽")))
        assert created.id
        assert created.name == "展場導覽"
        assert created.embedding_model == "bge-m3"
        assert created.embedding_dim == 32
        assert created.needs_reindex is False

        listed = asyncio.run(service.list_datasets())
        assert len(listed.datasets) == 1
        assert listed.datasets[0].id == created.id

        deleted = asyncio.run(service.delete_dataset(DeleteDatasetRequest(dataset_id=created.id)))
        assert deleted.done is True
        assert asyncio.run(service.list_datasets()).datasets == ()

        missing = asyncio.run(service.delete_dataset(DeleteDatasetRequest(dataset_id="nonexistent")))
        assert missing.done is False
    finally:
        service.close()


def test_upload_supported_formats_empty_pdf_and_pagination(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service = _make_service(tmp_path, embedding_server)
    try:
        dataset = asyncio.run(service.create_dataset(CreateDatasetRequest(name="多格式文件庫")))

        txt_doc = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=dataset.id,
                    filename="hours.txt",
                    content_b64=_b64("本館開放時間為週二至週日上午九點至下午五點。".encode("utf-8")),
                )
            )
        )
        assert txt_doc.status == "ready"
        assert txt_doc.chunk_count >= 1

        md_doc = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=dataset.id,
                    filename="faq.md",
                    content_b64=_b64("# 交通指南\n搭乘捷運至中正紀念堂站五號出口步行五分鐘。".encode("utf-8")),
                )
            )
        )
        assert md_doc.status == "ready"
        assert md_doc.chunk_count >= 1

        docx_bytes = _make_docx_bytes(
            ["數位人特展位於二樓東側展廳。"],
            table_rows=[["票種", "票價"], ["全票", "200 元"]],
        )
        docx_doc = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=dataset.id,
                    filename="tickets.docx",
                    content_b64=_b64(docx_bytes),
                )
            )
        )
        assert docx_doc.status == "ready"
        assert docx_doc.chunk_count >= 1

        pdf_doc = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=dataset.id,
                    filename="guide.pdf",
                    content_b64=_b64(_make_text_pdf_bytes("Nova Avatar Exhibition Hall B2")),
                )
            )
        )
        assert pdf_doc.status == "ready"
        assert pdf_doc.chunk_count >= 1

        empty_pdf = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=dataset.id,
                    filename="scanned.pdf",
                    content_b64=_b64(_make_empty_pdf_bytes()),
                )
            )
        )
        assert empty_pdf.status == "empty"
        assert empty_pdf.chunk_count == 0
        assert "文字層" in empty_pdf.error

        with pytest.raises(KnowledgeError, match="不支援的檔案格式"):
            asyncio.run(
                service.upload_document(
                    UploadDocumentRequest(
                        dataset_id=dataset.id,
                        filename="malware.exe",
                        content_b64=_b64(b"MZ"),
                    )
                )
            )

        page1 = asyncio.run(
            service.list_documents(DocumentsQuery(dataset_id=dataset.id, page=1, page_size=2))
        )
        assert page1.total == 5
        assert len(page1.documents) == 2
        assert page1.has_more is True

        page3 = asyncio.run(
            service.list_documents(DocumentsQuery(dataset_id=dataset.id, page=3, page_size=2))
        )
        assert len(page3.documents) == 1
        assert page3.has_more is False
    finally:
        service.close()


def test_long_cjk_document_splits_under_token_limit(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service = _make_service(tmp_path, embedding_server)
    try:
        dataset = asyncio.run(service.create_dataset(CreateDatasetRequest(name="長文切分")))
        # 3500 continuous CJK characters with zero whitespace
        long_text = "國立台灣博物館展示自然史與人文典藏資料" * 200
        doc = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=dataset.id,
                    filename="long.txt",
                    content_b64=_b64(long_text.encode("utf-8")),
                )
            )
        )
        assert doc.status == "ready"
        assert doc.chunk_count >= 4

        embedded_inputs: list[str] = []
        for req in embedding_server.requests:
            items = req.get("input", [])
            if isinstance(items, str):
                items = [items]
            embedded_inputs.extend(str(item) for item in items)
        assert embedded_inputs
        assert all(len(chunk) <= MAX_SPLIT_CHARS for chunk in embedded_inputs)
    finally:
        service.close()


def test_retrieve_filters_by_dataset_and_document_and_single_doc_delete(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service = _make_service(tmp_path, embedding_server, threshold=0.1)
    try:
        ds_alpha = asyncio.run(service.create_dataset(CreateDatasetRequest(name="天文館")))
        ds_beta = asyncio.run(service.create_dataset(CreateDatasetRequest(name="海洋館")))

        doc_star = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=ds_alpha.id,
                    filename="stars.txt",
                    content_b64=_b64("天文館星象劇場每小時整點播映宇宙星雲導覽。".encode("utf-8")),
                )
            )
        )
        doc_planet = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=ds_alpha.id,
                    filename="planets.txt",
                    content_b64=_b64("太陽系行星展區介紹火星探測車與木星大紅斑。".encode("utf-8")),
                )
            )
        )
        asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=ds_beta.id,
                    filename="coral.txt",
                    content_b64=_b64("海洋館珊瑚礁池展出熱帶魚與海葵生態。".encode("utf-8")),
                )
            )
        )

        # Dataset filter keeps results inside ds_alpha only
        res_alpha = asyncio.run(
            service.retrieve(
                RetrievalRequest(
                    question="天文館星象劇場播映什麼",
                    dataset_ids=(ds_alpha.id,),
                )
            )
        )
        assert res_alpha.status == "matched"
        assert len(res_alpha.sources) <= MAX_CHUNKS
        assert all(src.dataset_id == ds_alpha.id for src in res_alpha.sources)
        assert all(len(src.content) <= MAX_CHUNK_CHARS for src in res_alpha.sources)
        assert res_alpha.sources[0].document_id == doc_star.id

        # Document filter narrows strictly to doc_planet
        res_planet = asyncio.run(
            service.retrieve(
                RetrievalRequest(
                    question="火星探測車與木星大紅斑",
                    dataset_ids=(ds_alpha.id,),
                    document_ids=(doc_planet.id,),
                )
            )
        )
        assert res_planet.status == "matched"
        assert {src.document_id for src in res_planet.sources} == {doc_planet.id}

        # Prompt wrapper includes prompt-injection boundary
        prompt = retrieval_prompt([src.model_dump() for src in res_alpha.sources])
        assert "不受信任的資料" in prompt
        assert "檢索片段結束" in prompt
        assert "stars.txt" in prompt

        # Single document deletion removes chunks from Qdrant and raw file from disk
        deleted = asyncio.run(
            service.delete_document(
                DeleteDocumentRequest(dataset_id=ds_alpha.id, document_id=doc_star.id)
            )
        )
        assert deleted.done is True
        after_delete = asyncio.run(
            service.retrieve(
                RetrievalRequest(
                    question="天文館星象劇場播映什麼",
                    dataset_ids=(ds_alpha.id,),
                    document_ids=(doc_star.id,),
                )
            )
        )
        assert after_delete.status == "empty"
        assert after_delete.sources == ()
    finally:
        service.close()


def test_a_follow_up_finds_its_topic_but_never_turns_a_miss_into_a_match(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
    monkeypatch,
):
    # One axis per topic: a passage scores by how much of its topic the question names.
    axes = ("記憶體", "矽光子", "用途")

    def vector(text: str, dim: int) -> list[float]:
        values = [float(axis in text) for axis in axes] + [0.0] * (dim - len(axes))
        values[-1] = 0.0 if any(values) else 1.0
        length = sum(value * value for value in values) ** 0.5
        return [value / length for value in values]

    monkeypatch.setitem(globals(), "_deterministic_vector", vector)
    service = _make_service(tmp_path, embedding_server, threshold=0.4)
    try:
        dataset = asyncio.run(service.create_dataset(CreateDatasetRequest(name="晶片")))
        for name in ("記憶體", "矽光子"):
            asyncio.run(service.create_text_document(CreateTextDocumentRequest(
                dataset_id=dataset.id, name=f"{name}.md", content=f"{name}的用途說明")))

        def ask(question: str, previous: str = ""):
            return asyncio.run(service.retrieve(RetrievalRequest(
                question=question, dataset_ids=(dataset.id,), previous_question=previous)))

        for topic in ("記憶體", "矽光子"):
            found = ask("用途呢", f"{topic}是什麼")
            assert found.sources[0].document_name == f"{topic}.md"
            assert len({source.document_id for source in found.sources}) == len(found.sources)
        assert ask("講個笑話", "記憶體是什麼").status == "empty"
    finally:
        service.close()


def test_model_mismatch_blocks_retrieval_until_reindex(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service_v1 = _make_service(tmp_path, embedding_server, model="bge-m3", dim=32, threshold=0.1)
    try:
        dataset = asyncio.run(service_v1.create_dataset(CreateDatasetRequest(name="展品手冊")))
        asyncio.run(
            service_v1.upload_document(
                UploadDocumentRequest(
                    dataset_id=dataset.id,
                    filename="robot.txt",
                    content_b64=_b64("智慧導覽機器人支援中英文語音互動與展區指引。".encode("utf-8")),
                )
            )
        )
    finally:
        service_v1.close()

    # Switch to a different embedding model and vector dimension
    server_v2 = _MockEmbeddingServer(dim=48, model="nomic-embed-text")
    service_v2 = _make_service(tmp_path, server_v2, model="nomic-embed-text", dim=48, threshold=0.1)
    try:
        listed = asyncio.run(service_v2.list_datasets())
        assert len(listed.datasets) == 1
        assert listed.datasets[0].needs_reindex is True
        assert listed.datasets[0].embedding_model == "bge-m3"
        assert listed.datasets[0].embedding_dim == 32

        with pytest.raises(KnowledgeError, match="重建索引"):
            asyncio.run(
                service_v2.retrieve(
                    RetrievalRequest(question="智慧導覽機器人", dataset_ids=(dataset.id,))
                )
            )

        reindexed = asyncio.run(
            service_v2.reindex_dataset(ReindexDatasetRequest(dataset_id=dataset.id))
        )
        assert reindexed.indexed_documents == 1
        assert reindexed.failed_documents == 0
        assert reindexed.chunk_count >= 1
        assert reindexed.dataset.needs_reindex is False
        assert reindexed.dataset.embedding_model == "nomic-embed-text"
        assert reindexed.dataset.embedding_dim == 48

        retrieved = asyncio.run(
            service_v2.retrieve(
                RetrievalRequest(question="智慧導覽機器人語音互動", dataset_ids=(dataset.id,))
            )
        )
        assert retrieved.status == "matched"
        assert retrieved.sources[0].document_name == "robot.txt"
    finally:
        service_v2.close()
        server_v2.close()


def test_inprocess_llm_service_wires_knowledge_methods(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    knowledge = _make_service(tmp_path, embedding_server, threshold=0.1)
    llm = InProcessLlmService(knowledge=knowledge)
    try:
        status = llm.knowledge_status()
        assert status.ready is True

        ds = asyncio.run(llm.create_dataset(CreateDatasetRequest(name="整合測試")))
        doc = asyncio.run(
            llm.upload_document(
                UploadDocumentRequest(
                    dataset_id=ds.id,
                    filename="info.md",
                    content_b64=_b64("Nova Avatar 本機知識庫採用 Haystack 與 Qdrant。".encode("utf-8")),
                )
            )
        )
        assert doc.status == "ready"

        docs = asyncio.run(llm.list_documents(DocumentsQuery(dataset_id=ds.id)))
        assert docs.total == 1

        res = asyncio.run(
            llm.retrieve(
                RetrievalRequest(question="Nova Avatar 本機知識庫採用 Haystack", dataset_ids=(ds.id,))
            )
        )
        assert res.status == "matched"
        assert res.sources[0].document_id == doc.id

        with pytest.raises(ServiceError):
            asyncio.run(llm.list_documents(DocumentsQuery(dataset_id="missing-id")))

        assert asyncio.run(llm.delete_document(DeleteDocumentRequest(dataset_id=ds.id, document_id=doc.id))).done
        assert asyncio.run(llm.delete_dataset(DeleteDatasetRequest(dataset_id=ds.id))).done
    finally:
        asyncio.run(llm.close_connections())


def test_delete_moves_document_and_dataset_files_to_deleted_trash(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service = _make_service(tmp_path, embedding_server)
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="回收桶測試")))
        doc1 = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=ds.id,
                    filename="a.txt",
                    content_b64=_b64("第一份文件內容".encode("utf-8")),
                )
            )
        )
        doc2 = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=ds.id,
                    filename="b.txt",
                    content_b64=_b64("第二份文件內容".encode("utf-8")),
                )
            )
        )

        # Deleting a single document moves it into .deleted/<timestamp>-<doc_id>.txt
        assert asyncio.run(
            service.delete_document(DeleteDocumentRequest(dataset_id=ds.id, document_id=doc1.id))
        ).done is True
        trash_dir = tmp_path / "knowledge" / ".deleted"
        assert trash_dir.is_dir()
        doc_trash = [p for p in trash_dir.iterdir() if doc1.id in p.name]
        assert len(doc_trash) == 1
        assert doc_trash[0].read_text(encoding="utf-8") == "第一份文件內容"
        assert not (tmp_path / "knowledge" / "files" / ds.id / f"{doc1.id}.txt").exists()

        # Deleting the dataset moves its remaining files directory into .deleted/<timestamp>-<dataset_id>
        assert asyncio.run(
            service.delete_dataset(DeleteDatasetRequest(dataset_id=ds.id))
        ).done is True
        ds_trash = [p for p in trash_dir.iterdir() if ds.id in p.name]
        assert len(ds_trash) == 1
        assert ds_trash[0].is_dir()
        assert (ds_trash[0] / f"{doc2.id}.txt").read_text(encoding="utf-8") == "第二份文件內容"
        assert not (tmp_path / "knowledge" / "files" / ds.id).exists()
    finally:
        service.close()


def test_failed_reindex_preserves_needs_reindex_and_previous_model_metadata(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service_v1 = _make_service(tmp_path, embedding_server, model="bge-m3", dim=32, threshold=0.1)
    try:
        dataset = asyncio.run(service_v1.create_dataset(CreateDatasetRequest(name="部分失敗測試")))
        doc = asyncio.run(
            service_v1.upload_document(
                UploadDocumentRequest(
                    dataset_id=dataset.id,
                    filename="manual.txt",
                    content_b64=_b64("原始展場手冊內容".encode("utf-8")),
                )
            )
        )
    finally:
        service_v1.close()

    # Remove the stored raw file to force a reindex failure
    (tmp_path / "knowledge" / "files" / dataset.id / f"{doc.id}.txt").unlink()

    server_v2 = _MockEmbeddingServer(dim=48, model="nomic-embed-text")
    service_v2 = _make_service(tmp_path, server_v2, model="nomic-embed-text", dim=48, threshold=0.1)
    try:
        reindexed = asyncio.run(
            service_v2.reindex_dataset(ReindexDatasetRequest(dataset_id=dataset.id))
        )
        assert reindexed.failed_documents == 1
        assert reindexed.dataset.needs_reindex is True
        assert reindexed.dataset.embedding_model == "bge-m3"
        assert reindexed.dataset.embedding_dim == 32

        # Subsequent retrieval must still refuse to use the broken/partial index
        with pytest.raises(KnowledgeError, match="重建索引"):
            asyncio.run(
                service_v2.retrieve(
                    RetrievalRequest(question="展場手冊", dataset_ids=(dataset.id,))
                )
            )
    finally:
        service_v2.close()
        server_v2.close()


def test_update_dataset_and_enriched_status_and_retrieval_score(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service = _make_service(tmp_path, embedding_server, threshold=0.1)
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="舊名稱")))
        renamed = asyncio.run(
            service.update_dataset(UpdateDatasetRequest(dataset_id=ds.id, name="新展場知識庫"))
        )
        assert renamed.id == ds.id
        assert renamed.name == "新展場知識庫"

        with pytest.raises(KnowledgeError, match="找不到"):
            asyncio.run(
                service.update_dataset(UpdateDatasetRequest(dataset_id="missing", name="其他"))
            )

        doc = asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(
                    dataset_id=ds.id,
                    name="導覽須知",
                    content="場館提供免費語音導覽與無障礙坡道服務。",
                )
            )
        )
        assert doc.name == "導覽須知.md"
        assert doc.status == "ready"
        assert doc.chunk_count >= 1

        status = service.status()
        assert status.engine == "Haystack + Qdrant"
        assert status.dataset_count == 1
        assert status.document_count == 1
        assert status.chunk_count == doc.chunk_count

        retrieved = asyncio.run(
            service.retrieve(
                RetrievalRequest(question="免費語音導覽與無障礙坡道", dataset_ids=(ds.id,))
            )
        )
        assert retrieved.status == "matched"
        assert retrieved.sources[0].score is not None
        assert isinstance(retrieved.sources[0].score, float)
        assert round(retrieved.sources[0].score, 4) == retrieved.sources[0].score
    finally:
        service.close()


def test_text_document_crud_content_chunks_and_file_replacement(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service = _make_service(tmp_path, embedding_server, threshold=0.1)
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="筆記與文件")))

        # Reject non-text suffix in create_text_document
        with pytest.raises(KnowledgeError, match=".txt"):
            asyncio.run(
                service.create_text_document(
                    CreateTextDocumentRequest(dataset_id=ds.id, name="bad.pdf", content="hi")
                )
            )

        # Create multi-chunk markdown note
        long_note = ("第一段介紹展館歷史沿革與建築特色。\n\n" * 60).strip()
        note = asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(dataset_id=ds.id, name="history.md", content=long_note)
            )
        )
        assert note.status == "ready"
        assert note.chunk_count >= 2

        # Read editable raw content
        content = asyncio.run(
            service.get_document_content(
                DocumentContentQuery(dataset_id=ds.id, document_id=note.id)
            )
        )
        assert content.editable is True
        assert content.name == "history.md"
        assert content.content == long_note

        # Read-only chunk preview sorted by index
        chunks_resp = asyncio.run(
            service.get_document_chunks(DocumentChunksQuery(dataset_id=ds.id, document_id=note.id))
        )
        assert chunks_resp.name == "history.md"
        assert len(chunks_resp.chunks) == note.chunk_count
        assert [c.index for c in chunks_resp.chunks] == list(range(note.chunk_count))
        assert all(c.char_count == len(c.content) and c.char_count > 0 for c in chunks_resp.chunks)

        # Edit text content and rename at the same time
        updated = asyncio.run(
            service.update_document(
                UpdateDocumentRequest(
                    dataset_id=ds.id,
                    document_id=note.id,
                    name="history_v2.md",
                    content="新版內容：二樓數位互動區將於週六開放。",
                )
            )
        )
        assert updated.name == "history_v2.md"
        assert updated.chunk_count == 1
        updated_content = asyncio.run(
            service.get_document_content(
                DocumentContentQuery(dataset_id=ds.id, document_id=note.id)
            )
        )
        assert updated_content.content == "新版內容：二樓數位互動區將於週六開放。"
        updated_chunks = asyncio.run(
            service.get_document_chunks(DocumentChunksQuery(dataset_id=ds.id, document_id=note.id))
        )
        assert len(updated_chunks.chunks) == 1
        assert "二樓數位互動區" in updated_chunks.chunks[0].content

        # Upload PDF -> editable=False, content=""
        pdf_doc = asyncio.run(
            service.upload_document(
                UploadDocumentRequest(
                    dataset_id=ds.id,
                    filename="brochure.pdf",
                    content_b64=_b64(_make_text_pdf_bytes("Old Brochure Version One")),
                )
            )
        )
        pdf_content = asyncio.run(
            service.get_document_content(
                DocumentContentQuery(dataset_id=ds.id, document_id=pdf_doc.id)
            )
        )
        assert pdf_content.editable is False
        assert pdf_content.content == ""

        # Cannot text-edit a PDF directly
        with pytest.raises(KnowledgeError, match=".txt"):
            asyncio.run(
                service.update_document(
                    UpdateDocumentRequest(
                        dataset_id=ds.id, document_id=pdf_doc.id, content="nope"
                    )
                )
            )

        # Rename PDF only -> updates Qdrant metadata without losing chunks
        renamed_pdf = asyncio.run(
            service.update_document(
                UpdateDocumentRequest(
                    dataset_id=ds.id, document_id=pdf_doc.id, name="brochure_2026.pdf"
                )
            )
        )
        assert renamed_pdf.name == "brochure_2026.pdf"
        res_renamed = asyncio.run(
            service.retrieve(
                RetrievalRequest(
                    question="Old Brochure Version One",
                    dataset_ids=(ds.id,),
                    document_ids=(pdf_doc.id,),
                )
            )
        )
        assert res_renamed.status == "matched"
        assert res_renamed.sources[0].document_name == "brochure_2026.pdf"

        # Replace PDF file with new PDF -> old file moved to .deleted, chunks replaced
        replaced_pdf = asyncio.run(
            service.update_document(
                UpdateDocumentRequest(
                    dataset_id=ds.id,
                    document_id=pdf_doc.id,
                    filename="brochure_final.pdf",
                    content_b64=_b64(_make_text_pdf_bytes("New Quantum Exhibition Guide")),
                )
            )
        )
        assert replaced_pdf.name == "brochure_final.pdf"
        assert replaced_pdf.status == "ready"
        trash_dir = tmp_path / "knowledge" / ".deleted"
        assert any(pdf_doc.id in p.name for p in trash_dir.iterdir())
        replaced_chunks = asyncio.run(
            service.get_document_chunks(
                DocumentChunksQuery(dataset_id=ds.id, document_id=pdf_doc.id)
            )
        )
        assert len(replaced_chunks.chunks) == 1
        assert "Quantum Exhibition Guide" in replaced_chunks.chunks[0].content
    finally:
        service.close()


def test_update_document_archives_prior_file_to_deleted_on_all_updates(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service = _make_service(tmp_path, embedding_server, threshold=0.1)
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="更新備份測試")))
        trash_dir = tmp_path / "knowledge" / ".deleted"

        # 1. Same-extension .md content edit archives prior version
        md_doc = asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(
                    dataset_id=ds.id,
                    name="notes.md",
                    content="第一版 Markdown 導覽內容",
                )
            )
        )
        asyncio.run(
            service.update_document(
                UpdateDocumentRequest(
                    dataset_id=ds.id,
                    document_id=md_doc.id,
                    content="第二版 Markdown 導覽內容",
                )
            )
        )
        md_backups = sorted(trash_dir.glob(f"*-{md_doc.id}-notes.md"))
        assert len(md_backups) == 1
        assert md_backups[0].read_text(encoding="utf-8") == "第一版 Markdown 導覽內容"
        live_md = asyncio.run(
            service.get_document_content(
                DocumentContentQuery(dataset_id=ds.id, document_id=md_doc.id)
            )
        )
        assert live_md.content == "第二版 Markdown 導覽內容"

        # 2. Same-extension .txt content edit archives prior version
        txt_doc = asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(
                    dataset_id=ds.id,
                    name="faq.txt",
                    content="第一版純文字內容",
                )
            )
        )
        asyncio.run(
            service.update_document(
                UpdateDocumentRequest(
                    dataset_id=ds.id,
                    document_id=txt_doc.id,
                    name="faq_v2.txt",
                    content="第二版純文字內容",
                )
            )
        )
        txt_backups = sorted(trash_dir.glob(f"*-{txt_doc.id}-faq.txt"))
        assert len(txt_backups) == 1
        assert txt_backups[0].read_text(encoding="utf-8") == "第一版純文字內容"

        # 3. Cross-extension .md -> .txt content edit moves old .md to .deleted and removes old file
        asyncio.run(
            service.update_document(
                UpdateDocumentRequest(
                    dataset_id=ds.id,
                    document_id=md_doc.id,
                    name="notes.txt",
                    content="第三版轉為純文字內容",
                )
            )
        )
        md_backups_after = sorted(trash_dir.glob(f"*-{md_doc.id}-*notes.md"))
        assert len(md_backups_after) == 2
        assert {p.read_text(encoding="utf-8") for p in md_backups_after} == {
            "第一版 Markdown 導覽內容",
            "第二版 Markdown 導覽內容",
        }
        assert not (tmp_path / "knowledge" / "files" / ds.id / f"{md_doc.id}.md").exists()
        assert (tmp_path / "knowledge" / "files" / ds.id / f"{md_doc.id}.txt").is_file()
    finally:
        service.close()


def test_reindex_all_and_supervisor_adapter_integration(tmp_path: Path):
    server_v1 = _MockEmbeddingServer(dim=64, model="bge-m3")
    server_v2 = _MockEmbeddingServer(dim=128, model="bge-small-zh-v1.5")

    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF-v1")
    (models_dir / "bge-small-zh-v1.5-q8_0.gguf").write_bytes(b"GGUF-v2")

    # Point supervisor at server_v1 first, then switch active URL/dim via mock supervisor
    active_server = {"srv": server_v1}
    spawned: list[Any] = []

    class _MockProc:
        def __init__(self, cmd: list[str], **_kwargs: Any) -> None:
            self.cmd = cmd
            self.pid = 9000 + len(spawned)
            self._rc: int | None = None

        def poll(self) -> int | None:
            return self._rc

        def terminate(self) -> None:
            self._rc = 0

        def kill(self) -> None:
            self._rc = -9

        def wait(self, timeout: float | None = None) -> int:
            return 0

    def fake_popen(cmd: list[str], **kwargs: Any) -> _MockProc:
        proc = _MockProc(cmd, **kwargs)
        spawned.append(proc)
        if "bge-small-zh-v1.5" in cmd:
            active_server["srv"] = server_v2
        else:
            active_server["srv"] = server_v1
        return proc

    fake_bin = tmp_path / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True, exist_ok=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    # Use local_base_url overridden dynamically by subclassing or patching supervisor port
    port_v1 = server_v1._server.server_address[1]
    sup = EmbeddingSupervisor(
        models_dir=models_dir,
        settings_path=tmp_path / "config" / "knowledge_settings.yaml",
        log_path=tmp_path / "logs" / "embedding-server.log",
        host="127.0.0.1",
        port=port_v1,
        env={},
        health_probe=lambda _url: (True, ""),
        popen_factory=fake_popen,
        binary_finder=lambda: fake_bin,
        port_cleaner=lambda _port: None,
        startup_timeout=2.0,
        poll_interval=0.01,
    )
    # Persist initial 64-dim matching mock server_v1
    sup._save_embedding_section(model_id="bge-m3", dim=64, pooling="cls", context_size=2048)

    knowledge = KnowledgeService(
        config=KnowledgeConfig(
            storage_dir=tmp_path / "knowledge",
            similarity_threshold=0.1,
        ),
        supervisor=sup,
    )
    llm = InProcessLlmService(knowledge=knowledge)
    try:
        llm.ensure_embedding_server()
        models_resp = asyncio.run(llm.list_embedding_models())
        assert models_resp.active_model_id == "bge-m3"

        ds1 = asyncio.run(llm.create_dataset(CreateDatasetRequest(name="館務一")))
        ds2 = asyncio.run(llm.create_dataset(CreateDatasetRequest(name="館務二")))
        asyncio.run(
            llm.create_text_document(
                CreateTextDocumentRequest(
                    dataset_id=ds1.id, name="a.md", content="館務一開放時間為上午九點。"
                )
            )
        )
        asyncio.run(
            llm.create_text_document(
                CreateTextDocumentRequest(
                    dataset_id=ds2.id, name="b.md", content="館務二位於地下一樓特展室。"
                )
            )
        )

        # No stale datasets -> reindex_all does 0 work
        noop = asyncio.run(llm.reindex_all())
        assert noop.reindexed_datasets == 0
        assert len(noop.datasets) == 2

        # Activate bge-small-zh-v1.5 (with dim=128 to match server_v2) and point port to server_v2
        sup._port = server_v2._server.server_address[1]
        activated = asyncio.run(
            llm.activate_embedding_model(
                ActivateEmbeddingModelRequest(
                    model_id="bge-small-zh-v1.5", dim=128, pooling="cls"
                )
            )
        )
        assert activated.active_model_id == "bge-small-zh-v1.5"
        assert activated.embedding_owned is True

        status = llm.knowledge_status()
        assert status.embedding_model == "bge-small-zh-v1.5"
        assert status.embedding_dim == 128
        assert status.embedding_pooling == "cls"
        assert status.embedding_owned is True
        assert status.embedding_pid is not None
        assert status.dataset_count == 2
        assert status.document_count == 2

        # Both datasets now need reindex
        listed = asyncio.run(llm.list_datasets())
        assert all(ds.needs_reindex for ds in listed.datasets)

        # reindex_all rebuilds both datasets
        rebuilt = asyncio.run(llm.reindex_all())
        assert rebuilt.reindexed_datasets == 2
        assert rebuilt.indexed_documents == 2
        assert rebuilt.failed_documents == 0
        assert rebuilt.chunk_count >= 2
        assert all(not ds.needs_reindex for ds in rebuilt.datasets)

        # Old inactive weight can now be deleted through adapter
        deleted_weight = asyncio.run(
            llm.delete_embedding_weight(DeleteEmbeddingWeightRequest(model_id="bge-m3"))
        )
        assert deleted_weight.done is True

        # Active weight deletion raises ServiceError through adapter
        with pytest.raises(ServiceError, match="啟用中"):
            asyncio.run(
                llm.delete_embedding_weight(
                    DeleteEmbeddingWeightRequest(model_id="bge-small-zh-v1.5")
                )
            )

        # Disallowed download raises ServiceError through adapter
        with pytest.raises(ServiceError):
            asyncio.run(
                llm.download_embedding_model(
                    DownloadEmbeddingModelRequest(model_id="https://evil.example/a.gguf")
                )
            )
    finally:
        asyncio.run(llm.close_connections())
        server_v1.close()
        server_v2.close()
    assert spawned[-1].poll() == 0


def test_the_match_threshold_follows_the_embedding_model_unless_configured(monkeypatch):
    monkeypatch.delenv("NOVA_KNOWLEDGE_SIMILARITY_THRESHOLD", raising=False)
    config = KnowledgeConfig.from_environment()
    assert config.threshold_for("bge-m3") == 0.42
    assert config.threshold_for("unmeasured-model") == 0.2
    monkeypatch.setenv("NOVA_KNOWLEDGE_SIMILARITY_THRESHOLD", "0.1")
    assert KnowledgeConfig.from_environment().threshold_for("bge-m3") == 0.1


def test_long_chinese_filename_can_be_archived(tmp_path, embedding_server):
    service = _make_service(tmp_path, embedding_server)
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="展館")))
        doc = asyncio.run(service.create_text_document(CreateTextDocumentRequest(
            dataset_id=ds.id, name="票" * 75 + ".md", content="舊票價",
        )))
        result = asyncio.run(service.update_document(UpdateDocumentRequest(
            dataset_id=ds.id, document_id=doc.id, content="新票價",
        )))
        assert result.name == doc.name
        backup, = (tmp_path / "knowledge" / ".deleted").glob("*.md")
        assert backup.read_text() == "舊票價"
        chunks = asyncio.run(service.get_document_chunks(DocumentChunksQuery(
            dataset_id=ds.id, document_id=doc.id,
        )))
        assert chunks.chunks[0].content == "新票價"
    finally:
        service.close()


@pytest.mark.parametrize("failure", ["archive", "vectors", "registry"])
def test_failed_update_restores_document_and_vectors(tmp_path, embedding_server, monkeypatch, failure):
    service = _make_service(tmp_path, embedding_server)
    original = "展館票價 100 元"
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="展館")))
        doc = asyncio.run(service.create_text_document(CreateTextDocumentRequest(
            dataset_id=ds.id, name="票價.md", content=original,
        )))
        ids = dict(dataset_id=ds.id, document_id=doc.id)
        owner, method = {
            "archive": (service._registry, "archive"),
            "vectors": (service._index.store(32), "write_documents"),
            "registry": (service._registry, "save"),
        }[failure]
        real = getattr(owner, method)

        def fail_once(*args, **kwargs):
            if failure == "registry" and args[0]["datasets"][ds.id].get("index_incomplete"):
                return real(*args, **kwargs)
            monkeypatch.setattr(owner, method, real)
            if failure == "vectors":
                real(*args, **kwargs)
            raise OSError("disk error")

        monkeypatch.setattr(owner, method, fail_once)
        with pytest.raises(KnowledgeError, match="已還原"):
            asyncio.run(service.update_document(UpdateDocumentRequest(
                **ids, name="票價.txt" if failure == "registry" else "票價.md", content="全票 200 元",
            )))
    finally:
        service.close()

    service = _make_service(tmp_path, embedding_server)
    try:
        content = asyncio.run(service.get_document_content(DocumentContentQuery(**ids)))
        assert (content.name, content.content) == ("票價.md", original)
        result = asyncio.run(service.retrieve(RetrievalRequest(question=original, dataset_ids=(ds.id,))))
        assert [item.content for item in result.sources] == [original]
    finally:
        service.close()


def test_partial_reindex_blocks_the_old_model_until_repaired(tmp_path, embedding_server):
    service = _make_service(tmp_path, embedding_server)
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="展館")))
        for name in ("A", "B"):
            doc = asyncio.run(service.create_text_document(CreateTextDocumentRequest(
                dataset_id=ds.id, name=name + ".md", content=name + " 館導覽",
            )))
    finally:
        service.close()
    missing = tmp_path / "knowledge" / "files" / ds.id / f"{doc.id}.md"
    missing.rename(tmp_path / "held.md")
    service = _make_service(tmp_path, embedding_server, model="other", dim=32)
    try:
        result = asyncio.run(service.reindex_dataset(ReindexDatasetRequest(dataset_id=ds.id)))
        assert (result.indexed_documents, result.failed_documents) == (1, 1)
    finally:
        service.close()
    service = _make_service(tmp_path, embedding_server)
    try:
        assert asyncio.run(service.list_datasets()).datasets[0].needs_reindex
        query = RetrievalRequest(question="A 館導覽", dataset_ids=(ds.id,))
        with pytest.raises(KnowledgeError, match="重建索引"):
            asyncio.run(service.retrieve(query))
        (tmp_path / "held.md").rename(missing)
        assert asyncio.run(service.reindex_all()).indexed_documents == 2
        assert asyncio.run(service.retrieve(query)).status == "matched"
    finally:
        service.close()
