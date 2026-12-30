# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Route access contract: no login, but no foreign hosts or cross-origin writes."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from nova_core.server.server import create_app
from nova_core.server.state import state
from access_helpers import LAN_ADDRESS, access_client, built_frontend, guard_denial, same_origin

pytestmark = pytest.mark.runtime

SAFE_METHODS = {"GET", "HEAD"}


def registered_routes():
    """(method, path) of every route create_app() serves that takes a request."""
    app = create_app(frontend_dir=built_frontend())
    return sorted({(route.method, route.resource.canonical) for route in app.router.routes()
                   if route.method != "HEAD" and route.resource.canonical})


def url_for(path: str) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: "1" if m.group(1) == "sessionid" else "sample", path)


def test_lan_clients_need_no_login():
    async def run():
        async with access_client(remote=LAN_ADDRESS) as client:
            for path in ("/api/conversations", "/api/stage"):
                assert await guard_denial(await client.get(path)) is None
            for path in ("/api/login", "/api/session"):
                assert (await client.get(path)).status == 404
    asyncio.run(run())


def test_no_response_can_be_framed_and_only_this_host_is_served_by_default():
    from nova_core.config.schema import AppConfig

    assert AppConfig().listenhost == "127.0.0.1"

    async def run():
        async with access_client() as client:
            for path in ("/", "/stage.html", "/api/stage", "/missing"):
                assert (await client.get(path)).headers["X-Frame-Options"] == "DENY", path
    asyncio.run(run())


def test_cross_origin_state_changes_are_rejected():
    async def run():
        async with access_client() as client:
            evil = {"Origin": "https://evil.example"}
            for method, path in registered_routes():
                if method in SAFE_METHODS:
                    continue
                response = await client.request(method, url_for(path), headers=evil)
                assert response.status == 403, (method, path, response.status)
            # A different port on the same host is a different origin.
            for headers in ({"Origin": f"http://{client.host}:{client.port + 1}"}, {"Origin": "null"},
                            {"Sec-Fetch-Site": "cross-site"}):
                response = await client.post("/human", json={"sessionid": 1}, headers=headers)
                assert await guard_denial(response) == "origin_mismatch"
            response = await client.post("/human", json={"sessionid": 1}, headers=same_origin(client))
            assert await guard_denial(response) is None
    asyncio.run(run())


@pytest.fixture
def allowed_hosts():
    from nova_core.config.schema import Config

    previous = state.config
    state.config = Config()
    state.config.app.allowed_hosts = ["Venue-PC.lan"]
    yield
    state.config = previous


def test_routes_reject_dns_rebinding_hosts(allowed_hosts):
    """A page on evil.example re-resolved to 127.0.0.1 is same-origin with itself."""
    async def run():
        async with access_client() as client:
            for host in ("evil.example", "localhost.evil.example", "127.0.0.1.nip.io", ""):
                rebound = {"Host": f"{host}:{client.port}" if host else "",
                           "Origin": f"http://{host}:{client.port}"}
                response = await client.get("/api/stage", headers={"Host": rebound["Host"]})
                assert response.status == 403, host
                assert await guard_denial(response) == "host_not_allowed"
                response = await client.post("/human", json={"sessionid": 1, "text": "hi"},
                                             headers=rebound)
                assert response.status == 403, host
            for host in ("localhost", "127.0.0.1", "[::1]", "venue-pc.lan", "VENUE-PC.LAN.", LAN_ADDRESS, "[fe80::1]"):
                response = await client.get("/api/stage", headers={"Host": f"{host}:{client.port}"})
                assert await guard_denial(response) is None, host
                response = await client.post("/human", json={"sessionid": 1, "text": "hi"},
                                             headers={"Host": host, "Origin": f"https://{host}"})
                assert await guard_denial(response) is None, host
    asyncio.run(run())


def test_cors_middleware_is_gone():
    app = create_app(frontend_dir=built_frontend())
    assert not [route for route in app.router.routes() if route.method == "OPTIONS"]
    pyproject = (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8")
    assert "aiohttp-cors" not in pyproject
