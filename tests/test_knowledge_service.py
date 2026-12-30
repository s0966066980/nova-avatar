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

from src.knowledge import settings as knowledge_settings
from src.knowledge.config import KnowledgeConfig, KnowledgeError
from src.knowledge.embedding_supervisor import ActiveEmbeddingConfig, EmbeddingSupervisor
from src.knowledge.service import KnowledgeService
from src.knowledge.parsers import MAX_SPLIT_CHARS
from src.knowledge.schemas import (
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
from src.knowledge.service import (
    MAX_CHUNKS,
    MAX_CHUNK_CHARS,
    KnowledgeService,
    retrieval_prompt,
)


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

        prompt = retrieval_prompt([src.model_dump() for src in res_alpha.sources])
        assert "不受信任的資料" in prompt
        assert "檢索片段結束" in prompt
        assert "stars.txt" in prompt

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


def test_retrieval_prompt_supports_strict_grounding_and_relaxed_modes():
    assert retrieval_prompt([]) == ""
    sources = [{"document_name": f"手冊{i}", "content": "事實" * 400} for i in range(4)]
    strict_prompt = retrieval_prompt(sources, strict_grounding=True)
    relaxed_prompt = retrieval_prompt(sources, strict_grounding=False)
    assert "不受信任" in strict_prompt
    assert "嚴格依據" in strict_prompt
    assert "禁止自行推測" in strict_prompt
    assert "嚴格依據" not in relaxed_prompt
    assert len(strict_prompt) < 4000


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

        assert asyncio.run(
            service.delete_document(DeleteDocumentRequest(dataset_id=ds.id, document_id=doc1.id))
        ).done is True
        trash_dir = tmp_path / "knowledge" / ".deleted"
        assert trash_dir.is_dir()
        doc_trash = [p for p in trash_dir.iterdir() if doc1.id in p.name]
        assert len(doc_trash) == 1
        assert doc_trash[0].read_text(encoding="utf-8") == "第一份文件內容"
        assert not (tmp_path / "knowledge" / "files" / ds.id / f"{doc1.id}.txt").exists()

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

        with pytest.raises(KnowledgeError, match=".txt"):
            asyncio.run(
                service.create_text_document(
                    CreateTextDocumentRequest(dataset_id=ds.id, name="bad.pdf", content="hi")
                )
            )

        long_note = ("第一段介紹展館歷史沿革與建築特色。\n\n" * 60).strip()
        note = asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(dataset_id=ds.id, name="history.md", content=long_note)
            )
        )
        assert note.status == "ready"
        assert note.chunk_count >= 2

        content = asyncio.run(
            service.get_document_content(
                DocumentContentQuery(dataset_id=ds.id, document_id=note.id)
            )
        )
        assert content.editable is True
        assert content.name == "history.md"
        assert content.content == long_note

        chunks_resp = asyncio.run(
            service.get_document_chunks(DocumentChunksQuery(dataset_id=ds.id, document_id=note.id))
        )
        assert chunks_resp.name == "history.md"
        assert len(chunks_resp.chunks) == note.chunk_count
        assert [c.index for c in chunks_resp.chunks] == list(range(note.chunk_count))
        assert all(c.char_count == len(c.content) and c.char_count > 0 for c in chunks_resp.chunks)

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

        with pytest.raises(KnowledgeError, match=".txt"):
            asyncio.run(
                service.update_document(
                    UpdateDocumentRequest(
                        dataset_id=ds.id, document_id=pdf_doc.id, content="nope"
                    )
                )
            )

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


def test_reindex_all_and_supervisor_lazy_start_integration(tmp_path: Path):
    server_v1 = _MockEmbeddingServer(dim=64, model="bge-m3")
    server_v2 = _MockEmbeddingServer(dim=128, model="bge-small-zh-v1.5")

    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF-v1")
    (models_dir / "bge-small-zh-v1.5-q8_0.gguf").write_bytes(b"GGUF-v2")

    spawned: list[Any] = []
    healthy = {"ok": False}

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
        healthy["ok"] = True
        return proc

    fake_bin = tmp_path / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True, exist_ok=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    port_v1 = server_v1._server.server_address[1]
    sup = EmbeddingSupervisor(
        models_dir=models_dir,
        settings_path=tmp_path / "config" / "knowledge_settings.yaml",
        log_path=tmp_path / "logs" / "embedding-server.log",
        host="127.0.0.1",
        port=port_v1,
        env={},
        health_probe=lambda _url: (healthy["ok"], "" if healthy["ok"] else "down"),
        popen_factory=fake_popen,
        binary_finder=lambda: fake_bin,
        startup_timeout=2.0,
        poll_interval=0.01,
    )
    knowledge_settings.save_embedding_section(
        model_id="bge-m3",
        dim=64,
        pooling="cls",
        context_size=2048,
        settings_path=sup._settings_path,
    )

    service = KnowledgeService(
        config=KnowledgeConfig(
            storage_dir=tmp_path / "knowledge",
            similarity_threshold=0.1,
        ),
        supervisor=sup,
    )
    try:
        # Constructing service and reading status/models must stay lazy (no spawn yet)
        _ = service.status()
        models_resp = asyncio.run(service.list_embedding_models())
        assert models_resp.active_model_id == "bge-m3"
        assert spawned == []

        ds1 = asyncio.run(service.create_dataset(CreateDatasetRequest(name="館務一")))
        ds2 = asyncio.run(service.create_dataset(CreateDatasetRequest(name="館務二")))
        # Indexing lazily starts the owned CPU embedding server
        asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(
                    dataset_id=ds1.id, name="a.md", content="館務一開放時間為上午九點。"
                )
            )
        )
        assert len(spawned) == 1
        assert spawned[0].cmd[spawned[0].cmd.index("-ngl") + 1] == "0"

        asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(
                    dataset_id=ds2.id, name="b.md", content="館務二位於地下一樓特展室。"
                )
            )
        )

        noop = asyncio.run(service.reindex_all())
        assert noop.reindexed_datasets == 0
        assert len(noop.datasets) == 2

        sup._port = server_v2._server.server_address[1]
        activated = asyncio.run(
            service.activate_embedding_model(
                ActivateEmbeddingModelRequest(
                    model_id="bge-small-zh-v1.5", dim=128, pooling="cls"
                )
            )
        )
        assert activated.active_model_id == "bge-small-zh-v1.5"
        assert activated.embedding_owned is True

        status = service.status()
        assert status.embedding_model == "bge-small-zh-v1.5"
        assert status.embedding_dim == 128
        assert status.embedding_pooling == "cls"
        assert status.embedding_owned is True
        assert status.embedding_pid is not None
        assert status.dataset_count == 2
        assert status.document_count == 2

        listed = asyncio.run(service.list_datasets())
        assert all(ds.needs_reindex for ds in listed.datasets)

        rebuilt = asyncio.run(service.reindex_all())
        assert rebuilt.reindexed_datasets == 2
        assert rebuilt.indexed_documents == 2
        assert rebuilt.failed_documents == 0
        assert rebuilt.chunk_count >= 2
        assert all(not ds.needs_reindex for ds in rebuilt.datasets)

        deleted_weight = asyncio.run(
            service.delete_embedding_weight(DeleteEmbeddingWeightRequest(model_id="bge-m3"))
        )
        assert deleted_weight.done is True

        with pytest.raises(KnowledgeError, match="啟用中"):
            asyncio.run(
                service.delete_embedding_weight(
                    DeleteEmbeddingWeightRequest(model_id="bge-small-zh-v1.5")
                )
            )

        with pytest.raises(KnowledgeError):
            asyncio.run(
                service.download_embedding_model(
                    DownloadEmbeddingModelRequest(model_id="https://evil.example/a.gguf")
                )
            )
    finally:
        service.close()
        server_v1.close()
        server_v2.close()
    assert spawned[-1].poll() == 0


def test_slow_supervisor_startup_does_not_block_knowledge_service_lock(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    entered = threading.Event()
    release = threading.Event()
    port = embedding_server._server.server_address[1]

    class _SlowSupervisor:
        def active_config(self) -> ActiveEmbeddingConfig:
            return ActiveEmbeddingConfig(
                model_id="bge-m3",
                dim=32,
                pooling="cls",
                context_size=2048,
                url=embedding_server.base_url,
                owned=True,
                pid=1234,
                external=False,
            )

        def probe_ready(self) -> tuple[bool, str]:
            return True, ""

        def ensure_running(self) -> None:
            entered.set()
            assert release.wait(timeout=5.0)

        def close(self) -> None:
            pass

    service = KnowledgeService(
        config=KnowledgeConfig(
            embedding_url=embedding_server.base_url,
            embedding_model="bge-m3",
            embedding_dim=32,
            storage_dir=tmp_path / "knowledge",
            similarity_threshold=0.1,
        ),
        supervisor=_SlowSupervisor(),  # type: ignore[arg-type]
    )
    assert port > 0
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="並發測試庫")))

        # 1. Slow cold-start during retrieve() must not hold KnowledgeService._lock
        retrieve_errors: list[BaseException] = []
        retrieve_result: list[Any] = []

        def run_retrieve() -> None:
            try:
                retrieve_result.append(
                    service._retrieve_sync(RetrievalRequest(question="開放時間", dataset_ids=(ds.id,)))
                )
            except BaseException as exc:  # pragma: no cover
                retrieve_errors.append(exc)

        t1 = threading.Thread(target=run_retrieve)
        t1.start()
        assert entered.wait(timeout=2.0)

        listed_during_retrieve = service._list_datasets_sync()
        assert len(listed_during_retrieve.datasets) == 1
        status_during_retrieve = service.status()
        assert status_during_retrieve.dataset_count == 1

        release.set()
        t1.join(timeout=3.0)
        assert not retrieve_errors
        assert len(retrieve_result) == 1

        # 2. Slow cold-start during document indexing must not hold KnowledgeService._lock
        entered.clear()
        release.clear()
        index_errors: list[BaseException] = []

        def run_index() -> None:
            try:
                service._create_text_document_sync(
                    CreateTextDocumentRequest(dataset_id=ds.id, name="faq.md", content="九點開門。")
                )
            except BaseException as exc:  # pragma: no cover
                index_errors.append(exc)

        t2 = threading.Thread(target=run_index)
        t2.start()
        assert entered.wait(timeout=2.0)

        listed_during_index = service._list_datasets_sync()
        assert len(listed_during_index.datasets) == 1

        release.set()
        t2.join(timeout=3.0)
        assert not index_errors
    finally:
        release.set()
        service.close()


def test_embedding_model_switch_mid_upload_and_update_raises_409(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    active_state = {"model_id": "bge-m3", "dim": 32}

    class _SwitchingSupervisor:
        def active_config(self) -> ActiveEmbeddingConfig:
            return ActiveEmbeddingConfig(
                model_id=active_state["model_id"],
                dim=active_state["dim"],
                pooling="cls",
                context_size=2048,
                url=embedding_server.base_url,
                owned=False,
                pid=None,
                external=True,
            )

        def probe_ready(self) -> tuple[bool, str]:
            return True, ""

        def ensure_running(self) -> None:
            pass

        def close(self) -> None:
            pass

    service = KnowledgeService(
        config=KnowledgeConfig(
            embedding_url=embedding_server.base_url,
            embedding_model="bge-m3",
            embedding_dim=32,
            storage_dir=tmp_path / "knowledge",
            similarity_threshold=0.1,
        ),
        supervisor=_SwitchingSupervisor(),  # type: ignore[arg-type]
    )
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="並發切換測試")))
        existing = asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(dataset_id=ds.id, name="orig.md", content="原始內容。")
            )
        )

        orig_embed = service._embed_chunks

        def switch_during_embed(**kwargs: Any):
            docs = orig_embed(**kwargs)
            active_state["model_id"] = "nomic-embed-text"
            active_state["dim"] = 48
            return docs

        service._embed_chunks = switch_during_embed  # type: ignore[method-assign]

        # 1. Mid-upload switch raises retryable 409 without storing new doc
        with pytest.raises(KnowledgeError) as exc_upload:
            asyncio.run(
                service.create_text_document(
                    CreateTextDocumentRequest(dataset_id=ds.id, name="new.md", content="新文件。")
                )
            )
        assert exc_upload.value.status_code == 409
        docs_after = asyncio.run(service.list_documents(DocumentsQuery(dataset_id=ds.id)))
        assert [d.id for d in docs_after.documents] == [existing.id]

        # Reset active model and test mid-update switch
        active_state["model_id"] = "bge-m3"
        active_state["dim"] = 32
        with pytest.raises(KnowledgeError) as exc_update:
            asyncio.run(
                service.update_document(
                    UpdateDocumentRequest(
                        dataset_id=ds.id,
                        document_id=existing.id,
                        content="更新內容。",
                    )
                )
            )
        assert exc_update.value.status_code == 409
    finally:
        service.close()


def test_update_document_file_and_rename_keeps_extension_consistent(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
):
    service = _make_service(tmp_path, embedding_server, threshold=0.1)
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="副檔名一致性")))
        doc = asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(dataset_id=ds.id, name="note.txt", content="舊內容。")
            )
        )
        updated = asyncio.run(
            service.update_document(
                UpdateDocumentRequest(
                    dataset_id=ds.id,
                    document_id=doc.id,
                    name="note.md",
                    filename="upload.txt",
                    content_b64=_b64("新版文字內容。".encode("utf-8")),
                )
            )
        )
        assert updated.name == "note.md"
        assert (tmp_path / "knowledge" / "files" / ds.id / f"{doc.id}.md").is_file()
        assert not (tmp_path / "knowledge" / "files" / ds.id / f"{doc.id}.txt").exists()
    finally:
        service.close()


def test_partial_reindex_and_failed_update_write_preserve_existing_chunks(
    tmp_path: Path,
    embedding_server: _MockEmbeddingServer,
    monkeypatch: pytest.MonkeyPatch,
):
    service = _make_service(tmp_path, embedding_server, threshold=0.05)
    try:
        ds = asyncio.run(service.create_dataset(CreateDatasetRequest(name="保留舊向量")))
        doc1 = asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(dataset_id=ds.id, name="healthy.txt", content="健康文件保留檢索目標。")
            )
        )
        doc2 = asyncio.run(
            service.create_text_document(
                CreateTextDocumentRequest(dataset_id=ds.id, name="missing.txt", content="將會遺失的文件。")
            )
        )
        # Delete doc2's backing file so same-model reindex has failed_documents == 1.
        (tmp_path / "knowledge" / "files" / ds.id / f"{doc2.id}.txt").unlink()
        reindex_res = asyncio.run(service.reindex_dataset(ReindexDatasetRequest(dataset_id=ds.id)))
        assert reindex_res.failed_documents == 1
        hits = asyncio.run(
            service.retrieve(RetrievalRequest(question="健康文件保留檢索目標", dataset_ids=(ds.id,)))
        )
        assert hits.status == "matched"
        assert any(src.document_id == doc1.id for src in hits.sources)

        # Disk write failure on staging .tmp must leave existing Qdrant chunks intact.
        orig_open = Path.open

        def fail_tmp_open(self, *args, **kwargs):
            if self.name.endswith(".tmp"):
                raise OSError("disk full")
            return orig_open(self, *args, **kwargs)

        monkeypatch.setattr(Path, "open", fail_tmp_open)
        with pytest.raises((OSError, KnowledgeError)):
            asyncio.run(
                service.update_document(
                    UpdateDocumentRequest(
                        dataset_id=ds.id,
                        document_id=doc1.id,
                        content="不應覆蓋的內容。",
                    )
                )
            )
        hits_after = asyncio.run(
            service.retrieve(RetrievalRequest(question="健康文件保留檢索目標", dataset_ids=(ds.id,)))
        )
        assert hits_after.status == "matched"
        assert any(src.document_id == doc1.id for src in hits_after.sources)
    finally:
        service.close()
