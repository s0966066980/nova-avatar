# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Cloud LLM provider presets and server-side credential resolution."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import os
from pathlib import Path
import socket
from typing import Any
from urllib.parse import urlparse

from src.config.env_file import EnvFileError, read_env_values
from src.utils.paths import resolve_secret_file

ENV_CONFIG_RELPATH = Path("config/llm.env")
FALLBACK_API_KEY_ENV = "NOVA_LLM_API_KEY"
DEFAULT_KEYLESS_TOKEN = "nova-avatar-local"
PLACEHOLDER_API_KEYS = frozenset({"", "local", "ollama", "llamacpp", DEFAULT_KEYLESS_TOKEN})


class LLMAuthError(EnvFileError):
    """Raised when config/llm.env is unsafe or required cloud LLM credentials fail."""


class CloudLLMError(RuntimeError):
    """Classified runtime error from an OpenAI-compatible cloud LLM endpoint."""

    def __init__(self, error_code: str, user_message: str) -> None:
        super().__init__(user_message)
        self.error_code = error_code
        self.user_message = user_message


@dataclass(frozen=True)
class CloudProviderPreset:
    """Metadata and safe defaults for a supported cloud LLM preset."""

    id: str
    label: str
    base_url: str
    env_var: str
    recommended_models: tuple[str, ...]
    privacy_tier: str
    requires_api_key: bool = True
    alias_base_urls: tuple[str, ...] = ()

    def to_public_dict(self, *, key_status: dict[str, Any] | None = None) -> dict[str, Any]:
        status = key_status or {}
        return {
            "id": self.id,
            "label": self.label,
            "base_url": self.base_url,
            "env_var": self.env_var,
            "recommended_models": list(self.recommended_models),
            "privacy_tier": self.privacy_tier,
            "requires_api_key": self.requires_api_key,
            "key_configured": bool(status.get("configured", False)),
            "key_source": str(status.get("source", "") or ""),
            "error": str(status.get("error", "") or ""),
        }


CLOUD_PRESETS: tuple[CloudProviderPreset, ...] = (
    CloudProviderPreset(
        id="gemini",
        label="Google Gemini (AI Studio)",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        env_var="NOVA_GEMINI_API_KEY",
        recommended_models=(
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "gemini-2.5-pro",
            "gemini-3-flash",
        ),
        privacy_tier="free_training_warning",
    ),
    CloudProviderPreset(
        id="groq",
        label="Groq",
        base_url="https://api.groq.com/openai/v1",
        env_var="NOVA_GROQ_API_KEY",
        recommended_models=(
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "qwen/qwen3-32b",
        ),
        privacy_tier="standard_api",
    ),
    CloudProviderPreset(
        id="openrouter",
        label="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        env_var="NOVA_OPENROUTER_API_KEY",
        recommended_models=(
            "openrouter/free",
            "google/gemini-2.5-flash-lite:free",
            "meta-llama/llama-3.3-70b-instruct:free",
        ),
        privacy_tier="aggregator_caveat",
    ),
    CloudProviderPreset(
        id="cerebras",
        label="Cerebras",
        base_url="https://api.cerebras.ai/v1",
        env_var="NOVA_CEREBRAS_API_KEY",
        recommended_models=(
            "llama3.1-8b",
            "llama-3.3-70b",
            "qwen-3-32b",
        ),
        privacy_tier="standard_api",
    ),
    CloudProviderPreset(
        id="mistral",
        label="Mistral",
        base_url="https://api.mistral.ai/v1",
        env_var="NOVA_MISTRAL_API_KEY",
        recommended_models=(
            "mistral-small-latest",
            "open-mistral-nemo",
            "mistral-large-latest",
        ),
        privacy_tier="free_training_warning",
    ),
    CloudProviderPreset(
        id="deepseek",
        label="DeepSeek",
        base_url="https://api.deepseek.com",
        env_var="NOVA_DEEPSEEK_API_KEY",
        recommended_models=(
            "deepseek-chat",
            "deepseek-reasoner",
        ),
        privacy_tier="paid_balance",
        alias_base_urls=("https://api.deepseek.com/v1",),
    ),
    CloudProviderPreset(
        id="openai",
        label="OpenAI",
        base_url="https://api.openai.com/v1",
        env_var="NOVA_OPENAI_API_KEY",
        recommended_models=(
            "gpt-4o-mini",
            "gpt-4.1-mini",
            "gpt-4.1",
        ),
        privacy_tier="commercial_paid",
    ),
    CloudProviderPreset(
        id="custom",
        label="自訂 (OpenAI 相容)",
        base_url="",
        env_var=FALLBACK_API_KEY_ENV,
        recommended_models=(),
        privacy_tier="custom",
        requires_api_key=False,
    ),
)

_PRESETS_BY_ID: dict[str, CloudProviderPreset] = {p.id: p for p in CLOUD_PRESETS}


def normalize_base_url(base_url: str) -> str:
    """Normalize URL spacing and trailing slash without altering path semantics."""
    return (base_url or "").strip().rstrip("/")


_BLOCKED_METADATA_HOSTS = frozenset({
    "metadata.google.internal",
    "metadata.goog",
    "metadata.azure.com",
})


def _parse_ip_literal(hostname: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    cleaned = hostname.strip().strip("[]").split("%", 1)[0]
    if not cleaned:
        return None
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        try:
            packed = socket.inet_aton(cleaned)
        except OSError:
            return None
        addr = ipaddress.IPv4Address(packed)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        return addr.ipv4_mapped
    return addr


def validate_openai_base_url(base_url: str) -> str:
    """Validate an OpenAI-compatible HTTP(S) base_url and return trimmed value."""
    raw = (base_url or "").strip()
    if not raw:
        raise ValueError("請輸入雲端或自訂端點的 Base URL")
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Base URL 必須為有效的 http:// 或 https:// 位址")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Base URL 不可包含帳號或密碼資訊")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Base URL 連接埠格式不正確") from exc
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("Base URL 必須包含有效的主機名稱")
    if hostname in _BLOCKED_METADATA_HOSTS:
        raise ValueError("Base URL 不可指向雲端中繼資料服務")
    addr = _parse_ip_literal(hostname)
    if addr is not None and (addr.is_link_local or addr.is_unspecified or addr.is_multicast):
        raise ValueError("Base URL 不可指向 link-local、中繼資料或未指定位址")
    return raw


def get_cloud_preset(preset_id: str) -> CloudProviderPreset | None:
    return _PRESETS_BY_ID.get((preset_id or "").strip().lower())


def match_cloud_preset(base_url: str) -> str:
    """Infer preset ID from an OpenAI-compatible base_url, returning 'custom' if unmatched."""
    normalized = normalize_base_url(base_url).lower()
    if not normalized:
        return "custom"
    for preset in CLOUD_PRESETS:
        if not preset.base_url:
            continue
        candidates = (preset.base_url, *preset.alias_base_urls)
        if any(normalized == normalize_base_url(candidate).lower() for candidate in candidates):
            return preset.id
    return "custom"


def read_llm_env_values(*, project_root: Path | None = None) -> dict[str, str]:
    """Read server-side llm.env values, raising LLMAuthError on symlink."""
    env_path, label, _ = resolve_secret_file(ENV_CONFIG_RELPATH, project_root=project_root)
    try:
        return read_env_values(env_path, label="LLM API")
    except EnvFileError as exc:
        raise LLMAuthError(f"{label} 不可為符號連結或無法讀取，請改用一般檔案") from exc


def resolve_cloud_key_status(
    preset_id: str = "",
    base_url: str = "",
    *,
    config_api_key: str = "",
    config_base_url: str = "",
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Resolve non-secret server credential state for a cloud preset or base URL."""
    resolved_id = (preset_id or "").strip().lower()
    preset = get_cloud_preset(resolved_id) if resolved_id else get_cloud_preset(match_cloud_preset(base_url))
    if preset is None:
        preset = _PRESETS_BY_ID["custom"]
    # Never attach a preset-specific API key to a URL that does not match that preset.
    if base_url and preset.id != "custom" and match_cloud_preset(base_url) != preset.id:
        preset = _PRESETS_BY_ID["custom"]
    expected_var = preset.env_var or FALLBACK_API_KEY_ENV
    candidate_vars = (expected_var,) if expected_var == FALLBACK_API_KEY_ENV else (expected_var, FALLBACK_API_KEY_ENV)

    for var_name in candidate_vars:
        env_val = os.getenv(var_name, "").strip()
        if env_val and env_val not in PLACEHOLDER_API_KEYS:
            return {
                "api_key": env_val,
                "configured": True,
                "source": f"環境變數 {var_name}",
                "expected_env_var": expected_var,
                "error": "",
            }

    _, env_label, _ = resolve_secret_file(ENV_CONFIG_RELPATH, project_root=project_root)
    try:
        env_values = read_llm_env_values(project_root=project_root)
    except LLMAuthError as exc:
        return {
            "api_key": "",
            "configured": False,
            "source": "",
            "expected_env_var": expected_var,
            "error": str(exc),
        }

    for var_name in candidate_vars:
        file_val = (env_values.get(var_name) or "").strip()
        if file_val and file_val not in PLACEHOLDER_API_KEYS:
            return {
                "api_key": file_val,
                "configured": True,
                "source": f"{env_label} ({var_name})",
                "expected_env_var": expected_var,
                "error": "",
            }

    raw_cfg = (config_api_key or "").strip()
    cfg_url_matches = True
    if config_base_url or (preset.id == "custom" and base_url):
        norm_target = normalize_base_url(base_url).lower()
        norm_cfg = normalize_base_url(config_base_url).lower()
        cfg_url_matches = bool(norm_target and norm_cfg and norm_target == norm_cfg)
    if raw_cfg and raw_cfg.lower() not in PLACEHOLDER_API_KEYS and cfg_url_matches:
        return {
            "api_key": raw_cfg,
            "configured": True,
            "source": "伺服器主設定",
            "expected_env_var": expected_var,
            "error": "",
        }

    return {
        "api_key": "",
        "configured": False,
        "source": "",
        "expected_env_var": expected_var,
        "error": "",
    }


def resolve_llm_api_key(
    config,
    *,
    preset_id: str = "",
    base_url: str = "",
    explicit_api_key: str = "",
    project_root: Path | None = None,
) -> str:
    """Resolve the effective API key for any LLM backend without leaking secrets."""
    llm_cfg = getattr(config, "llm", None) if config is not None else None
    provider = str(getattr(llm_cfg, "provider", "") or "").strip().lower()
    if provider == "llamacpp":
        return (explicit_api_key or getattr(llm_cfg, "api_key", "") or "llamacpp").strip() or "llamacpp"
    if provider == "ollama":
        return (explicit_api_key or getattr(llm_cfg, "api_key", "") or "ollama").strip() or "ollama"

    effective_base_url = base_url or str(getattr(llm_cfg, "base_url", "") or "")
    cfg_key = str(getattr(llm_cfg, "api_key", "") or "")
    cfg_base_url = str(getattr(llm_cfg, "base_url", "") or "")
    status = resolve_cloud_key_status(
        preset_id=preset_id,
        base_url=effective_base_url,
        config_api_key=cfg_key,
        config_base_url=cfg_base_url,
        project_root=project_root,
    )
    if status["error"]:
        raise LLMAuthError(status["error"])
    if status["api_key"]:
        return status["api_key"]
    explicit = (explicit_api_key or "").strip()
    if explicit:
        return explicit
    return DEFAULT_KEYLESS_TOKEN


def strip_ollama_extra_body(extra_body: dict[str, Any] | None) -> dict[str, Any]:
    """Return a shallow copy of extra_body without Ollama-only parameters."""
    cleaned = dict(extra_body or {})
    for key in ("reasoning_effort", "think", "keep_alive", "options"):
        cleaned.pop(key, None)
    return cleaned


def classify_openai_error(exc: Exception, *, label: str = "雲端 LLM") -> tuple[str, int, str]:
    """Map an OpenAI SDK exception to (error_code, http_status, localized_message)."""
    status = getattr(exc, "status_code", None)
    name = type(exc).__name__
    if status in {401, 403} or name in {"AuthenticationError", "PermissionDeniedError"}:
        return (
            "llm_auth_error",
            400,
            f"{label} API 金鑰無效或無存取權限（HTTP {status or 401}），請檢查伺服器端 config/llm.env",
        )
    if status == 404 or name == "NotFoundError":
        return (
            "llm_model_not_found",
            400,
            f"找不到指定的 {label} 模型或端點路徑有誤（404），請確認模型 ID 與 Base URL",
        )
    if status == 429 or name == "RateLimitError":
        return (
            "llm_rate_limit",
            429,
            f"{label} 免費額度或請求頻率已達上限（429），請稍候再試或切換至本機模型",
        )
    if name in {"APITimeoutError", "APIConnectionError"}:
        return (
            "pipeline_error",
            502,
            f"無法連線至 {label} 端點（連線逾時或網路異常），請檢查網路或端點位址",
        )
    return (
        "pipeline_error",
        400 if status == 400 else 502,
        f"{label} 端點回傳錯誤（{status or name}），請檢查模型名稱與端點相容性",
    )
