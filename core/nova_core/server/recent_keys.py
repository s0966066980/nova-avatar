# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""A bounded set of recently seen keys."""
from __future__ import annotations

from collections import OrderedDict


class RecentKeys:
    """A set that forgets its oldest members beyond ``limit``.

    Per-turn duplicate guards only ever see the latest few turns, so a
    long-running kiosk session must not remember every turn it has served.
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._items: OrderedDict = OrderedDict()

    def __contains__(self, item) -> bool:
        return item in self._items

    def __len__(self) -> int:
        return len(self._items)

    def add(self, item) -> None:
        self._items[item] = None
        self._items.move_to_end(item)
        while len(self._items) > self._limit:
            self._items.popitem(last=False)

    def clear(self) -> None:
        self._items.clear()
