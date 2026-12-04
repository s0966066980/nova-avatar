# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Shared body of the ``configure-*`` scripts that store one API key in ``config/<name>.env``."""
import getpass
from pathlib import Path
from typing import Callable

from nova_core.utils.files import atomic_write_text

CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


def store_secret(*, env_file: str, variable: str, prompt: str, is_valid: Callable[[str], bool],
                 invalid_message: str, done_message: str) -> None:
    """Ask for the key without echo and write it, readable by the owner only."""
    key = getpass.getpass(prompt).strip()
    if not key:
        raise SystemExit("已取消，原設定未變更。")
    if not is_valid(key):
        raise SystemExit(invalid_message)
    atomic_write_text(CONFIG_DIR / env_file, f"{variable}={key}\n", mode=0o600, fsync=False)
    print(done_message)
