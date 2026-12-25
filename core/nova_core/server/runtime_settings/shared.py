# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Settings plumbing shared by every settings module."""
from __future__ import annotations

import threading
from typing import Any, Dict, Optional

from nova_core.config.overrides import persist_runtime_overrides  # noqa: F401  (tests patch it here)

_SWITCH_LOCK = threading.Lock()


class SettingsError(Exception):
    def __init__(self, message: str, status: int = 400, extra: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra or {}


def _validate_int_range(value, *, field: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field}必須是整數")
    try:
        normalized = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field}必須是整數") from exc
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{field}必須是整數")
    if not minimum <= normalized <= maximum:
        raise ValueError(f"{field}必須介於 {minimum} 到 {maximum} 之間")
    return normalized
