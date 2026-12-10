# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Optional computer-vision helpers (proximity auto-greeting)."""

from src.vision.proximity import (
    ProximityService,
    ProximityTriggerStateMachine,
    proximity_service,
    resolve_proximity_greeting,
    resolve_yolo_python,
)

__all__ = [
    "ProximityService",
    "ProximityTriggerStateMachine",
    "proximity_service",
    "resolve_proximity_greeting",
    "resolve_yolo_python",
]
