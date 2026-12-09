# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Shared runtime settings helpers, locks, error type, and facade patch resolution."""
from __future__ import annotations

import sys
import threading
from typing import Any, Dict, Optional

from src.config.overrides import persist_runtime_overrides

_SWITCH_LOCK = threading.Lock()
_RULES_LOCK = threading.RLock()

_FACADE_MODULE = "src.server.runtime_settings"
_ORIGINALS: Dict[str, Any] = {}


class SettingsError(Exception):
    """Domain error raised when validating or applying runtime settings."""

    def __init__(self, message: str, status: int = 400, extra: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra or {}


def register_dep(name: str, value: Any) -> Any:
    """Record the unpatched original object for a dependency symbol."""
    _ORIGINALS.setdefault(name, value)
    return value


def resolve_dep(name: str, local_val: Any) -> Any:
    """Resolve a dependency, honouring patches on either the submodule or runtime_settings facade."""
    orig = _ORIGINALS.get(name, local_val)
    if local_val is not orig:
        return local_val
    facade = sys.modules.get(_FACADE_MODULE)
    if facade is not None:
        facade_val = getattr(facade, name, local_val)
        if facade_val is not orig:
            return facade_val
    return local_val


register_dep("persist_runtime_overrides", persist_runtime_overrides)


def persist_overrides(config) -> None:
    """Persist runtime overrides via the active (possibly monkeypatched) persist function."""
    resolve_dep("persist_runtime_overrides", persist_runtime_overrides)(config)
