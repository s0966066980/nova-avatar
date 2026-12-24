# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Test clients for routes behind the access guard.

Use ``access_client()`` whenever a test talks to ``create_app()`` (or another
app built with ``install_access``) over HTTP::

    async with access_client() as client:
        await client.get("/api/settings")
"""

from __future__ import annotations

import atexit
import shutil
import tempfile
from collections.abc import Callable
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from nova_core.server.access import GUARD_DENIALS

LAN_ADDRESS = "192.168.50.20"


def appear_from(remote: str):
    """Middleware that makes the server see ``remote`` as the client address."""

    @web.middleware
    async def middleware(request, handler):
        return await handler(request.clone(remote=remote))

    return middleware


@cache
def built_frontend() -> Path:
    """A stand-in for ``web/dist``: create_app() refuses to start without a build."""
    root = Path(tempfile.mkdtemp(prefix="nova-avatar-dist-"))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    (root / "index.html").write_text('<div id="nova-console"></div>\n', encoding="utf-8")
    (root / "stage.html").write_text('<div id="nova-stage"></div>\n', encoding="utf-8")
    return root


def default_app_factory() -> web.Application:
    from nova_core.server.server import create_app

    return create_app(frontend_dir=built_frontend())


@asynccontextmanager
async def access_client(
    *,
    remote: str = "127.0.0.1",
    app_factory: Callable[[], web.Application] = default_app_factory,
):
    """Yield a started TestClient; ``remote`` sets the client address the server sees."""
    app = app_factory()
    app.middlewares.insert(0, appear_from(remote))
    client = TestClient(TestServer(app))
    try:
        await client.start_server()
        yield client
    finally:
        await client.close()


async def guard_denial(response) -> str | None:
    """The access guard's denial reason, or None when the request reached its handler."""
    if response.content_type != "application/json":
        return None
    body = await response.json()
    reason = body.get("reason") if isinstance(body, dict) else None
    return reason if reason in GUARD_DENIALS else None


def same_origin(client: TestClient) -> dict[str, str]:
    """Headers a browser sends on a same-origin state-changing request."""
    return {"Origin": str(client.make_url("/").origin())}
