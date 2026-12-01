# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Server-side Google Cloud TTS credentials and OAuth2 token provider."""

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

from nova_core.utils.logging import logger
from nova_core.utils.paths import get_project_root

ENV_CREDENTIALS_VARS = ("NOVA_GOOGLE_TTS_CREDENTIALS", "GOOGLE_APPLICATION_CREDENTIALS")
ENV_API_KEY_VARS = ("NOVA_GOOGLE_TTS_API_KEY", "GOOGLE_TTS_API_KEY")
ENV_CONFIG_RELPATH = Path("config/google_tts.env")
DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
JWT_BEARER_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:jwt-bearer"
DEFAULT_REFRESH_MARGIN_SECONDS = 300.0
DEFAULT_HTTP_TIMEOUT_SECONDS = 10.0


class GoogleAuthError(RuntimeError):
    """Raised when Google TTS credentials cannot be safely loaded or exchanged."""

    failure_reason = "google_credentials_not_ready"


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


def _read_env_file_vars(env_path: Path, var_names: tuple[str, ...]) -> str:
    if env_path.is_symlink():
        raise GoogleAuthError("Google TTS credentials config file must not be a symlink")
    if not env_path.exists():
        return ""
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
        if key in var_names and key not in values:
            val = content.strip().strip("\"'")
            if val:
                values[key] = val
    for key in var_names:
        if key in values:
            return values[key]
    return ""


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


def _detect_raw_credentials(root: Path) -> tuple[str | None, str | None]:
    """Return ``(raw_path, source)`` before symlink/existence checks."""
    for var_name in ENV_CREDENTIALS_VARS:
        raw_value = os.getenv(var_name, "").strip()
        if raw_value:
            return raw_value, f"env:{var_name}"

    env_path = root / ENV_CONFIG_RELPATH
    if env_path.is_symlink() or env_path.exists():
        raw_file_value = _read_env_file_vars(env_path, ENV_CREDENTIALS_VARS)
        if raw_file_value:
            return raw_file_value, str(ENV_CONFIG_RELPATH)

    return None, None


def resolve_credentials_path(
    *, project_root: Path | None = None
) -> tuple[Path | None, str | None]:
    """Resolve the server-side Service Account JSON path and its configuration source."""
    root = Path(project_root) if project_root is not None else get_project_root()
    raw_value, source = _detect_raw_credentials(root)
    if not raw_value:
        return None, None
    return _resolve_non_symlink_path(raw_value, root), source



def _require_non_empty_str(payload: dict, field_name: str) -> str:
    value = payload.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise GoogleAuthError(f"Service account JSON missing required field: {field_name}")
    return value.strip()


def load_service_account(
    path: Path | None = None, *, project_root: Path | None = None
) -> ServiceAccountCredentials:
    """Load and validate a Google Cloud Service Account JSON file."""
    root = Path(project_root) if project_root is not None else get_project_root()
    if path is None:
        resolved_path, _ = resolve_credentials_path(project_root=root)
        if resolved_path is None:
            raise GoogleAuthError("Google TTS credentials are not configured")
    else:
        resolved_path = _resolve_non_symlink_path(str(path), root)

    if not resolved_path.is_file():
        raise GoogleAuthError("Google TTS credentials file not found")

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

    return ServiceAccountCredentials(
        client_email=client_email,
        private_key_pem=private_key_pem,
        token_uri=token_uri,
        private_key_id=private_key_id,
    )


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
    """Clear the module-level OAuth2 access token cache."""
    _DEFAULT_TOKEN_PROVIDER.clear_cache()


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



def google_tts_api_key(*, project_root: Path | None = None) -> str:
    """Return the fallback Google Cloud TTS API key from env or ``config/google_tts.env``."""
    for name in ENV_API_KEY_VARS:
        value = os.getenv(name, "").strip()
        if value:
            return value
    root = Path(project_root) if project_root is not None else get_project_root()
    env_path = root / ENV_CONFIG_RELPATH
    if env_path.is_symlink() or env_path.exists():
        return _read_env_file_vars(env_path, ENV_API_KEY_VARS)
    return ""


def _adc_bearer_token() -> str:
    """Return an OAuth bearer token from ADC when ``google-auth`` is installed."""
    try:
        import google.auth
        from google.auth.transport.requests import Request
    except ImportError:
        return ""
    try:
        credentials, _ = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
        if not credentials.valid:
            credentials.refresh(Request())
        return str(credentials.token or "")
    except Exception as exc:
        logger.debug("Google ADC token lookup failed: %s", exc)
        return ""


def _detect_sa_source_kind(root: Path) -> str | None:
    for var_name in ENV_CREDENTIALS_VARS:
        if os.getenv(var_name, "").strip():
            return "env"
    env_path = root / ENV_CONFIG_RELPATH
    if env_path.is_symlink():
        return "file"
    if env_path.exists():
        try:
            if _read_env_file_vars(env_path, ENV_CREDENTIALS_VARS):
                return "file"
        except GoogleAuthError:
            return "file"
    return None


def auth_headers(
    *, project_root: Path | None = None, force_refresh: bool = False
) -> dict[str, str]:
    """Return HTTP auth headers (Service Account Bearer > API key > ADC)."""
    root = Path(project_root) if project_root is not None else get_project_root()
    raw_sa, _ = _detect_raw_credentials(root)
    if raw_sa:
        token = get_access_token(project_root=root, force_refresh=force_refresh)
        return {"Authorization": f"Bearer {token}"}

    api_key = google_tts_api_key(project_root=root)
    if api_key:
        return {"X-Goog-Api-Key": api_key}

    adc_token = _adc_bearer_token()
    if adc_token:
        return {"Authorization": f"Bearer {adc_token}"}

    raise GoogleAuthError(
        "尚未設定 Google Cloud TTS 伺服器端憑證（請執行 services/tts/scripts/configure-google-tts.py "
        "設定 Service Account JSON 或 API 金鑰，或設定 NOVA_GOOGLE_TTS_CREDENTIALS 環境變數）"
    )


def credentials_status(*, project_root: Path | None = None) -> dict[str, Any]:
    """Return safe readiness and source metadata without exposing paths or secrets."""
    root = Path(project_root) if project_root is not None else get_project_root()
    sa_source_hint = _detect_sa_source_kind(root)
    try:
        resolved_path, raw_source = resolve_credentials_path(project_root=root)
        if resolved_path is not None:
            load_service_account(resolved_path, project_root=root)
            source = "env" if (raw_source or "").startswith("env:") else "file"
            msg = "Google Cloud TTS server credentials are ready."
            return {
                "configured": True,
                "ready": True,
                "source": source,
                "reason": msg,
                "error": None,
                "message": msg,
            }

        api_key = google_tts_api_key(project_root=root)
        if api_key:
            msg = "Google Cloud TTS API key is configured."
            return {
                "configured": True,
                "ready": True,
                "source": "api_key",
                "reason": msg,
                "error": None,
                "message": msg,
            }

        if _adc_bearer_token():
            msg = "Google Cloud TTS ADC credentials are ready."
            return {
                "configured": True,
                "ready": True,
                "source": "adc",
                "reason": msg,
                "error": None,
                "message": msg,
            }

        msg = "Google Cloud TTS server credentials are not configured."
        return {
            "configured": False,
            "ready": False,
            "source": "none",
            "reason": msg,
            "error": None,
            "message": msg,
        }
    except GoogleAuthError as exc:
        err = str(exc)
        return {
            "configured": sa_source_hint is not None or (root / ENV_CONFIG_RELPATH).is_symlink(),
            "ready": False,
            "source": sa_source_hint or "file",
            "reason": err,
            "error": err,
            "message": err,
        }
