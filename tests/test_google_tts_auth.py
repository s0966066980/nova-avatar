# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for server-side Google Cloud TTS credentials and OAuth2 token exchange."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
import pytest

from src.tts.google_auth import (
    GoogleAuthError,
    GoogleTokenProvider,
    ServiceAccountCredentials,
    build_jwt_assertion,
    clear_token_cache,
    credentials_status,
    get_access_token,
    load_service_account,
    resolve_credentials_path,
)


def _generate_rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    return private_key, pem


def _write_service_account(path: Path, pem: str, **overrides) -> Path:
    payload = {
        "type": "service_account",
        "project_id": "nova-test-project",
        "private_key_id": "kid-123",
        "private_key": pem,
        "client_email": "tts-bot@nova-test-project.iam.gserviceaccount.com",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    payload.update(overrides)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_resolve_credentials_path_priority_and_relative_resolution(tmp_path, monkeypatch):
    project_root = tmp_path
    (project_root / "config").mkdir()
    env_target = project_root / "secrets" / "from_env_file.json"
    env_target.parent.mkdir(parents=True)
    env_target.write_text("{}", encoding="utf-8")

    (project_root / "config" / "google_tts.env").write_text(
        "# comment\nNOVA_GOOGLE_TTS_CREDENTIALS='secrets/from_env_file.json'\n",
        encoding="utf-8",
    )

    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)

    # 3rd priority: config/google_tts.env (relative to project root)
    path, source = resolve_credentials_path(project_root=project_root)
    assert path == env_target
    assert source == "config/google_tts.env"

    # 2nd priority: GOOGLE_APPLICATION_CREDENTIALS
    gac_target = project_root / "secrets" / "gac.json"
    gac_target.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(gac_target))
    path, source = resolve_credentials_path(project_root=project_root)
    assert path == gac_target
    assert source == "env:GOOGLE_APPLICATION_CREDENTIALS"

    # 1st priority: NOVA_GOOGLE_TTS_CREDENTIALS (relative path)
    nova_target = project_root / "secrets" / "nova.json"
    nova_target.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", "secrets/nova.json")
    path, source = resolve_credentials_path(project_root=project_root)
    assert path == nova_target
    assert source == "env:NOVA_GOOGLE_TTS_CREDENTIALS"


def test_resolve_credentials_path_rejects_symlinks_without_leaking_path(tmp_path, monkeypatch):
    project_root = tmp_path
    (project_root / "config").mkdir()
    real_secret = project_root / "real-secret-name.json"
    real_secret.write_text("{}", encoding="utf-8")

    symlink_secret = project_root / "link-secret.json"
    symlink_secret.symlink_to(real_secret)

    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(symlink_secret))
    with pytest.raises(GoogleAuthError) as exc_info:
        resolve_credentials_path(project_root=project_root)
    assert "symlink" in str(exc_info.value).lower()
    assert str(symlink_secret) not in str(exc_info.value)
    assert "real-secret-name" not in str(exc_info.value)

    # Also reject symlinked config/google_tts.env
    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    real_env = project_root / "real.env"
    real_env.write_text("NOVA_GOOGLE_TTS_CREDENTIALS=real-secret-name.json\n", encoding="utf-8")
    (project_root / "config" / "google_tts.env").symlink_to(real_env)

    with pytest.raises(GoogleAuthError) as env_exc:
        resolve_credentials_path(project_root=project_root)
    assert "symlink" in str(env_exc.value).lower()
    assert str(real_env) not in str(env_exc.value)


def test_resolve_credentials_path_rejects_symlinked_parent_directory_for_absolute_path(
    tmp_path, monkeypatch
):
    project_root = tmp_path
    real_dir = project_root / "real_secrets_dir"
    real_dir.mkdir()
    _, pem = _generate_rsa_keypair()
    real_secret = _write_service_account(real_dir / "sa.json", pem)

    sym_dir = project_root / "linked_secrets_dir"
    sym_dir.symlink_to(real_dir)
    abs_via_symlink_parent = sym_dir / "sa.json"

    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(abs_via_symlink_parent))
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)

    with pytest.raises(GoogleAuthError) as exc_info:
        resolve_credentials_path(project_root=project_root)
    assert "symlink" in str(exc_info.value).lower()
    assert "linked_secrets_dir" not in str(exc_info.value)
    assert "real_secrets_dir" not in str(exc_info.value)

    with pytest.raises(GoogleAuthError):
        load_service_account(abs_via_symlink_parent, project_root=project_root)

    # Control: direct non-symlink path still resolves and loads cleanly
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(real_secret))
    resolved, source = resolve_credentials_path(project_root=project_root)
    assert resolved == real_secret
    assert source == "env:NOVA_GOOGLE_TTS_CREDENTIALS"
    assert load_service_account(project_root=project_root).client_email == (
        "tts-bot@nova-test-project.iam.gserviceaccount.com"
    )


def test_load_service_account_validates_required_fields_and_rsa_key(tmp_path, monkeypatch):
    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "sa.json", pem)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(sa_path))

    creds = load_service_account(project_root=tmp_path)
    assert isinstance(creds, ServiceAccountCredentials)
    assert creds.client_email == "tts-bot@nova-test-project.iam.gserviceaccount.com"
    assert creds.token_uri == "https://oauth2.googleapis.com/token"
    assert creds.private_key_id == "kid-123"

    # Missing required fields or wrong type
    for bad_overrides in (
        {"type": "authorized_user"},
        {"client_email": ""},
        {"private_key": "not-a-pem"},
        {"token_uri": ""},
    ):
        bad_path = _write_service_account(tmp_path / "bad.json", pem, **bad_overrides)
        with pytest.raises(GoogleAuthError) as exc_info:
            load_service_account(bad_path, project_root=tmp_path)
        assert str(bad_path) not in str(exc_info.value)
        assert "BEGIN PRIVATE KEY" not in str(exc_info.value)

    # Missing file
    missing_path = tmp_path / "does_not_exist.json"
    with pytest.raises(GoogleAuthError) as missing_exc:
        load_service_account(missing_path, project_root=tmp_path)
    assert str(missing_path) not in str(missing_exc.value)


def _b64url_decode(segment: str) -> bytes:
    padding_len = (-len(segment)) % 4
    return base64.urlsafe_b64decode(segment + ("=" * padding_len))


def test_build_jwt_assertion_format_claims_and_rs256_signature():
    private_key, pem = _generate_rsa_keypair()
    creds = ServiceAccountCredentials(
        client_email="tts-bot@nova-test-project.iam.gserviceaccount.com",
        private_key_pem=pem,
        token_uri="https://oauth2.googleapis.com/token",
        private_key_id="kid-999",
    )
    assertion = build_jwt_assertion(creds, now=1_700_000_000.0)
    parts = assertion.split(".")
    assert len(parts) == 3
    assert all("=" not in part for part in parts)

    header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
    claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    signature = _b64url_decode(parts[2])

    assert header == {"alg": "RS256", "typ": "JWT", "kid": "kid-999"}
    assert claims == {
        "iss": "tts-bot@nova-test-project.iam.gserviceaccount.com",
        "scope": "https://www.googleapis.com/auth/cloud-platform",
        "aud": "https://oauth2.googleapis.com/token",
        "iat": 1_700_000_000,
        "exp": 1_700_003_600,
    }

    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    private_key.public_key().verify(
        signature, signing_input, padding.PKCS1v15(), hashes.SHA256()
    )


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_token_provider_caches_and_refreshes_before_expiry(tmp_path, monkeypatch):
    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "sa.json", pem)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(sa_path))

    now = [1_700_000_000.0]
    calls = []

    def fake_post(url, data=None, timeout=None):
        calls.append((url, data, timeout))
        return _FakeResponse(
            200,
            {"access_token": f"tok-{len(calls)}", "expires_in": 3600, "token_type": "Bearer"},
        )

    provider = GoogleTokenProvider(
        project_root=tmp_path,
        http_post=fake_post,
        clock=lambda: now[0],
        refresh_margin_seconds=300,
    )

    # First call fetches token
    assert provider.get_access_token() == "tok-1"
    assert len(calls) == 1
    assert calls[0][0] == "https://oauth2.googleapis.com/token"
    assert calls[0][1]["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
    assert len(calls[0][1]["assertion"].split(".")) == 3

    # Well before expiry -> cached
    now[0] += 3000.0
    assert provider.get_access_token() == "tok-1"
    assert len(calls) == 1

    # Within refresh margin (3600 - 300 = 3300s) -> proactively refreshed
    now[0] += 301.0
    assert provider.get_access_token() == "tok-2"
    assert len(calls) == 2


def test_token_provider_thread_safe_single_exchange_and_module_cache(tmp_path, monkeypatch):
    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "sa.json", pem)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(sa_path))
    clear_token_cache()

    barrier = threading.Barrier(4)
    call_count = 0
    count_lock = threading.Lock()

    def slow_post(url, data=None, timeout=None):
        nonlocal call_count
        del url, data, timeout
        with count_lock:
            call_count += 1
            idx = call_count
        return _FakeResponse(200, {"access_token": f"shared-{idx}", "expires_in": 3600})

    monkeypatch.setattr("src.tts.google_auth.requests.post", slow_post)

    def worker():
        barrier.wait(timeout=5)
        return get_access_token(project_root=tmp_path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        tokens = list(pool.map(lambda _: worker(), range(4)))

    assert tokens == ["shared-1", "shared-1", "shared-1", "shared-1"]
    assert call_count == 1
    clear_token_cache()


def test_token_exchange_error_does_not_leak_secrets(tmp_path, monkeypatch):
    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "secret-folder" / "sa.json", pem)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(sa_path))

    def failing_post(url, data=None, timeout=None):
        del url, data, timeout
        return _FakeResponse(401, {"error": "invalid_grant", "error_description": "bad jwt"})

    provider = GoogleTokenProvider(project_root=tmp_path, http_post=failing_post)
    with pytest.raises(GoogleAuthError) as exc_info:
        provider.get_access_token()

    msg = str(exc_info.value)
    assert "secret-folder" not in msg
    assert "BEGIN PRIVATE KEY" not in msg


def test_credentials_status_reports_readiness_without_leaking_path_or_secrets(tmp_path, monkeypatch):
    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    (tmp_path / "config").mkdir()

    # Unconfigured
    status = credentials_status(project_root=tmp_path)
    assert status["configured"] is False
    assert status["ready"] is False
    assert status["source"] is None
    assert status["error"] is None

    # Valid credentials via config/google_tts.env
    _, pem = _generate_rsa_keypair()
    secret_path = _write_service_account(tmp_path / "private-dir" / "my-sa.json", pem)
    (tmp_path / "config" / "google_tts.env").write_text(
        f"NOVA_GOOGLE_TTS_CREDENTIALS={secret_path}\n", encoding="utf-8"
    )
    status = credentials_status(project_root=tmp_path)
    serialized = json.dumps(status, ensure_ascii=False)
    assert status["configured"] is True
    assert status["ready"] is True
    assert status["source"] == "config/google_tts.env"
    assert status["error"] is None
    for sensitive in (
        "private-dir",
        "my-sa.json",
        "BEGIN PRIVATE KEY",
        "kid-123",
        "tts-bot@nova-test-project.iam.gserviceaccount.com",
    ):
        assert sensitive not in serialized

    # Symlink rejected via env var
    link_path = tmp_path / "symlink-sa.json"
    link_path.symlink_to(secret_path)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(link_path))
    status = credentials_status(project_root=tmp_path)
    serialized = json.dumps(status, ensure_ascii=False)
    assert status["configured"] is True
    assert status["ready"] is False
    assert status["source"] == "env:NOVA_GOOGLE_TTS_CREDENTIALS"
    assert status["error"]
    assert "symlink" in status["error"].lower()
    assert "symlink-sa.json" not in serialized
    assert "private-dir" not in serialized

    # Missing file via env var
    missing_path = tmp_path / "missing-sa.json"
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(missing_path))
    status = credentials_status(project_root=tmp_path)
    serialized = json.dumps(status, ensure_ascii=False)
    assert status["configured"] is True
    assert status["ready"] is False
    assert status["source"] == "env:NOVA_GOOGLE_TTS_CREDENTIALS"
    assert status["error"]
    assert "missing-sa.json" not in serialized
