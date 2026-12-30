# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The guard in front of every route.

There is no console login: anyone who can reach the server can use every route.
The guard only stops other web pages from using an operator's browser to reach
it, by checking the ``Host`` name and, for state-changing requests, the origin.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from aiohttp import web

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def same_origin(request: web.Request) -> bool:
    """Whether a state-changing request may come from this page's origin.

    Browsers send ``Origin`` on every non-GET fetch; clients without it are not
    browsers and cannot carry a cross-site cookie or page.
    """
    origin = request.headers.get("Origin")
    if origin is None:
        return request.headers.get("Sec-Fetch-Site", "same-origin") in {"same-origin", "none"}
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    return bool(parts.scheme in {"http", "https"} and parts.netloc) and parts.netloc.lower() == (request.host or "").lower()


def host_name(request: web.Request) -> str:
    """The lower-cased host name the client addressed, without port or trailing dot."""
    try:
        name = urlsplit("//" + request.headers.get("Host", "")).hostname or ""
    except ValueError:
        return ""
    return name.rstrip(".")


def allowed_host(name: str, configured: frozenset[str]) -> bool:
    """Whether ``name`` is a name this server answers to.

    DNS rebinding points an attacker's host name at 127.0.0.1; the browser
    still sends that name in ``Host`` and ``Origin``, so the Origin check alone
    passes. Only
    ``localhost``, the names set in ``app.allowed_hosts`` and IP literals are
    accepted. An IP literal cannot be rebound: the browser connects to that
    address and the page's origin is that address.
    """
    if not name:
        return False
    if name == "localhost" or name in configured:
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def normalize_hosts(names) -> frozenset[str]:
    return frozenset(str(name).strip().lower().rstrip(".") for name in names or () if str(name).strip())


ALLOWED_HOSTS = web.AppKey("allowed_hosts", frozenset)


# ``reason`` values of the guard's own denials.
GUARD_DENIALS = frozenset({"host_not_allowed", "origin_mismatch"})


def _deny(reason: str, msg: str) -> web.Response:
    return web.json_response({"code": -1, "reason": reason, "msg": msg}, status=403)


@web.middleware
async def access_guard(request: web.Request, handler):
    if request.match_info.http_exception is not None:
        return await handler(request)  # 404 / 405
    if not allowed_host(host_name(request), request.app[ALLOWED_HOSTS]):
        return _deny("host_not_allowed", "請以 localhost、IP 或設定檔 app.allowed_hosts 中的主機名稱連線")
    if request.method not in SAFE_METHODS and not same_origin(request):
        return _deny("origin_mismatch", "請求來源與伺服器不同源")
    return await handler(request)


async def _refuse_framing(_request, response) -> None:
    """Without a login, a page framing the console could steal an operator's clicks."""
    response.headers["X-Frame-Options"] = "DENY"


def install_access(app: web.Application, allowed_hosts=()) -> None:
    """Attach the guard's state to ``app``.

    ``allowed_hosts`` are host names besides localhost and IP literals that
    clients may address (``app.allowed_hosts``). ``access_guard`` must also be
    in the app's middlewares (create_app puts it first).
    """
    app[ALLOWED_HOSTS] = normalize_hosts(allowed_hosts)
    app.on_response_prepare.append(_refuse_framing)
