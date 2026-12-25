# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for server-side Google Cloud TTS credentials and OAuth2 token exchange."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import threading

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
import pytest

from nova_tts.google_auth import (
    GoogleAuthError,
    GoogleTokenProvider,
    ServiceAccountCredentials,
    auth_headers,
    build_jwt_assertion,
    clear_token_cache,
    credentials_status,
    get_access_token,
    google_tts_api_key,
    load_service_account,
    resolve_credentials_path,
)

pytestmark = pytest.mark.speech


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


def test_resolve_credentials_path_priority_and_relative_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_resolve_credentials_path_rejects_symlinks_without_leaking_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_resolve_credentials_path_rejects_symlinked_parent_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project_root = tmp_path
    real_dir = project_root / "real-secrets-dir"
    real_dir.mkdir()
    target = real_dir / "sa.json"
    target.write_text("{}", encoding="utf-8")

    link_dir = project_root / "linked-dir"
    link_dir.symlink_to(real_dir, target_is_directory=True)

    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(link_dir / "sa.json"))
    with pytest.raises(GoogleAuthError) as exc_info:
        resolve_credentials_path(project_root=project_root)
    assert "symlink" in str(exc_info.value).lower()
    assert "real-secrets-dir" not in str(exc_info.value)



def test_load_service_account_validation_and_redacted_repr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "sa.json", pem)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(sa_path))

    creds = load_service_account(project_root=tmp_path)
    assert isinstance(creds, ServiceAccountCredentials)
    assert creds.client_email == "tts-bot@nova-test-project.iam.gserviceaccount.com"
    assert creds.private_key_id == "kid-123"
    assert "BEGIN PRIVATE KEY" not in repr(creds)

    wrong_type = _write_service_account(tmp_path / "wrong_type.json", pem, type="authorized_user")
    with pytest.raises(GoogleAuthError, match="service_account"):
        load_service_account(wrong_type, project_root=tmp_path)

    http_uri = _write_service_account(
        tmp_path / "http_uri.json", pem, token_uri="http://oauth2.googleapis.com/token"
    )
    with pytest.raises(GoogleAuthError, match="HTTPS"):
        load_service_account(http_uri, project_root=tmp_path)

    bad_key = _write_service_account(tmp_path / "bad_key.json", pem="not-a-pem-key")
    with pytest.raises(GoogleAuthError, match="RSA"):
        load_service_account(bad_key, project_root=tmp_path)


def test_build_jwt_assertion_is_verifiable_rs256_jwt(tmp_path: Path) -> None:
    private_key, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "sa.json", pem)
    creds = load_service_account(sa_path, project_root=tmp_path)

    assertion = build_jwt_assertion(creds, now=1_700_000_000)
    parts = assertion.split(".")
    assert len(parts) == 3

    def _b64d(seg: str) -> bytes:
        return base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))

    header = json.loads(_b64d(parts[0]).decode("utf-8"))
    claims = json.loads(_b64d(parts[1]).decode("utf-8"))
    assert header == {"alg": "RS256", "typ": "JWT", "kid": "kid-123"}
    assert claims["iss"] == "tts-bot@nova-test-project.iam.gserviceaccount.com"
    assert claims["aud"] == "https://oauth2.googleapis.com/token"
    assert claims["iat"] == 1_700_000_000
    assert claims["exp"] == 1_700_003_600
    assert "cloud-platform" in claims["scope"]

    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    signature = _b64d(parts[2])
    private_key.public_key().verify(
        signature,
        signing_input,
        padding.PKCS1v15(),
        hashes.SHA256(),
    )



class _FakeResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        return self._payload


def test_token_provider_caches_and_proactively_refreshes_before_expiry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "sa.json", pem)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(sa_path))

    now = [1_700_000_000.0]
    calls: list[tuple[str, dict]] = []

    def fake_post(url: str, data: dict | None = None, timeout: float | None = None):
        del timeout
        calls.append((url, dict(data or {})))
        return _FakeResponse(200, {"access_token": f"tok-{len(calls)}", "expires_in": 3600})

    provider = GoogleTokenProvider(
        project_root=tmp_path,
        http_post=fake_post,
        clock=lambda: now[0],
        refresh_margin_seconds=300.0,
    )

    assert provider.get_access_token() == "tok-1"
    assert len(calls) == 1
    assert calls[0][0] == "https://oauth2.googleapis.com/token"
    assert calls[0][1]["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
    assert len(calls[0][1]["assertion"].split(".")) == 3

    now[0] += 3000.0
    assert provider.get_access_token() == "tok-1"
    assert len(calls) == 1

    now[0] += 301.0
    assert provider.get_access_token() == "tok-2"
    assert len(calls) == 2


def test_token_provider_thread_safe_single_exchange_and_module_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "sa.json", pem)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(sa_path))
    clear_token_cache()

    barrier = threading.Barrier(4)
    call_count = 0
    count_lock = threading.Lock()

    def slow_post(url: str, data: dict | None = None, timeout: float | None = None):
        nonlocal call_count
        del url, data, timeout
        with count_lock:
            call_count += 1
            idx = call_count
        return _FakeResponse(200, {"access_token": f"shared-{idx}", "expires_in": 3600})

    monkeypatch.setattr("nova_tts.google_auth.requests.post", slow_post)

    def worker() -> str:
        barrier.wait(timeout=5)
        return get_access_token(project_root=tmp_path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        tokens = list(pool.map(lambda _: worker(), range(4)))

    assert tokens == ["shared-1", "shared-1", "shared-1", "shared-1"]
    assert call_count == 1
    clear_token_cache()


def test_token_exchange_error_does_not_leak_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "secret-folder" / "sa.json", pem)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(sa_path))

    def failing_post(url: str, data: dict | None = None, timeout: float | None = None):
        del url, data, timeout
        return _FakeResponse(401, {"error": "invalid_grant", "error_description": "bad jwt"})

    provider = GoogleTokenProvider(project_root=tmp_path, http_post=failing_post)
    with pytest.raises(GoogleAuthError) as exc_info:
        provider.get_access_token()

    msg = str(exc_info.value)
    assert "secret-folder" not in msg
    assert "BEGIN PRIVATE KEY" not in msg



def test_credentials_status_reports_readiness_without_leaking_path_or_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_TTS_API_KEY", raising=False)
    monkeypatch.setattr("nova_tts.google_auth._adc_bearer_token", lambda: "")
    (tmp_path / "config").mkdir()

    # Unconfigured
    status = credentials_status(project_root=tmp_path)
    assert status["configured"] is False
    assert status["ready"] is False
    assert status["source"] == "none"
    assert status["reason"]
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
    assert status["source"] == "file"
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
    assert status["source"] == "env"
    assert status["reason"]
    assert "symlink" in status["reason"].lower()
    assert "symlink-sa.json" not in serialized
    assert "private-dir" not in serialized

    # Missing file via env var
    missing_path = tmp_path / "missing-sa.json"
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(missing_path))
    status = credentials_status(project_root=tmp_path)
    serialized = json.dumps(status, ensure_ascii=False)
    assert status["configured"] is True
    assert status["ready"] is False
    assert status["source"] == "env"
    assert status["reason"]
    assert "missing-sa.json" not in serialized


def test_auth_headers_and_status_fallback_to_api_key_and_adc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_TTS_API_KEY", raising=False)
    monkeypatch.setattr("nova_tts.google_auth._adc_bearer_token", lambda: "")
    (tmp_path / "config").mkdir()

    # Unconfigured raises GoogleAuthError
    with pytest.raises(GoogleAuthError):
        auth_headers(project_root=tmp_path)

    # API key in config/google_tts.env
    env_file = tmp_path / "config" / "google_tts.env"
    env_file.write_text('NOVA_GOOGLE_TTS_API_KEY="FILE-KEY-SECRET"\n', encoding="utf-8")
    assert google_tts_api_key(project_root=tmp_path) == "FILE-KEY-SECRET"
    assert auth_headers(project_root=tmp_path) == {"X-Goog-Api-Key": "FILE-KEY-SECRET"}
    api_status = credentials_status(project_root=tmp_path)
    assert api_status["ready"] is True
    assert api_status["source"] == "api_key"
    assert "FILE-KEY-SECRET" not in json.dumps(api_status)

    # Env API key overrides file API key
    monkeypatch.setenv("NOVA_GOOGLE_TTS_API_KEY", "ENV-KEY-SECRET")
    assert google_tts_api_key(project_root=tmp_path) == "ENV-KEY-SECRET"
    assert auth_headers(project_root=tmp_path) == {"X-Goog-Api-Key": "ENV-KEY-SECRET"}

    # Service account takes priority over API key
    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "sa.json", pem)
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(sa_path))
    monkeypatch.setattr(
        "nova_tts.google_auth.requests.post",
        lambda url, data=None, timeout=None: _FakeResponse(200, {"access_token": "sa-tok", "expires_in": 3600}),
    )
    clear_token_cache()
    assert auth_headers(project_root=tmp_path) == {"Authorization": "Bearer sa-tok"}
    sa_status = credentials_status(project_root=tmp_path)
    assert sa_status["ready"] is True
    assert sa_status["source"] == "env"
    clear_token_cache()

    # Broken SA does NOT fall back to API key
    monkeypatch.setenv("NOVA_GOOGLE_TTS_CREDENTIALS", str(tmp_path / "missing.json"))
    with pytest.raises(GoogleAuthError):
        auth_headers(project_root=tmp_path)

    # ADC fallback when neither SA nor API key is configured
    monkeypatch.delenv("NOVA_GOOGLE_TTS_CREDENTIALS", raising=False)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_API_KEY", raising=False)
    env_file.unlink()
    monkeypatch.setattr("nova_tts.google_auth._adc_bearer_token", lambda: "adc-tok")
    assert auth_headers(project_root=tmp_path) == {"Authorization": "Bearer adc-tok"}
    adc_status = credentials_status(project_root=tmp_path)
    assert adc_status["ready"] is True
    assert adc_status["source"] == "adc"



@pytest.fixture
def configure_script():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "configure-google-tts.py"
    spec = importlib.util.spec_from_file_location("configure_google_tts", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_configure_google_tts_script_writes_credentials_and_api_key_with_0600(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configure_script
) -> None:
    mod = configure_script
    real_replace, modes = os.replace, []

    def replace(source, target):
        modes.append(os.stat(source).st_mode & 0o777)
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", replace)

    _, pem = _generate_rsa_keypair()
    sa_path = _write_service_account(tmp_path / "secrets" / "sa.json", pem)
    env_path = tmp_path / "config" / "google_tts.env"

    # Mode 1: Service Account JSON
    mod.write_google_tts_env(env_path, mode="credentials", value=str(sa_path))
    assert (env_path.stat().st_mode & 0o777) == 0o600
    assert env_path.read_text(encoding="utf-8") == f"NOVA_GOOGLE_TTS_CREDENTIALS={sa_path}\n"

    # Mode 2: API key
    mod.write_google_tts_env(env_path, mode="api_key", value="AIzaTestKey123")
    assert (env_path.stat().st_mode & 0o777) == 0o600
    assert env_path.read_text(encoding="utf-8") == "NOVA_GOOGLE_TTS_API_KEY=AIzaTestKey123\n"
    assert modes == [0o600, 0o600]


def test_configure_google_tts_script_refuses_a_symlinked_target(tmp_path: Path, configure_script) -> None:
    elsewhere = tmp_path / "elsewhere.env"
    elsewhere.write_text("old\n", encoding="utf-8")
    env_path = tmp_path / "google_tts.env"
    env_path.symlink_to(elsewhere)
    with pytest.raises(ValueError, match="symlink"):
        configure_script.write_google_tts_env(env_path, mode="api_key", value="AIzaTestKey123")
    assert env_path.is_symlink() and elsewhere.read_text(encoding="utf-8") == "old\n"


def test_configure_google_tts_script_keeps_the_old_file_when_the_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configure_script
) -> None:
    env_path = tmp_path / "google_tts.env"
    env_path.write_text("old\n", encoding="utf-8")

    def boom(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="disk full"):
        configure_script.write_google_tts_env(env_path, mode="api_key", value="AIzaTestKey123")
    assert env_path.read_text(encoding="utf-8") == "old\n"
    assert [item.name for item in tmp_path.iterdir()] == ["google_tts.env"]
