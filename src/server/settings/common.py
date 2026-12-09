# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Shared runtime settings helpers, locks, error type, and facade patch resolution."""
from __future__ import annotations

import threading
from typing import Any, Dict, Optional

from src.config.overrides import persist_runtime_overrides
from src.utils.facade_deps import FacadeDepRegistry

_SWITCH_LOCK = threading.Lock()
_RULES_LOCK = threading.RLock()

_DEPS = FacadeDepRegistry("src.server.runtime_settings")
register_dep = _DEPS.register
resolve_dep = _DEPS.resolve


class SettingsError(Exception):
    """Domain error raised when validating or applying runtime settings."""

    def __init__(self, message: str, status: int = 400, extra: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra or {}


register_dep("persist_runtime_overrides", persist_runtime_overrides)


def persist_overrides(config) -> None:
    """Persist runtime overrides via the active (possibly monkeypatched) persist function."""
    resolve_dep("persist_runtime_overrides", persist_runtime_overrides)(config)
