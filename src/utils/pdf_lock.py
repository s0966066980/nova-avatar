# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Process-wide lock serializing non-thread-safe pypdfium2/libpdfium calls."""
from __future__ import annotations

from threading import RLock

# libpdfium is not thread-safe even across independent documents.
PDF_LOCK = RLock()
