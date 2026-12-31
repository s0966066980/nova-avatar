# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""The project's logger, writing one file per day."""
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path

from nova_core.utils.paths import PROJECT_ROOT

LOG_DIR = Path(os.environ.get("NOVA_AVATAR_LOG_DIR") or PROJECT_ROOT / "logs")
LOG_PREFIX = "nova-avatar_"
LOG_RETENTION_DAYS = 14
_LOG_NAME = re.compile(r"^nova-avatar_.*\.log$")


class DailyFileHandler(logging.FileHandler):
    """Append to one file per day, create it on the first record and prune old days.

    Every process (server, scripts, tests) appends to the same day's file, so
    nothing is renamed under another writer. Files older than ``retention_days``
    are deleted when the first record of a process is written.
    """

    def __init__(self, directory: Path, retention_days: int = LOG_RETENTION_DAYS) -> None:
        self._directory = Path(directory)
        self._retention_days = retention_days
        self._day = ""
        self._pruned = False
        super().__init__(self._directory / f"{LOG_PREFIX}{self._today()}.log", delay=True)

    @staticmethod
    def _today() -> str:
        return datetime.now().strftime("%Y-%m-%d")

    def _prune(self) -> None:
        cutoff = time.time() - self._retention_days * 86400
        for path in self._directory.glob(f"{LOG_PREFIX}*.log"):
            try:
                if _LOG_NAME.match(path.name) and path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                continue

    def emit(self, record: logging.LogRecord) -> None:
        today = self._today()
        if today != self._day:
            self.acquire()
            try:
                if self._day:
                    self.close()
                self._day = today
                self.baseFilename = str(self._directory / f"{LOG_PREFIX}{today}.log")
                self._directory.mkdir(parents=True, exist_ok=True)
                if not self._pruned:
                    self._pruned = True
                    self._prune()
            finally:
                self.release()
        super().emit(record)


def _project_logger() -> logging.Logger:
    to_file = DailyFileHandler(LOG_DIR)
    to_file.setLevel(logging.INFO)
    to_file.setFormatter(logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
    project = logging.getLogger(__name__)
    project.setLevel(logging.DEBUG)
    project.addHandler(to_file)
    return project


logger = _project_logger()
