# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Reply mode enum for assistant responses."""

from __future__ import annotations

from enum import Enum


class ReplyMode(str, Enum):
    """Response mode for assistant replies."""

    SIMPLE = "simple"
    BOARD = "board"
    AMBIGUOUS = "ambiguous"  # Internal state only; never sent to frontend
    AUTO = "auto"  # The single answer generation chooses the mode.
