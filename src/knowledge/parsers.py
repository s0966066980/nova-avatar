# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Document parsing and bounded chunk splitting for local knowledge indexing."""
from __future__ import annotations

import io
import re
from pathlib import Path

from docx import Document as DocxDocument
from haystack import Document
from haystack.components.preprocessors import DocumentSplitter
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".docx"})

# Strictly under a 2048-token embedding context even for dense CJK text.
MAX_SPLIT_CHARS = 1000
SPLIT_OVERLAP_CHARS = 120
# Tokens reserved for special tokens such as [CLS]/[SEP]; see max_chars_for_context.
_CONTEXT_RESERVED_TOKENS = 48
_MIN_SPLIT_CHARS = 64

_BOUNDARY_CHARS = frozenset("。！？；.!?; \n\t")


class DocumentParseError(RuntimeError):
    """Raised when an uploaded file cannot be parsed or has an unsupported format."""


def normalize_filename(filename: str) -> tuple[str, str]:
    """Return a safe display basename and lowercase extension, or raise DocumentParseError."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", (filename or "").strip())
    base = Path(cleaned).name
    if not base or base in {".", ".."}:
        raise DocumentParseError("檔案名稱無效")
    ext = Path(base).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        supported = "、".join(sorted(SUPPORTED_EXTENSIONS))
        raise DocumentParseError(f"不支援的檔案格式（僅支援 {supported}）")
    return base, ext


def parse_document_bytes(filename: str, data: bytes) -> str:
    """Extract plain text from a supported document's raw bytes."""
    _, ext = normalize_filename(filename)
    if ext in {".txt", ".md"}:
        return _decode_text(data)
    if ext == ".pdf":
        return _parse_pdf(data)
    if ext == ".docx":
        return _parse_docx(data)
    raise DocumentParseError(f"不支援的檔案格式：{ext}")


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return data.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace").strip()


def _parse_pdf(data: bytes) -> str:
    from src.utils.pdf_lock import PDF_LOCK

    pdf = None
    try:
        try:
            import pypdfium2 as pdfium

            with PDF_LOCK:
                pdf = pdfium.PdfDocument(data)
                try:
                    pages: list[str] = []
                    for idx in range(len(pdf)):
                        page = pdf[idx]
                        textpage = None
                        try:
                            textpage = page.get_textpage()
                            extracted = (textpage.get_text_range() or "").strip()
                            if extracted:
                                pages.append(extracted)
                        finally:
                            if textpage is not None:
                                textpage.close()
                            page.close()
                finally:
                    pdf.close()
                    pdf = None
        except ImportError:
            reader = PdfReader(io.BytesIO(data))
            pages = [
                extracted
                for page in reader.pages
                if (extracted := (page.extract_text() or "").strip())
            ]
    except Exception as exc:
        raise DocumentParseError(f"PDF 解析失敗：{type(exc).__name__}") from exc
    finally:
        if pdf is not None:
            with PDF_LOCK:
                pdf.close()
    return "\n\n".join(pages).strip()


def _parse_docx(data: bytes) -> str:
    try:
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        doc = DocxDocument(io.BytesIO(data))
        parts: list[str] = []
        for child in doc.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                text = Paragraph(child, doc).text.strip()
                if text:
                    parts.append(text)
            elif tag == "tbl":
                for row in Table(child, doc).rows:
                    cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
    except Exception as exc:
        raise DocumentParseError(f"DOCX 解析失敗：{type(exc).__name__}") from exc
    return "\n\n".join(parts).strip()


def max_chars_for_context(context_size: int) -> int:
    """Largest chunk, in characters, that fits an embedding context of ``context_size`` tokens.

    Budgets two tokens per character so dense CJK text fits any tokenizer; a
    2048-token context gives ``MAX_SPLIT_CHARS``, and larger contexts keep it.
    """
    budget = (int(context_size) - _CONTEXT_RESERVED_TOKENS) // 2
    return max(_MIN_SPLIT_CHARS, min(MAX_SPLIT_CHARS, budget))


def split_text_bounded(
    text: str,
    *,
    max_chars: int = MAX_SPLIT_CHARS,
    overlap: int = SPLIT_OVERLAP_CHARS,
) -> list[str]:
    """Split text into chunks strictly <= ``max_chars`` with optional overlap.

    Designed for mixed CJK and English text without relying on whitespace;
    pick ``max_chars`` with ``max_chars_for_context`` for the embedding model.
    """
    normalized = re.sub(r"\r\n?", "\n", text).strip()
    if not normalized:
        return []
    if len(normalized) <= max_chars:
        return [normalized]

    step_overlap = max(0, min(overlap, max_chars // 3))
    chunks: list[str] = []
    start = 0
    total = len(normalized)
    while start < total:
        end = min(start + max_chars, total)
        if end < total:
            floor = start + max_chars // 2
            split_at = -1
            para = normalized.rfind("\n\n", floor, end)
            if para != -1:
                split_at = para + 2
            else:
                for pos in range(end - 1, floor - 1, -1):
                    if normalized[pos] in _BOUNDARY_CHARS:
                        split_at = pos + 1
                        break
            if split_at > start:
                end = split_at
        piece = normalized[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= total:
            break
        start = max(start + 1, end - step_overlap)
    return chunks


def build_document_splitter(
    *,
    max_chars: int = MAX_SPLIT_CHARS,
    overlap: int = SPLIT_OVERLAP_CHARS,
) -> DocumentSplitter:
    """Create a Haystack ``DocumentSplitter`` whose chunks are at most ``max_chars``."""
    return DocumentSplitter(
        split_by="function",
        splitting_function=lambda content: split_text_bounded(
            content, max_chars=max_chars, overlap=overlap
        ),
        skip_empty_documents=True,
    )


def split_document(
    text: str,
    *,
    meta: dict[str, object],
    max_chars: int = MAX_SPLIT_CHARS,
    overlap: int = SPLIT_OVERLAP_CHARS,
) -> list[Document]:
    """Split plain text into Haystack ``Document`` chunks carrying ``meta``."""
    splitter = build_document_splitter(max_chars=max_chars, overlap=overlap)
    result = splitter.run(documents=[Document(content=text, meta=dict(meta))])
    return list(result.get("documents") or [])
