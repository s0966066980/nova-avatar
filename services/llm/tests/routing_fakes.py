# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""A handoff routing model whose decision is scripted."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import Mock


class RoutingStream:
    """A streamed reply in small chunks; counts what was read and whether it was closed."""

    def __init__(self, raw, size=8):
        self.chunks = [raw[at:at + size] for at in range(0, len(raw), size)]
        self.read, self.closed = 0, False

    def __iter__(self):
        for text in self.chunks:
            self.read += 1
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])

    def close(self):
        self.closed = True


def routing_reply(raw, *, stream=False, **_):
    """What ``chat.completions.create`` returns for the model text ``raw``."""
    return RoutingStream(raw) if stream else SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=raw))])


def routing_client(decision):
    """A ``routing_client_factory`` that always decides ``decision`` (a dict, or the model's raw text).

    Returns the factory and the mock of ``chat.completions.create``, to read the requests from.
    """
    raw = decision if isinstance(decision, str) else json.dumps(decision, ensure_ascii=False)
    create = Mock(side_effect=lambda **request: routing_reply(raw, **request))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
                             close=lambda: None)
    return lambda **_: client, create
