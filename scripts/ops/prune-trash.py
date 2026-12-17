#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""List, and with --yes permanently delete, recycle-bin entries older than a retention period.

Every ``.deleted`` folder under ``data/`` and ``models/`` is a recycle bin that the
console moves removed avatars, backgrounds, voice models, corpora and knowledge
files into. Nothing empties them automatically; run this to reclaim the space.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.utils.files import TRASH_DIR, expired_trash_entries, trash_entry_age_days

TRASH_NAME = TRASH_DIR
MAX_DEPTH = 4


def trash_roots(root: Path = ROOT) -> list[Path]:
    """Every real ``.deleted`` directory under ``data/`` and ``models/``."""
    found = []
    for top in ("data", "models"):
        base = root / top
        if not base.is_dir():
            continue
        for path in base.rglob(TRASH_NAME):
            depth = len(path.relative_to(base).parts)
            if path.is_dir() and not path.is_symlink() and depth <= MAX_DEPTH:
                found.append(path)
    return sorted(found)


def _size(path: Path) -> int:
    if path.is_file() or path.is_symlink():
        return path.lstat().st_size
    return sum(
        item.lstat().st_size
        for item in path.rglob("*")
        if item.is_file() and not item.is_symlink()
    )


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--days", type=float, default=30, help="retention in days (default 30)"
    )
    parser.add_argument(
        "--yes", action="store_true", help="delete; without it only list"
    )
    args = parser.parse_args(argv)
    if args.days < 0:
        parser.error("--days must not be negative")

    total = 0
    count = 0
    for trash in trash_roots(root):
        for entry in expired_trash_entries(trash, args.days):
            size = _size(entry)
            total += size
            count += 1
            print(
                f"{'delete' if args.yes else 'would delete'} {entry.relative_to(root)} "
                f"({trash_entry_age_days(entry):.0f} days, {size / 1e6:.1f} MB)"
            )
            if args.yes:
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
    print(
        f"{count} entries, {total / 1e6:.1f} MB"
        + ("" if args.yes else " (dry run; pass --yes to delete)")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
