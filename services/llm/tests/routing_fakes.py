# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""A handoff routing model whose decision is scripted."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import Mock


def routing_client(decision):
    """A ``routing_client_factory`` that always decides ``decision`` (a dict, or the model's raw text).

    Returns the factory and the mock of ``chat.completions.create``, to read the requests from.
    """
    raw = decision if isinstance(decision, str) else json.dumps(decision, ensure_ascii=False)
    create = Mock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=raw))]))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
                             close=lambda: None)
    return lambda **_: client, create
