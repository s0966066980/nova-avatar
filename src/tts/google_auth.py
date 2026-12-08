# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Server-side Google Cloud TTS Service Account credentials and OAuth2 token provider."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable
from urllib.parse import urlparse

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
import requests

from src.utils.paths import get_project_root, get_secrets_dir

ENV_CREDENTIALS_VARS = ("NOVA_GOOGLE_TTS_CREDENTIALS", "GOOGLE_APPLICATION_CREDENTIALS")
ENV_CONFIG_RELPATH = Path("config/google_tts.env")
DEFAULT_CREDENTIALS_FILENAME = "google-tts-sa.json"
DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
JWT_BEARER_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:jwt-bearer"
DEFAULT_REFRESH_MARGIN_SECONDS = 300.0
DEFAULT_HTTP_TIMEOUT_SECONDS = 10.0


class GoogleAuthError(RuntimeError):
    """Raised when Google TTS credentials cannot be safely loaded or exchanged."""


@dataclass(frozen=True)
class ServiceAccountCredentials:
    """Validated Google Cloud Service Account credentials."""

    client_email: str
    private_key_pem: str = field(repr=False)
    token_uri: str = DEFAULT_TOKEN_URI
    private_key_id: str | None = None
    _private_key: rsa.RSAPrivateKey = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        try:
            key = serialization.load_pem_private_key(
                self.private_key_pem.encode("utf-8"),
                password=None,
            )
        except (TypeError, ValueError) as exc:
            raise GoogleAuthError("Invalid service account RSA private key") from exc
        if not isinstance(key, rsa.RSAPrivateKey):
            raise GoogleAuthError("Service account private key must be an RSA key")
        object.__setattr__(self, "_private_key", key)


def read_env_values(env_path: Path) -> dict[str, str]:
    """Read key=value settings from a non-symlink env file safely."""
    if env_path.is_symlink():
        raise GoogleAuthError("Google TTS credentials config file must not be a symlink")
    if not env_path.exists():
        return {}
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise GoogleAuthError("Failed to read Google TTS credentials config file") from exc

    values: dict[str, str] = {}
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, content = line.partition("=")
        if not sep:
            continue
        key = name.strip()
        value = content.strip().strip("\"'")
        if key and value:
            values[key] = value
    return values


def _resolve_env_location(
    project_root: Path | None,
) -> tuple[Path, str, Path | None]:
    """Return ``(env_path, source_label, active_secrets_dir)``."""
    if project_root is not None:
        return Path(project_root) / ENV_CONFIG_RELPATH, str(ENV_CONFIG_RELPATH), None
    if os.getenv("NOVA_AVATAR_SECRETS_DIR", "").strip():
        secrets_dir = get_secrets_dir()
        return secrets_dir / ENV_CONFIG_RELPATH.name, f"secrets/{ENV_CONFIG_RELPATH.name}", secrets_dir
    return get_project_root() / ENV_CONFIG_RELPATH, str(ENV_CONFIG_RELPATH), None


def read_env_setting(var_name: str, *, project_root: Path | None = None) -> str:
    """Read an optional setting from OS environment or server-side google_tts.env."""
    env_value = os.getenv(var_name, "").strip()
    if env_value:
        return env_value
    env_path, _, _ = _resolve_env_location(project_root)
    if not env_path.is_symlink() and not env_path.exists():
        return ""
    return read_env_values(env_path).get(var_name, "")


def _read_env_file_credential(env_path: Path) -> str:
    values = read_env_values(env_path)
    for var_name in ENV_CREDENTIALS_VARS:
        if var_name in values:
            return values[var_name]
    return ""


def read_service_account_project_id(*, project_root: Path | None = None) -> str | None:
    """Return the optional ``project_id`` from the configured Service Account JSON."""
    try:
        resolved_path, _ = resolve_credentials_path(project_root=project_root)
        if resolved_path is None or not resolved_path.is_file():
            return None
        payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    except (GoogleAuthError, OSError, ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    project_id = str(payload.get("project_id") or "").strip()
    return project_id or None


def _resolve_non_symlink_path(raw_path: str, project_root: Path) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        parts = candidate.parts
        current = Path(parts[0])
        if current.is_symlink():
            raise GoogleAuthError("Google TTS credentials path must not be a symlink")
        rest = parts[1:]
    else:
        current = project_root
        rest = candidate.parts

    for part in rest:
        current = current / part
        if current.is_symlink():
            raise GoogleAuthError("Google TTS credentials path must not be a symlink")
    return current.resolve()


def _detect_raw_credentials(
    project_root: Path | None,
) -> tuple[str | None, str | None, Path | None]:
    """Return ``(raw_path, source, active_secrets_dir)`` before symlink/existence checks."""
    env_path, env_label, secrets_dir = _resolve_env_location(project_root)
    for var_name in ENV_CREDENTIALS_VARS:
        raw_value = os.getenv(var_name, "").strip()
        if raw_value:
            return raw_value, f"env:{var_name}", secrets_dir

    if env_path.is_symlink() or env_path.exists():
        raw_file_value = _read_env_file_credential(env_path)
        if raw_file_value:
            return raw_file_value, env_label, secrets_dir

    if secrets_dir is not None:
        default_sa = secrets_dir / DEFAULT_CREDENTIALS_FILENAME
        if default_sa.is_symlink() or default_sa.exists():
            return DEFAULT_CREDENTIALS_FILENAME, f"secrets/{DEFAULT_CREDENTIALS_FILENAME}", secrets_dir

    return None, None, secrets_dir


def resolve_credentials_path(
    *, project_root: Path | None = None
) -> tuple[Path | None, str | None]:
    """Resolve the server-side Service Account JSON path and its configuration source."""
    root = Path(project_root) if project_root is not None else get_project_root()
    raw_value, source, secrets_dir = _detect_raw_credentials(project_root)
    if not raw_value:
        return None, None
    candidate = Path(raw_value)
    if not candidate.is_absolute() and secrets_dir is not None:
        secret_candidate = secrets_dir / candidate
        if secret_candidate.is_symlink() or secret_candidate.exists():
            return _resolve_non_symlink_path(raw_value, secrets_dir), source
    return _resolve_non_symlink_path(raw_value, root), source


_SERVICE_ACCOUNT_CACHE_LOCK = threading.Lock()
_SERVICE_ACCOUNT_CACHE: dict[str, tuple[int, int, ServiceAccountCredentials]] = {}


def _require_non_empty_str(payload: dict, field_name: str) -> str:
    value = payload.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise GoogleAuthError(f"Service account JSON missing required field: {field_name}")
    return value.strip()


def load_service_account(
    path: Path | None = None, *, project_root: Path | None = None
) -> ServiceAccountCredentials:
    """Load and validate a Google Cloud Service Account JSON file."""
    if path is None:
        resolved_path, _ = resolve_credentials_path(project_root=project_root)
        if resolved_path is None:
            raise GoogleAuthError("Google TTS credentials are not configured")
    else:
        root = Path(project_root) if project_root is not None else get_project_root()
        resolved_path = _resolve_non_symlink_path(str(path), root)

    try:
        stat_result = resolved_path.stat()
    except OSError as exc:
        raise GoogleAuthError("Google TTS credentials file not found") from exc

    if not resolved_path.is_file():
        raise GoogleAuthError("Google TTS credentials file not found")

    cache_key = str(resolved_path)
    cache_stamp = (int(stat_result.st_mtime_ns), int(stat_result.st_size))
    with _SERVICE_ACCOUNT_CACHE_LOCK:
        cached_entry = _SERVICE_ACCOUNT_CACHE.get(cache_key)
        if cached_entry is not None and (cached_entry[0], cached_entry[1]) == cache_stamp:
            return cached_entry[2]

    try:
        raw_text = resolved_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise GoogleAuthError("Failed to read Google TTS credentials file") from exc

    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise GoogleAuthError("Invalid Google TTS service account JSON") from exc

    if not isinstance(payload, dict):
        raise GoogleAuthError("Invalid Google TTS service account JSON")

    if payload.get("type") != "service_account":
        raise GoogleAuthError("Invalid Google TTS credential type; expected service_account")

    client_email = _require_non_empty_str(payload, "client_email")
    private_key_pem = _require_non_empty_str(payload, "private_key")
    token_uri = _require_non_empty_str(payload, "token_uri")
    parsed_uri = urlparse(token_uri)
    if parsed_uri.scheme != "https" or not parsed_uri.netloc:
        raise GoogleAuthError("Service account token_uri must be a valid HTTPS URL")

    raw_kid = payload.get("private_key_id")
    private_key_id = raw_kid.strip() if isinstance(raw_kid, str) and raw_kid.strip() else None

    creds = ServiceAccountCredentials(
        client_email=client_email,
        private_key_pem=private_key_pem,
        token_uri=token_uri,
        private_key_id=private_key_id,
    )
    with _SERVICE_ACCOUNT_CACHE_LOCK:
        _SERVICE_ACCOUNT_CACHE[cache_key] = (cache_stamp[0], cache_stamp[1], creds)
    return creds


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _json_segment(obj: dict) -> str:
    raw = json.dumps(obj, separators=(",", ":"), sort_keys=False).encode("utf-8")
    return _b64url_encode(raw)


def build_jwt_assertion(
    credentials: ServiceAccountCredentials,
    *,
    now: float | None = None,
    scope: str = CLOUD_PLATFORM_SCOPE,
    lifetime_seconds: int = 3600,
) -> str:
    """Create and sign an RS256 OAuth2 JWT assertion for a Service Account."""
    issued_at = int(time.time() if now is None else now)
    header: dict[str, str] = {"alg": "RS256", "typ": "JWT"}
    if credentials.private_key_id:
        header["kid"] = credentials.private_key_id

    audience = credentials.token_uri or DEFAULT_TOKEN_URI
    claims = {
        "iss": credentials.client_email,
        "scope": scope,
        "aud": audience,
        "iat": issued_at,
        "exp": issued_at + max(1, int(lifetime_seconds)),
    }
    signing_input = f"{_json_segment(header)}.{_json_segment(claims)}".encode("ascii")
    signature = credentials._private_key.sign(
        signing_input,
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    return f"{signing_input.decode('ascii')}.{_b64url_encode(signature)}"


@dataclass(frozen=True)
class _CachedToken:
    access_token: str = field(repr=False)
    refresh_at: float
    expires_at: float
    file_key: tuple[str, int]


class GoogleTokenProvider:
    """Thread-safe OAuth2 access token provider with proactive pre-expiry refresh."""

    def __init__(
        self,
        *,
        project_root: Path | None = None,
        http_post: Callable[..., Any] | None = None,
        clock: Callable[[], float] | None = None,
        refresh_margin_seconds: float = DEFAULT_REFRESH_MARGIN_SECONDS,
        timeout_seconds: float = DEFAULT_HTTP_TIMEOUT_SECONDS,
    ) -> None:
        self._project_root = Path(project_root) if project_root is not None else None
        self._http_post = http_post
        self._clock = clock or time.time
        self._refresh_margin_seconds = max(0.0, float(refresh_margin_seconds))
        self._timeout_seconds = max(1.0, float(timeout_seconds))
        self._lock = threading.Lock()
        self._cached: _CachedToken | None = None

    def clear_cache(self) -> None:
        with self._lock:
            self._cached = None

    def get_access_token(
        self,
        *,
        project_root: Path | None = None,
        force_refresh: bool = False,
    ) -> str:
        """Return a valid cached OAuth2 access token or exchange a fresh JWT assertion."""
        root = Path(project_root) if project_root is not None else self._project_root
        with self._lock:
            resolved_path, _ = resolve_credentials_path(project_root=root)
            if resolved_path is None:
                raise GoogleAuthError("Google TTS credentials are not configured")

            try:
                mtime_ns = resolved_path.stat().st_mtime_ns
            except OSError as exc:
                raise GoogleAuthError("Google TTS credentials file not found") from exc

            file_key = (str(resolved_path), mtime_ns)
            now = float(self._clock())
            if (
                not force_refresh
                and self._cached is not None
                and self._cached.file_key == file_key
                and now < self._cached.refresh_at
            ):
                return self._cached.access_token

            creds = load_service_account(resolved_path, project_root=root)
            token, expires_in = self._exchange_token(creds, now)
            effective_margin = min(self._refresh_margin_seconds, max(0.0, expires_in * 0.5))
            expires_at = now + expires_in
            refresh_at = expires_at - effective_margin
            self._cached = _CachedToken(
                access_token=token,
                refresh_at=refresh_at,
                expires_at=expires_at,
                file_key=file_key,
            )
            return token

    def _exchange_token(
        self, creds: ServiceAccountCredentials, now: float
    ) -> tuple[str, float]:
        assertion = build_jwt_assertion(creds, now=now)
        token_uri = creds.token_uri or DEFAULT_TOKEN_URI
        post_fn = self._http_post or requests.post
        try:
            response = post_fn(
                token_uri,
                data={
                    "grant_type": JWT_BEARER_GRANT_TYPE,
                    "assertion": assertion,
                },
                timeout=self._timeout_seconds,
            )
        except requests.RequestException as exc:
            raise GoogleAuthError("Failed to contact Google OAuth2 token endpoint") from exc

        status_code = getattr(response, "status_code", None)
        if status_code != 200:
            raise GoogleAuthError(f"Google OAuth2 token exchange failed (HTTP {status_code})")

        try:
            payload = response.json()
        except ValueError as exc:
            raise GoogleAuthError("Google OAuth2 token response was not valid JSON") from exc

        if not isinstance(payload, dict):
            raise GoogleAuthError("Google OAuth2 token response was not a JSON object")

        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token.strip():
            raise GoogleAuthError("Google OAuth2 token response missing access_token")

        raw_expires = payload.get("expires_in", 3600)
        try:
            expires_in = float(raw_expires)
        except (TypeError, ValueError):
            expires_in = 3600.0
        if expires_in <= 0:
            expires_in = 1.0

        return access_token.strip(), expires_in


_DEFAULT_TOKEN_PROVIDER = GoogleTokenProvider()


def clear_token_cache() -> None:
    """Clear the module-level OAuth2 access token and parsed credential caches."""
    _DEFAULT_TOKEN_PROVIDER.clear_cache()
    with _SERVICE_ACCOUNT_CACHE_LOCK:
        _SERVICE_ACCOUNT_CACHE.clear()


def get_access_token(
    *,
    project_root: Path | None = None,
    force_refresh: bool = False,
) -> str:
    """Return an OAuth2 access token using the shared module-level token provider."""
    return _DEFAULT_TOKEN_PROVIDER.get_access_token(
        project_root=project_root,
        force_refresh=force_refresh,
    )


def _detect_source_for_status(project_root: Path | None) -> str | None:
    for var_name in ENV_CREDENTIALS_VARS:
        if os.getenv(var_name, "").strip():
            return f"env:{var_name}"
    env_path, env_label, secrets_dir = _resolve_env_location(project_root)
    if env_path.is_symlink() or env_path.exists():
        return env_label
    if secrets_dir is not None:
        default_sa = secrets_dir / DEFAULT_CREDENTIALS_FILENAME
        if default_sa.is_symlink() or default_sa.exists():
            return f"secrets/{DEFAULT_CREDENTIALS_FILENAME}"
    return None


def credentials_status(*, project_root: Path | None = None) -> dict[str, Any]:
    """Return safe readiness and source metadata without exposing paths or secrets."""
    source_hint = _detect_source_for_status(project_root)
    try:
        resolved_path, source = resolve_credentials_path(project_root=project_root)
        if resolved_path is None:
            return {
                "configured": False,
                "ready": False,
                "source": None,
                "error": None,
                "message": "Google Cloud TTS server credentials are not configured.",
            }
        load_service_account(resolved_path, project_root=project_root)
        return {
            "configured": True,
            "ready": True,
            "source": source,
            "error": None,
            "message": "Google Cloud TTS server credentials are ready.",
        }
    except GoogleAuthError as exc:
        err = str(exc)
        return {
            "configured": source_hint is not None,
            "ready": False,
            "source": source_hint,
            "error": err,
            "message": err,
        }
