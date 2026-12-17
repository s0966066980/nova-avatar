# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Recycle-bin names produced by ``KnowledgeRegistry.archive``."""
from __future__ import annotations

from pathlib import Path

import pytest

from nova_llm.knowledge import registry as registry_module
from nova_llm.knowledge.config import KnowledgeConfig
from nova_llm.knowledge.registry import KnowledgeRegistry

pytestmark = pytest.mark.llm

STAMP = "20261205T000000Z"


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> KnowledgeRegistry:
    monkeypatch.setattr(registry_module, "utc_trash_stamp", lambda: STAMP)
    monkeypatch.setattr(registry_module, "uuid4", lambda: type("U", (), {"hex": "abcdef123456"})())
    return KnowledgeRegistry(KnowledgeConfig(storage_dir=tmp_path / "knowledge"))


def _file(tmp_path: Path, name: str, text: str = "x") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_archive_without_name_keeps_file_suffix_and_disambiguates(
    registry: KnowledgeRegistry, tmp_path: Path
) -> None:
    first = registry.archive(_file(tmp_path, "a.txt"), "doc1")
    second = registry.archive(_file(tmp_path, "b.txt"), "doc1")

    assert first.name == f"{STAMP}-doc1.txt"
    assert second.name == f"{STAMP}-doc1-abcdef.txt"


def test_archive_directory_has_no_suffix(registry: KnowledgeRegistry, tmp_path: Path) -> None:
    folder = tmp_path / "ds.d"
    folder.mkdir()

    assert registry.archive(folder, "ds1").name == f"{STAMP}-ds1"


def test_archive_with_name_sanitizes_and_disambiguates(
    registry: KnowledgeRegistry, tmp_path: Path
) -> None:
    first = registry.archive(_file(tmp_path, "a.md"), "doc1", name="報告/v1.md", copy=True)
    second = registry.archive(_file(tmp_path, "b.md"), "doc1", name="報告/v1.md")

    assert first.name == f"{STAMP}-doc1-報告_v1.md"
    assert second.name == f"{STAMP}-doc1-abcdef-報告_v1.md"
    assert (tmp_path / "a.md").exists()
    assert not (tmp_path / "b.md").exists()
