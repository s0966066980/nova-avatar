# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Document parsing and bounded chunk splitting for local knowledge indexing."""
from __future__ import annotations

import io
import re
from pathlib import Path

from docx import Document as DocxDocument
from docx.text.paragraph import Paragraph
from haystack import Document
from haystack.components.preprocessors import DocumentSplitter
from pypdf import PdfReader


SUPPORTED_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".docx"})

# Measured 2026-12-25 with bge-m3 on text without headings: at 1000 characters a chunk mixes
# topics and scores too low to match 5 of 33 questions, at 500 it misses 1.
MAX_SPLIT_CHARS = 500
SPLIT_OVERLAP_CHARS = 60
# Tokens reserved for special tokens such as [CLS]/[SEP]; see max_chars_for_context.
_CONTEXT_RESERVED_TOKENS = 48
_MIN_SPLIT_CHARS = 64

_BOUNDARY_CHARS = frozenset("。！？；.!?; \n\t")
_HEADING = re.compile(r"(#{1,6})[ \t]+(\S.*)")
_CODE_FENCE = re.compile(r"\s*(```|~~~)")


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
    try:
        reader = PdfReader(io.BytesIO(data))
        pages: list[str] = []
        for page in reader.pages:
            extracted = (page.extract_text() or "").strip()
            if extracted:
                pages.append(extracted)
    except Exception as exc:
        raise DocumentParseError(f"PDF 解析失敗：{type(exc).__name__}") from exc
    return "\n\n".join(pages).strip()


def _docx_heading_level(paragraph) -> int:
    """The Markdown level of a Word heading paragraph, 0 for body text."""
    style = paragraph.style.name if paragraph.style is not None else ""
    if style == "Title":
        return 1
    match = re.fullmatch(r"Heading ([1-9])", style or "")
    return min(int(match[1]) + 1, 6) if match else 0


def _parse_docx(data: bytes) -> str:
    try:
        doc = DocxDocument(io.BytesIO(data))
        parts: list[str] = []
        for block in doc.iter_inner_content():
            if isinstance(block, Paragraph):
                text = block.text.strip()
                if text:
                    level = _docx_heading_level(block)
                    parts.append(f"{'#' * level} {text}" if level else text)
                continue
            for row in block.rows:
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
            # Prefer a natural paragraph, sentence or word boundary in the second half.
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
        next_start = max(start + 1, end - step_overlap)
        start = next_start
    return chunks


def _heading(line: str) -> tuple[int, str] | None:
    """The level and text of a Markdown heading line, else ``None``."""
    match = _HEADING.fullmatch(line)
    if match is None:
        return None
    text = match[2].rstrip()
    # A closing run of # is decoration only after a space ("C#" keeps its own).
    unclosed = text.rstrip("#")
    if unclosed != text and unclosed[-1:] in ("", " ", "\t"):
        text = unclosed.rstrip()
    return (len(match[1]), text) if text else None


def split_by_heading(
    text: str,
    *,
    max_chars: int = MAX_SPLIT_CHARS,
    overlap: int = SPLIT_OVERLAP_CHARS,
) -> list[str]:
    """Split at Markdown headings so that each chunk keeps to one topic.

    Every chunk starts with its heading path (``title > section``), so a passage
    still names its subject; a long section is split again within ``max_chars``.
    Text without headings is split by length alone.
    """
    sections: list[tuple[str, list[str]]] = [("", [])]
    path: list[tuple[int, str]] = []
    fenced = False
    # A heading longer than a third of the chunk would crowd out its text. Cut here, before
    # it is stored, so that a huge heading is not copied into every section below it.
    title_chars = max_chars // 3
    for line in re.sub(r"\r\n?", "\n", text).split("\n"):
        if _CODE_FENCE.match(line):
            fenced = not fenced
        heading = None if fenced else _heading(line)
        if heading is None:
            sections[-1][1].append(line)
            continue
        level, name = heading
        path = [item for item in path if item[0] < level] + [(level, name[:title_chars])]
        sections.append((" > ".join(item[1] for item in path)[:title_chars], []))

    chunks: list[str] = []
    for title, lines in sections:
        prefix = f"{title}\n" if title else ""
        chunks += [prefix + piece for piece in split_text_bounded(
            "\n".join(lines), max_chars=max_chars - len(prefix), overlap=overlap)]
    # Headings alone still hold the only text there is.
    return chunks or split_text_bounded(text, max_chars=max_chars, overlap=overlap)


def build_document_splitter(
    *,
    max_chars: int = MAX_SPLIT_CHARS,
    overlap: int = SPLIT_OVERLAP_CHARS,
) -> DocumentSplitter:
    """Create a Haystack ``DocumentSplitter`` whose chunks are at most ``max_chars``."""
    return DocumentSplitter(
        split_by="function",
        splitting_function=lambda content: split_by_heading(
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
