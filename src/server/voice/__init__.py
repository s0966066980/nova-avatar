# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Cohesive collaborators for Nova Avatar's WebRTC voice turn session."""
from __future__ import annotations

import sys
from typing import Any, Dict

_FACADE_MODULE = "src.server.voice_session"
_ORIGINALS: Dict[str, Any] = {}


def register_dep(name: str, value: Any) -> Any:
    """Record the unpatched original object for a facade dependency symbol."""
    _ORIGINALS.setdefault(name, value)
    return value


def resolve_dep(name: str, local_val: Any) -> Any:
    """Resolve a dependency, honouring patches on either submodule or voice_session facade."""
    orig = _ORIGINALS.get(name, local_val)
    if local_val is not orig:
        return local_val
    facade = sys.modules.get(_FACADE_MODULE)
    if facade is not None:
        facade_val = getattr(facade, name, local_val)
        if facade_val is not orig:
            return facade_val
    return local_val


from src.server.voice import audio_capture, events, playback, turn_runner  # noqa: E402

__all__ = [
    "audio_capture",
    "events",
    "playback",
    "register_dep",
    "resolve_dep",
    "turn_runner",
]
