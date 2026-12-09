# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Shared helper for resolving dependencies patched on either a submodule or facade."""
from __future__ import annotations

import sys
from typing import Any, Dict


class FacadeDepRegistry:
    """Tracks original dependency symbols and resolves patches on a facade module."""

    def __init__(self, facade_module: str) -> None:
        self._facade_module = facade_module
        self._originals: Dict[str, Any] = {}

    def register(self, name: str, value: Any) -> Any:
        """Record the unpatched original object for a dependency symbol."""
        self._originals.setdefault(name, value)
        return value

    def resolve(self, name: str, local_val: Any) -> Any:
        """Resolve a dependency, honouring patches on either the submodule or facade."""
        orig = self._originals.get(name, local_val)
        if local_val is not orig:
            return local_val
        facade = sys.modules.get(self._facade_module)
        if facade is not None:
            facade_val = getattr(facade, name, local_val)
            if facade_val is not orig:
                return facade_val
        return local_val
