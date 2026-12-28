# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Chunk sizes follow the active embedding model's context window."""
from __future__ import annotations

import time
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document as DocxDocument
from haystack import Document

from nova_llm.knowledge.config import KnowledgeConfig
from nova_llm.knowledge.embedding import ChunkEmbedder
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig
from nova_llm.knowledge.parsers import MAX_SPLIT_CHARS, parse_document_bytes, split_by_heading

pytestmark = pytest.mark.llm

# No whitespace or punctuation, so only the length bound decides where to split.
DENSE_CJK = "國立台灣博物館展示自然史與人文典藏資料" * 200


class _RecordingEmbedder:
    def __init__(self, dim: int) -> None:
        self.dim = dim
        self.inputs: list[str] = []

    def run(self, documents: list[Document]) -> dict[str, list[Document]]:
        self.inputs.extend(doc.content or "" for doc in documents)
        for doc in documents:
            doc.embedding = [0.0] * self.dim
        return {"documents": documents}


def _embed(tmp_path: Path, context_size: int) -> list[str]:
    emb = ActiveEmbeddingConfig(
        model_id="m", dim=4, pooling="cls", context_size=context_size,
        url="http://127.0.0.1:1/v1", owned=False, pid=None,
    )
    embedder = ChunkEmbedder(KnowledgeConfig(storage_dir=tmp_path), index=None)  # type: ignore[arg-type]
    recorder = _RecordingEmbedder(emb.dim)
    embedder.document_embedder = lambda _emb: recorder  # type: ignore[method-assign]
    embedder.embed_chunks(
        dataset_id="ds", document_id="doc", document_name="long.txt", text=DENSE_CJK, emb=emb
    )
    return recorder.inputs


def test_small_context_model_gets_chunks_that_fit_its_window(tmp_path: Path) -> None:
    # BERT-style Chinese tokenizers spend one token per character plus [CLS]/[SEP].
    chunks = _embed(tmp_path, context_size=512)

    assert chunks
    assert max(len(chunk) for chunk in chunks) < 512 // 2


def test_default_context_keeps_the_existing_chunk_size(tmp_path: Path) -> None:
    chunks = _embed(tmp_path, context_size=2048)

    assert max(len(chunk) for chunk in chunks) == MAX_SPLIT_CHARS


def test_a_whole_indexed_chunk_reaches_the_model():
    from nova_llm.knowledge.parsers import MAX_SPLIT_CHARS
    from nova_llm.knowledge.text_rules import retrieval_prompt

    chunk = "票" * (MAX_SPLIT_CHARS - 1) + "尾"
    assert chunk in retrieval_prompt([{"document_name": "票價", "content": chunk}])


def test_each_section_is_a_chunk_that_names_its_headings():
    text = "# 展館\r\n歡迎。\r\n## 票價\r\n全票 280 元。\r\n### 團體 ##\r\n八折。\r\n## 交通\r\n三號出口。"

    assert split_by_heading(text) == [
        "展館\n歡迎。",
        "展館 > 票價\n全票 280 元。",
        "展館 > 票價 > 團體\n八折。",
        "展館 > 交通\n三號出口。",
    ]


def test_a_long_section_repeats_its_heading_within_the_length_bound():
    chunks = split_by_heading(f"## 票價\n{DENSE_CJK}", max_chars=200, overlap=20)

    assert len(chunks) > 1
    assert all(chunk.startswith("票價\n") and len(chunk) <= 200 for chunk in chunks)


def test_an_oversized_heading_leaves_room_for_its_text():
    chunks = split_by_heading(f"# {'長' * 900}\n內文", max_chars=200)

    assert [chunk.endswith("\n內文") and len(chunk) <= 200 for chunk in chunks] == [True]


@pytest.mark.parametrize("text", ["沒有標題的內文", "#標籤 不是標題", "# 只有標題\n## 另一個標題"])
def test_text_without_sections_is_kept_whole(text):
    assert split_by_heading(text) == [text]


def test_a_heading_keeps_a_hash_that_belongs_to_its_text():
    assert split_by_heading("## 學 C#\n甲\n## 票價 ##\n乙") == ["學 C#\n甲", "票價\n乙"]


def test_huge_headings_are_split_in_linear_time_and_memory():
    # The first line once backtracked quadratically; the second was copied into every section.
    text = "# a" + " #" * 200_000 + "x\n# " + "長" * 200_000 + "\n" + "## 節\n內文\n" * 500
    started = time.perf_counter()
    chunks = split_by_heading(text)

    assert time.perf_counter() - started < 2
    assert len(chunks) == 500 and max(map(len, chunks)) <= MAX_SPLIT_CHARS


def test_a_comment_in_a_code_block_is_not_a_heading():
    assert split_by_heading("## 安裝\n```\n# 註解\nrun\n```") == ["安裝\n```\n# 註解\nrun\n```"]


def test_word_headings_split_like_markdown_ones():
    document = DocxDocument()
    document.add_heading("展館手冊", level=0)
    document.add_heading("票價", level=1)
    document.add_paragraph("全票 280 元。")
    data = BytesIO()
    document.save(data)

    assert split_by_heading(parse_document_bytes("手冊.docx", data.getvalue())) == [
        "展館手冊 > 票價\n全票 280 元。"]


def test_word_tables_stay_under_their_own_headings():
    doc = DocxDocument()
    doc.add_heading("展館票價", 1)
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "全票 100 元"
    doc.add_heading("接駁車", 1)
    doc.add_paragraph("免費搭乘")
    data = BytesIO()
    doc.save(data)
    text = parse_document_bytes("導覽.docx", data.getvalue())
    assert split_by_heading(text) == ["展館票價\n全票 100 元", "接駁車\n免費搭乘"]
