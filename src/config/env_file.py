# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Shared safe reader for server-side config/*.env credential files."""

from __future__ import annotations

from pathlib import Path


class EnvFileError(RuntimeError):
    """Raised when a server-side env config file is unsafe or unreadable."""


def read_env_values(env_path: Path, *, label: str = "env") -> dict[str, str]:
    """Read key=value entries from a non-symlink env file safely."""
    if env_path.is_symlink():
        raise EnvFileError(f"{label} config file must not be a symlink: {env_path}")
    if not env_path.exists():
        return {}
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise EnvFileError(f"Failed to read {label} config file: {env_path}") from exc

    values: dict[str, str] = {}
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, content = line.partition("=")
        if not sep:
            continue
        key = name.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = content.strip().strip("\"'")
        if key and value:
            values[key] = value
    return values
