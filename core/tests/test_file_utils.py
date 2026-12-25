# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Atomic writes and the shared recycle-bin move."""
import os
import stat

import pytest

from nova_core.utils import files

pytestmark = pytest.mark.runtime


def test_atomic_write_creates_parents_and_replaces_content(tmp_path):
    target = tmp_path / "a" / "b.txt"
    files.atomic_write_text(target, "one")
    files.atomic_write_text(target, "two")
    assert target.read_text(encoding="utf-8") == "two"
    assert [p.name for p in target.parent.iterdir()] == ["b.txt"]


def test_atomic_write_sets_the_mode_before_the_data_lands(tmp_path, monkeypatch):
    target = tmp_path / "secret.env"
    target.write_text("KEY=0\n", encoding="utf-8")
    target.chmod(0o644)
    real_open, created = os.open, []

    def spy(path, flags, mode=0o777, **kwargs):
        descriptor = real_open(path, flags, mode, **kwargs)
        created.append(stat.S_IMODE(os.fstat(descriptor).st_mode))
        return descriptor

    monkeypatch.setattr(files.os, "open", spy)
    umask = os.umask(0)
    try:
        files.atomic_write_text(target, "KEY=1\n", mode=0o600)
    finally:
        os.umask(umask)
    assert created == [0o600]
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600


def test_a_failed_write_keeps_the_old_file_and_leaves_no_temporary(tmp_path, monkeypatch):
    target = tmp_path / "state.json"
    files.atomic_write_text(target, "old")

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(files.os, "replace", boom)
    with pytest.raises(OSError):
        files.atomic_write_text(target, "new")
    assert target.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_move_to_trash_keeps_the_content_and_never_overwrites(tmp_path):
    trash = tmp_path / ".deleted"
    first = tmp_path / "voice"
    first.mkdir()
    (first / "weights").write_text("w", encoding="utf-8")
    moved = files.move_to_trash(first, trash, name="voice-1")
    assert not first.exists()
    assert (moved / "weights").read_text(encoding="utf-8") == "w"
    second = tmp_path / "voice"
    second.mkdir()
    again = files.move_to_trash(second, trash, name="voice-1")
    assert again != moved and again.parent == trash and moved.exists()


def test_expired_trash_entries_lists_only_entries_past_the_retention(tmp_path):
    trash = tmp_path / ".deleted"
    (trash / "recent").mkdir(parents=True)
    now = trash.stat().st_ctime
    assert files.expired_trash_entries(trash, 30, now=now) == []
    later = now + 45 * 86400
    assert files.expired_trash_entries(trash, 30, now=later) == [trash / "recent"]
    assert files.expired_trash_entries(tmp_path / "missing", 30) == []
