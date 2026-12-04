# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Crash-safe file writes and the shared ``.deleted`` recycle-bin move.

Every layer may import this module (``nova_core.utils`` is the shared leaf).
"""
from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

TRASH_DIR = ".deleted"


def atomic_write_bytes(path: os.PathLike[str] | str, data: bytes, *, mode: int | None = None,
                       fsync: bool = True) -> None:
    """Replace ``path`` with ``data`` so a reader sees the old or the new file, never a mix.

    The data is written to a temporary file in the same directory, flushed and
    renamed into place. ``mode`` sets the permission bits before any data is
    written (for example ``0o600`` for a secret). Missing parent directories are
    created, and the temporary file is removed when anything fails.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            if mode is not None:
                os.fchmod(handle.fileno(), mode)
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


def atomic_write_text(path: os.PathLike[str] | str, text: str, *, mode: int | None = None,
                      fsync: bool = True, encoding: str = "utf-8") -> None:
    """``atomic_write_bytes`` for text."""
    atomic_write_bytes(path, text.encode(encoding), mode=mode, fsync=fsync)


def utc_trash_stamp() -> str:
    """Timestamp used to name an entry in a recycle bin."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def move_to_trash(source: os.PathLike[str] | str, trash_root: os.PathLike[str] | str, *,
                  name: str | None = None) -> Path:
    """Move ``source`` into ``trash_root`` and return its new path; nothing is erased.

    The entry is named ``name`` (default: ``<utc stamp>-<source name>``); when that
    name is taken a short random suffix is added. ``trash_root`` is created if needed.
    """
    origin = Path(source)
    root = Path(trash_root)
    root.mkdir(parents=True, exist_ok=True)
    base = name or f"{utc_trash_stamp()}-{origin.name}"
    destination = root / base
    if destination.exists():
        destination = root / f"{base}-{uuid4().hex[:6]}"
    shutil.move(str(origin), str(destination))
    return destination


def trash_entry_age_days(entry: os.PathLike[str] | str, now: float | None = None) -> float:
    """Days since ``entry`` entered its recycle bin.

    A move into the bin changes the entry's ctime but not its mtime, so the newer
    of the two is the best available time of the move.
    """
    info = Path(entry).lstat()
    return ((now if now is not None else datetime.now(timezone.utc).timestamp())
            - max(info.st_mtime, info.st_ctime)) / 86400


def expired_trash_entries(trash_root: os.PathLike[str] | str, older_than_days: float,
                          now: float | None = None) -> list[Path]:
    """Entries of ``trash_root`` that have been in the bin for more than ``older_than_days``."""
    root = Path(trash_root)
    if not root.is_dir() or root.is_symlink():
        return []
    return sorted(entry for entry in root.iterdir()
                  if trash_entry_age_days(entry, now) > older_than_days)
