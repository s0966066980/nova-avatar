# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""LLM provider discovery, model catalog probing, and endpoint helpers."""
from __future__ import annotations

from typing import Any, Dict, Optional
from urllib.parse import urlparse

from src.llm.cloud_presets import (
    CLOUD_PRESETS,
    PLACEHOLDER_API_KEYS,
    classify_openai_error,
    get_cloud_preset,
    match_cloud_preset,
    normalize_base_url,
    resolve_cloud_key_status,
    validate_openai_base_url,
)
from src.llm.llamacpp import (
    find_llama_server,
    list_gguf_models,
    openai_base_url,
    server_status,
)
from src.server.settings.common import SettingsError, register_dep, resolve_dep
from src.utils.logging import logger

register_dep("list_gguf_models", list_gguf_models)
register_dep("server_status", server_status)
register_dep("find_llama_server", find_llama_server)


def ollama_native_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[:-3]
    return url or "http://localhost:11434"


def is_ollama_endpoint(base_url: str) -> bool:
    raw = (base_url or "").lower()
    if "11434" in raw or "ollama" in raw:
        return True
    host = (urlparse(base_url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _is_embedding_model(name: str, family: str = "") -> bool:
    blob = f"{name} {family}".lower()
    return "embed" in blob or "bert" in blob


def format_bytes(size: Optional[int]) -> str:
    if not size or size <= 0:
        return ""
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            if unit in {"B", "KB"}:
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return ""


def resolve_provider(config) -> str:
    provider = (getattr(config.llm, "provider", "") or "").strip().lower()
    if provider in {"ollama", "llamacpp", "openai"}:
        return provider
    if "11434" in (config.llm.base_url or ""):
        return "ollama"
    if "8080" in (config.llm.base_url or "") or str(config.llm.model).endswith(".gguf"):
        return "llamacpp"
    return "ollama" if is_ollama_endpoint(config.llm.base_url) else "openai"


async def fetch_ollama_models(base_url: str) -> Dict[str, Any]:
    import aiohttp

    native = ollama_native_url(base_url)
    timeout = aiohttp.ClientTimeout(total=5)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            models = await _fetch_ollama_tags(session, native)
            if models is None:
                models = await _fetch_openai_models(session, base_url)
            if models is None:
                return {
                    "reachable": False,
                    "models": [],
                    "error": f"無法連線 Ollama（{native}）",
                }
            return {"reachable": True, "models": models, "error": ""}
    except Exception as exc:
        logger.warning(f"列出 Ollama 模型失敗: {exc}")
        return {
            "reachable": False,
            "models": [],
            "error": f"無法連線 Ollama（{native}）",
        }


async def _fetch_ollama_tags(session, native_url: str):
    try:
        async with session.get(f"{native_url}/api/tags") as resp:
            if resp.status != 200:
                return None
            payload = await resp.json()
    except Exception:
        return None

    items = []
    for item in payload.get("models") or []:
        name = item.get("name") or item.get("model")
        if not name or _is_embedding_model(name, (item.get("details") or {}).get("family")):
            continue
        details = item.get("details") or {}
        items.append(
            {
                "name": name,
                "size": item.get("size"),
                "size_label": format_bytes(item.get("size")),
                "family": details.get("family") or "",
                "parameter_size": details.get("parameter_size") or "",
            }
        )
    items.sort(key=lambda m: m["name"].lower())
    return items


def _build_cloud_model_entries(
    recommended: tuple[str, ...] | list[str],
    remote: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for name in recommended:
        clean = str(name or "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        items.append(
            {
                "name": clean,
                "size": None,
                "size_label": "推薦",
                "family": "",
                "parameter_size": "",
                "recommended": True,
            }
        )
    for item in remote or []:
        clean = str(item.get("name") or "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        items.append({**item, "recommended": False})
    return items


def _parse_openai_model_items(payload: dict, *, strip_models_prefix: bool) -> list[dict[str, Any]]:
    items = []
    for item in payload.get("data") or []:
        name = item.get("id")
        if strip_models_prefix and isinstance(name, str) and name.startswith("models/"):
            name = name[len("models/"):]
        if name and not _is_embedding_model(name, ""):
            items.append(
                {
                    "name": name,
                    "size": None,
                    "size_label": "",
                    "family": "",
                    "parameter_size": "",
                }
            )
    items.sort(key=lambda m: m["name"].lower())
    return items


async def _fetch_openai_models(
    session,
    base_url: str,
    *,
    api_key: str = "",
    append_v1: bool = True,
    strip_models_prefix: bool = False,
):
    url = normalize_base_url(base_url)
    if append_v1 and not url.endswith("/v1"):
        url = f"{url}/v1"
    headers = {}
    if api_key and api_key.strip().lower() not in PLACEHOLDER_API_KEYS:
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    try:
        async with session.get(f"{url}/models", headers=headers or None) as resp:
            if resp.status != 200:
                return None
            payload = await resp.json()
    except Exception:
        return None
    return _parse_openai_model_items(payload, strip_models_prefix=strip_models_prefix)


async def _probe_openai_models_catalog(
    base_url: str,
    *,
    api_key: str = "",
    strip_models_prefix: bool = False,
) -> tuple[list[dict[str, Any]] | None, str]:
    import aiohttp

    url = normalize_base_url(base_url)
    if not url:
        return None, "請先輸入端點的 Base URL"
    headers = {}
    if api_key and api_key.strip().lower() not in PLACEHOLDER_API_KEYS:
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{url}/models", headers=headers or None) as resp:
                if resp.status in {401, 403}:
                    return None, "API 金鑰無效或權限不足，請檢查伺服器端 config/llm.env"
                if resp.status == 429:
                    return None, "請求頻率或免費額度已達上限（429），暫改顯示推薦模型清單"
                if resp.status == 404:
                    return None, "端點未提供 /models 清單（可直接選擇推薦模型或手動輸入模型 ID 驗證）"
                if resp.status != 200:
                    return None, f"遠端模型清單查詢失敗（HTTP {resp.status}）"
                payload = await resp.json()
    except Exception:
        return None, "無法連線取得遠端模型清單，請檢查網路或手動輸入模型 ID"
    return _parse_openai_model_items(payload, strip_models_prefix=strip_models_prefix), ""


def probe_openai_model(base_url: str, api_key: str, model: str, *, label: str = "雲端 LLM") -> None:
    """Verify cloud/OpenAI-compatible credentials, endpoint, and model ID with a tiny request."""
    from openai import OpenAI, OpenAIError

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=15.0, max_retries=0)
    try:
        client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "OK"}],
            max_tokens=8,
            stream=False,
        )
    except OpenAIError as exc:
        _code, http_status, message = classify_openai_error(exc, label=label)
        raise SettingsError(message, status=http_status) from exc
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()


register_dep("fetch_ollama_models", fetch_ollama_models)
register_dep("_probe_openai_models_catalog", _probe_openai_models_catalog)
register_dep("probe_openai_model", probe_openai_model)


async def fetch_llm_catalog(
    config,
    *,
    cloud_preset: str = "",
    cloud_base_url: str = "",
) -> Dict[str, Any]:
    extra_dir = getattr(config.llm, "llamacpp_dir", "") or ""
    host = getattr(config.llm, "llamacpp_host", "127.0.0.1") or "127.0.0.1"
    port = int(getattr(config.llm, "llamacpp_port", 8080) or 8080)
    ggufs = resolve_dep("list_gguf_models", list_gguf_models)(extra_dir)
    llama_status = resolve_dep("server_status", server_status)(host, port)
    binary = resolve_dep("find_llama_server", find_llama_server)()
    ollama = await resolve_dep("fetch_ollama_models", fetch_ollama_models)(
        config.llm.base_url if "11434" in (config.llm.base_url or "") else "http://localhost:11434/v1"
    )

    current_provider = resolve_provider(config)
    cfg_base_url = str(getattr(config.llm, "base_url", "") or "")
    cfg_api_key = str(getattr(config.llm, "api_key", "") or "")
    presets_payload = []
    for preset in CLOUD_PRESETS:
        preset_url = cloud_base_url.strip() if preset.id == "custom" and cloud_base_url.strip() else preset.base_url
        key_status = resolve_cloud_key_status(
            preset_id=preset.id,
            base_url=preset_url,
            config_api_key=cfg_api_key if current_provider == "openai" and match_cloud_preset(cfg_base_url) == preset.id else "",
            config_base_url=cfg_base_url if current_provider == "openai" else "",
        )
        presets_payload.append(preset.to_public_dict(key_status=key_status))

    selected_preset_id = (cloud_preset or "").strip().lower()
    if not selected_preset_id:
        selected_preset_id = match_cloud_preset(cfg_base_url) if current_provider == "openai" else "gemini"
    selected_preset = get_cloud_preset(selected_preset_id) or get_cloud_preset("custom")
    if selected_preset.id == "custom":
        effective_cloud_url = (cloud_base_url or "").strip()
        if not effective_cloud_url:
            effective_cloud_url = (
                cfg_base_url
                if current_provider == "openai" and match_cloud_preset(cfg_base_url) == "custom"
                else ""
            )
    else:
        effective_cloud_url = selected_preset.base_url

    url_error = ""
    if effective_cloud_url and selected_preset.id == "custom":
        try:
            effective_cloud_url = validate_openai_base_url(effective_cloud_url)
        except ValueError as exc:
            url_error = str(exc)

    active_key_status = resolve_cloud_key_status(
        preset_id=selected_preset.id,
        base_url=effective_cloud_url,
        config_api_key=cfg_api_key if current_provider == "openai" else "",
        config_base_url=cfg_base_url if current_provider == "openai" else "",
    )

    cloud_reachable = False
    cloud_error = url_error or active_key_status["error"]
    remote_models: list[dict[str, Any]] | None = None
    if not cloud_error:
        if selected_preset.requires_api_key and not active_key_status["configured"]:
            cloud_error = (
                f"尚未設定 {selected_preset.label} API 金鑰，請在伺服器端 config/llm.env 設定 {active_key_status['expected_env_var']}"
            )
        elif effective_cloud_url:
            remote_models, probe_error = await resolve_dep(
                "_probe_openai_models_catalog", _probe_openai_models_catalog
            )(
                effective_cloud_url,
                api_key=active_key_status["api_key"],
                strip_models_prefix=(selected_preset.id == "gemini"),
            )
            if remote_models is not None:
                cloud_reachable = True
            else:
                cloud_error = probe_error
        else:
            cloud_error = "請先選擇雲端預設供應商或輸入自訂 Base URL"

    cloud_models = _build_cloud_model_entries(selected_preset.recommended_models, remote_models)

    return {
        "current": {
            "provider": current_provider,
            "model": config.llm.model,
            "base_url": config.llm.base_url,
            "cloud_preset": match_cloud_preset(cfg_base_url) if current_provider == "openai" else selected_preset.id,
        },
        "providers": {
            "ollama": {
                "id": "ollama",
                "label": "Ollama",
                "reachable": ollama.get("reachable", False),
                "error": ollama.get("error", ""),
                "models": ollama.get("models") or [],
                "base_url": "http://localhost:11434/v1",
            },
            "llamacpp": {
                "id": "llamacpp",
                "label": "llama.cpp",
                "reachable": bool(binary) or bool(ggufs),
                "error": "" if (binary or ggufs) else "找不到 llama-server 或 GGUF 模型",
                "models": ggufs,
                "base_url": openai_base_url(host, port),
                "server_running": llama_status["running"],
                "binary": llama_status["binary"],
            },
            "openai": {
                "id": "openai",
                "label": "雲端 API (OpenAI 相容)",
                "reachable": cloud_reachable,
                "error": cloud_error,
                "models": cloud_models,
                "base_url": effective_cloud_url,
                "preset": selected_preset.id,
                "key_configured": bool(active_key_status["configured"]),
                "expected_env_var": active_key_status["expected_env_var"],
                "key_source": active_key_status["source"],
                "presets": presets_payload,
            },
        },
    }
