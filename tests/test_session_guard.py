# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Direct unit tests for session_guard ownership and console->stage control rules."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

from src.server.session_guard import (
    authorize_session_request,
    extract_client_id,
    extract_client_role,
    guard_session_request,
)
from src.server.state import state


def _req(*, headers=None, query=None, remote="127.0.0.1"):
    return SimpleNamespace(headers=headers or {}, query=query or {}, remote=remote)


def _reset_session(sessionid: int) -> None:
    state.avatar_streams.pop(sessionid, None)
    state.session_clients.pop(sessionid, None)
    state.session_roles.pop(sessionid, None)


def test_extract_client_id_and_role_precedence():
    req = _req(
        headers={"X-Client-Id": "hdr-" + "x" * 200, "X-Client-Role": "CONSOLE"},
        query={"client_id": "qry-id", "client_role": "stage"},
    )
    assert len(extract_client_id(req, {"client_id": "body-id"})) == 128
    assert extract_client_id(req, {"client_id": "body-id"}).startswith("hdr-")
    assert extract_client_role(req, {"client_role": "stage"}) == "console"

    assert extract_client_id(_req(query={"client_id": "qry-id"}), {"client_id": "body"}) == "qry-id"
    assert extract_client_id(_req(), {"client_id": "body"}) == "body"


def test_guard_session_request_matching_mismatch_and_require_registered():
    sid = 99001
    _reset_session(sid)
    try:
        # Unregistered session allowed when require_registered=False, blocked when True.
        assert guard_session_request(_req(), sid, require_registered=False) is None
        blocked = guard_session_request(_req(), sid, require_registered=True)
        assert blocked is not None and blocked.status == 403
        assert json.loads(blocked.text)["code"] == -1

        state.add_session(sid, object(), role="console")
        state.session_clients[sid] = "owner-1"

        assert guard_session_request(_req(headers={"X-Client-Id": "owner-1"}), sid) is None
        assert guard_session_request(
            _req(headers={"X-Client-Id": "owner-1"}), sid, require_registered=True
        ) is None
        mismatch = guard_session_request(_req(headers={"X-Client-Id": "other"}), sid)
        assert mismatch is not None and mismatch.status == 403
        missing = guard_session_request(_req(), sid)
        assert missing is not None and missing.status == 403
    finally:
        _reset_session(sid)


def test_authorize_console_stage_control_with_active_console_and_loopback_fallback():
    stage_sid = 99002
    console_sid = 99003
    _reset_session(stage_sid)
    _reset_session(console_sid)
    try:
        state.add_session(stage_sid, object(), role="stage")
        state.session_clients[stage_sid] = "stage-owner"

        # Without active console sessions, loopback console caller is allowed; remote is denied.
        local_console = _req(headers={"X-Client-Role": "console"}, remote="127.0.0.1")
        remote_console = _req(headers={"X-Client-Role": "console"}, remote="10.0.0.9")
        with patch("src.server.session_guard.is_loopback_request", return_value=True):
            assert authorize_session_request(
                local_console, stage_sid, allow_console_stage_control=True
            ) is True
        with patch("src.server.session_guard.is_loopback_request", return_value=False):
            assert authorize_session_request(
                remote_console, stage_sid, allow_console_stage_control=True
            ) is False

        # With an active console session, only registered console client_ids may control stage.
        state.add_session(console_sid, object(), role="console")
        state.session_clients[console_sid] = "console-1"
        assert authorize_session_request(
            _req(headers={"X-Client-Role": "console", "X-Client-Id": "console-1"}),
            stage_sid,
            allow_console_stage_control=True,
        ) is True
        assert authorize_session_request(
            _req(headers={"X-Client-Role": "console", "X-Client-Id": "attacker"}),
            stage_sid,
            allow_console_stage_control=True,
        ) is False
    finally:
        _reset_session(stage_sid)
        _reset_session(console_sid)
