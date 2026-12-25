# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""The shared log handler: lazy creation, one file per day, bounded retention."""
import logging
import os
import time

import pytest

from nova_core.utils import logging as nova_logging

pytestmark = pytest.mark.runtime


def _record(message="hello"):
    return logging.LogRecord("t", logging.INFO, __file__, 1, message, None, None)


def test_the_log_file_is_created_by_the_first_record_not_by_the_handler(tmp_path):
    directory = tmp_path / "logs"
    handler = nova_logging.DailyFileHandler(directory)
    assert not directory.exists()
    handler.emit(_record())
    handler.close()
    files = list(directory.glob("nova-avatar_*.log"))
    assert len(files) == 1
    assert "hello" in files[0].read_text(encoding="utf-8")


def test_old_logs_are_pruned_and_other_files_are_kept(tmp_path):
    old = tmp_path / "nova-avatar_2026-01-01_00-00-00.log"
    fresh = tmp_path / "nova-avatar_2999-01-01.log"
    state = tmp_path / "voice-test-history.json"
    for path in (old, fresh, state):
        path.write_text("x", encoding="utf-8")
    long_ago = time.time() - 30 * 86400
    os.utime(old, (long_ago, long_ago))
    os.utime(state, (long_ago, long_ago))
    handler = nova_logging.DailyFileHandler(tmp_path, retention_days=14)
    handler.emit(_record())
    handler.close()
    assert not old.exists()
    assert fresh.exists()
    assert state.exists()


def test_a_new_day_switches_to_a_new_file(tmp_path, monkeypatch):
    handler = nova_logging.DailyFileHandler(tmp_path)
    days = iter(["2026-12-01", "2026-12-01", "2026-12-02"])
    monkeypatch.setattr(handler, "_today", lambda: next(days))
    for message in ("a", "b", "c"):
        handler.emit(_record(message))
    handler.close()
    first = (tmp_path / "nova-avatar_2026-12-01.log").read_text(encoding="utf-8")
    second = (tmp_path / "nova-avatar_2026-12-02.log").read_text(encoding="utf-8")
    assert "a" in first and "b" in first and "c" not in first
    assert "c" in second


def test_this_run_does_not_write_into_the_real_log_folder():
    assert nova_logging.PROJECT_ROOT not in nova_logging.LOG_DIR.parents
