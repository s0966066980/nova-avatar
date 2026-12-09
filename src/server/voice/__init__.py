# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Cohesive collaborators for Nova Avatar's WebRTC voice turn session."""
from __future__ import annotations

from src.utils.facade_deps import FacadeDepRegistry

_DEPS = FacadeDepRegistry("src.server.voice_session")
register_dep = _DEPS.register
resolve_dep = _DEPS.resolve


from src.server.voice import audio_capture, events, playback, turn_runner  # noqa: E402

__all__ = [
    "audio_capture",
    "events",
    "playback",
    "register_dep",
    "resolve_dep",
    "turn_runner",
]
