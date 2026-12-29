# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""LLM model switching, cloud preset resolution, assistant profile, and reply rules."""
from __future__ import annotations

from typing import Any, Dict, Optional

from src.llm.base import (
    DEFAULT_RESPONSE_MAX_CHARS,
    load_system_prompt,
    response_token_budget,
    validate_response_max_chars,
)
from src.llm.cloud_presets import (
    get_cloud_preset,
    match_cloud_preset,
    resolve_cloud_key_status,
    resolve_llm_api_key,
    validate_openai_base_url,
)
from src.llm.llamacpp import ensure_server
from src.llm.rules import default_rules, rules_from_config, snapshot_from_config, validate_rules
from src.llm.service import switch_llm_endpoint
from src.server.settings.common import (
    _RULES_LOCK,
    SettingsError,
    persist_overrides,
    register_dep,
    resolve_dep,
)
from src.server.settings.llm_catalog import (  # noqa: F401
    _build_cloud_model_entries,
    _fetch_ollama_tags,
    _fetch_openai_models,
    _is_embedding_model,
    _probe_openai_models_catalog,
    fetch_llm_catalog,
    fetch_ollama_models,
    format_bytes,
    is_ollama_endpoint,
    ollama_native_url,
    probe_openai_model,
    resolve_provider,
)
from src.server.settings.stage import validate_board_max_items
from src.utils.logging import logger

register_dep("ensure_server", ensure_server)
register_dep("switch_llm_endpoint", switch_llm_endpoint)


def assistant_profile_snapshot(config) -> Dict[str, Any]:
    """Return the profile currently effective for this process, including migration."""
    profile = getattr(config.llm, "assistant_profile", None)
    return {
        "assistant_name": str(getattr(profile, "assistant_name", "") or ""),
        "system_prompt": load_system_prompt(config),
        "restriction_prompt": str(getattr(profile, "restriction_prompt", "") or ""),
        "output_locale": str(getattr(profile, "output_locale", "zh-TW") or "zh-TW"),
        "enforce_output_locale": bool(getattr(profile, "enforce_output_locale", True)),
        "forbidden_self_names": list(getattr(profile, "forbidden_self_names", []) or []),
    }


def validate_assistant_profile(values: Any) -> Dict[str, Any]:
    if not isinstance(values, dict):
        raise SettingsError("助手設定必須是物件")
    name = str(values.get("assistant_name", "") or "").strip()
    prompt = str(values.get("system_prompt", "") or "").strip()
    restrictions = str(values.get("restriction_prompt", "") or "").strip()
    locale = str(values.get("output_locale", "zh-TW") or "zh-TW").strip()
    enabled = values.get("enforce_output_locale", True)
    forbidden = values.get("forbidden_self_names", [])
    if not prompt:
        raise SettingsError("System Prompt 不可為空")
    if len(name) > 200 or len(prompt) > 8000 or len(restrictions) > 8000:
        raise SettingsError("助手名稱、System Prompt 或限制 Prompt 超過長度限制")
    if locale not in {"zh-TW", "en-US", "ja-JP", "ko-KR"}:
        raise SettingsError("輸出語系只支援 zh-TW、en-US、ja-JP 或 ko-KR")
    if not isinstance(enabled, bool):
        raise SettingsError("強制語系正規化必須是布林值")
    if not isinstance(forbidden, list) or not all(isinstance(item, str) for item in forbidden):
        raise SettingsError("禁止自稱名稱必須是字串陣列")
    return {
        "assistant_name": name,
        "system_prompt": prompt,
        "restriction_prompt": restrictions,
        "output_locale": locale,
        "enforce_output_locale": enabled,
        "forbidden_self_names": [item.strip() for item in forbidden if item.strip()][:100],
    }


def _cloud_llm_snapshot(config) -> Dict[str, Any]:
    llm = config.llm
    base_url = str(getattr(llm, "base_url", "") or "")
    preset_id = match_cloud_preset(base_url)
    status = resolve_cloud_key_status(
        preset_id=preset_id,
        base_url=base_url,
        config_api_key=str(getattr(llm, "api_key", "") or ""),
        config_base_url=base_url,
    )
    return {
        "cloud_preset": preset_id,
        "key_configured": bool(status.get("configured", False)),
        "expected_env_var": str(status.get("expected_env_var", "NOVA_LLM_API_KEY") or "NOVA_LLM_API_KEY"),
        "key_source": str(status.get("source", "") or ""),
    }


def llm_snapshot(config) -> Dict[str, Any]:
    """Return the LLM section of current_snapshot."""
    llm = config.llm
    return {
        "model": llm.model,
        "base_url": llm.base_url,
        "provider": resolve_provider(config),
        **_cloud_llm_snapshot(config),
        "system_prompt": load_system_prompt(config),
        "assistant_profile": assistant_profile_snapshot(config),
        "response_max_chars": int(getattr(llm, "response_max_chars", DEFAULT_RESPONSE_MAX_CHARS)),
        "board_max_items": validate_board_max_items(getattr(getattr(llm, "board", None), "max_items", 8)),
        "semantic_wait_seconds": float(getattr(config.reply_streaming, "semantic_wait_seconds", 0.5) or 0.5),
        "reply_rules": rules_from_config(config),
    }


def reply_rules_snapshot(config) -> Dict[str, Any]:
    """Return the currently published Rule snapshot and editable defaults."""
    return {
        "rules": rules_from_config(config),
        "defaults": {"revision": 1, **default_rules()},
        "limits": {"max_rule_chars": 12000, "max_total_chars": 24000},
    }


def _check_expected_revision(expected_revision: Any, current_revision: int, current_snapshot_dict: Dict[str, Any]) -> None:
    if expected_revision is None:
        return
    try:
        expected = int(expected_revision)
    except (TypeError, ValueError) as exc:
        raise SettingsError("expected_revision 必須是整數") from exc
    if isinstance(expected_revision, bool) or (
        isinstance(expected_revision, float) and not expected_revision.is_integer()
    ):
        raise SettingsError("expected_revision 必須是整數")
    if expected != current_revision:
        raise SettingsError(
            "Rule 版本已更新，請重新載入後再儲存",
            status=409,
            extra={"current": current_snapshot_dict},
        )


def apply_reply_rules(config, values: Any, expected_revision: Any = None) -> Dict[str, Any]:
    """Validate, persist and publish all three rules as one version."""
    if not isinstance(values, dict):
        raise SettingsError("Rule 必須是物件")
    with _RULES_LOCK:
        current = snapshot_from_config(config)
        _check_expected_revision(expected_revision, current.revision, current.as_dict())
        try:
            checked = validate_rules(values, revision=current.revision + 1)
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc
        rule_config = getattr(config.llm, "reply_rules", None)
        if rule_config is None:
            from src.config.schema import ReplyRulesConfig

            rule_config = ReplyRulesConfig()
            config.llm.reply_rules = rule_config
        rule_config.revision = int(checked["revision"])
        rule_config.activation = str(checked["activation"])
        rule_config.speech = str(checked["speech"])
        rule_config.board = str(checked["board"])
        try:
            persist_overrides(config)
        except Exception as exc:
            rule_config.revision = current.revision
            rule_config.activation = current.activation
            rule_config.speech = current.speech
            rule_config.board = current.board
            raise SettingsError(f"儲存 Rule 失敗：{exc}", status=500) from exc
        return {
            "rules": rules_from_config(config),
            "applied_revision": int(checked["revision"]),
        }


def apply_llm_behavior(config, assistant_profile: Any, rules: Any, expected_revision: Any = None) -> Dict[str, Any]:
    """Save the model-independent persona and Rules together, without loading a model."""
    from src.config.schema import AssistantProfileConfig, ReplyRulesConfig

    profile = validate_assistant_profile(assistant_profile)
    with _RULES_LOCK:
        current = snapshot_from_config(config)
        _check_expected_revision(expected_revision, current.revision, current.as_dict())
        try:
            checked = validate_rules(rules, revision=current.revision)
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc
        if any(checked[field] != getattr(current, field) for field in ("activation", "speech", "board")):
            checked["revision"] = current.revision + 1
        previous_profile = config.llm.assistant_profile
        previous_rules = config.llm.reply_rules
        profile_changed = assistant_profile_snapshot(config) != profile
        config.llm.assistant_profile = AssistantProfileConfig(**profile)
        config.llm.reply_rules = ReplyRulesConfig(**checked)
        try:
            persist_overrides(config)
        except Exception as exc:
            config.llm.assistant_profile = previous_profile
            config.llm.reply_rules = previous_rules
            raise SettingsError(f"儲存 Prompt 與規則失敗：{exc}", status=500) from exc
        resolve_dep("switch_llm_endpoint", switch_llm_endpoint)(
            model=config.llm.model,
            system_prompt=profile["system_prompt"],
            reset_history=profile_changed,
        )
        return {
            "assistant_profile": profile,
            "system_prompt": profile["system_prompt"],
            "rules": checked,
            "applied_revision": checked["revision"],
            "history_reset": profile_changed,
        }


def apply_llm_model(
    config,
    model: str,
    provider: str = "",
    system_prompt: Optional[str] = None,
    response_max_chars: Optional[int] = None,
    board_max_items: Optional[int] = None,
    assistant_profile: Optional[Dict[str, Any]] = None,
    semantic_wait_seconds: Optional[float] = None,
    base_url: Optional[str] = None,
    cloud_preset: Optional[str] = None,
) -> Dict[str, Any]:
    model = (model or "").strip()
    if not model:
        raise SettingsError("請選擇或輸入一個對話模型")
    provider = (provider or resolve_provider(config)).strip().lower()
    if provider not in {"ollama", "llamacpp", "openai"}:
        raise SettingsError("不支援的對話後端，請選擇 Ollama、llama.cpp 或雲端 API")
    profile_requested = assistant_profile is not None or system_prompt is not None
    previous_profile = assistant_profile_snapshot(config)
    profile_values = assistant_profile
    if profile_values is None:
        profile_values = {**previous_profile}
        if system_prompt is not None:
            profile_values["system_prompt"] = system_prompt
    next_profile = validate_assistant_profile(profile_values)
    next_system_prompt = next_profile["system_prompt"]
    if not next_system_prompt:
        raise SettingsError("預設 Prompt 不可為空")
    try:
        next_response_max_chars = validate_response_max_chars(
            getattr(config.llm, "response_max_chars", DEFAULT_RESPONSE_MAX_CHARS)
            if response_max_chars is None
            else response_max_chars
        )
    except ValueError as exc:
        raise SettingsError(str(exc)) from exc
    try:
        next_board_max_items = validate_board_max_items(
            getattr(getattr(config.llm, "board", None), "max_items", 8)
            if board_max_items is None
            else board_max_items
        )
    except ValueError as exc:
        raise SettingsError(str(exc)) from exc
    next_max_tokens = response_token_budget(next_response_max_chars)
    raw_semantic_wait = (
        getattr(config.reply_streaming, "semantic_wait_seconds", 0.5)
        if semantic_wait_seconds is None
        else semantic_wait_seconds
    )
    if isinstance(raw_semantic_wait, bool):
        raise SettingsError("語意等待上限必須是數字")
    try:
        next_semantic_wait = float(raw_semantic_wait)
    except (TypeError, ValueError) as exc:
        raise SettingsError("語意等待上限必須是數字") from exc
    if not 0.5 <= next_semantic_wait <= 30.0:
        raise SettingsError("語意等待上限必須介於 0.5 至 30 秒")

    previous = f"{resolve_provider(config)}/{config.llm.model}"
    cloud_meta: Dict[str, Any] = {}
    if provider == "llamacpp":
        host = getattr(config.llm, "llamacpp_host", "127.0.0.1") or "127.0.0.1"
        port = int(getattr(config.llm, "llamacpp_port", 8080) or 8080)
        extra_dir = getattr(config.llm, "llamacpp_dir", "") or ""
        try:
            resolved_base_url = resolve_dep("ensure_server", ensure_server)(
                model,
                extra_dir=extra_dir,
                host=host,
                port=port,
                ctx=int(getattr(config.llm, "llamacpp_ctx", 8192) or 8192),
                threads=int(getattr(config.llm, "llamacpp_threads", 0) or 0),
            )
        except Exception as exc:
            raise SettingsError(f"無法啟動 llama.cpp：{exc}", status=500) from exc
        extra_body = {}
        config_api_key = config.llm.api_key or "llamacpp"
        runtime_api_key = config_api_key
    elif provider == "openai":
        preset_id = (cloud_preset or "").strip().lower()
        preset = get_cloud_preset(preset_id) if preset_id else None
        if preset_id and preset is None:
            raise SettingsError(f"不支援的雲端預設供應商：{cloud_preset}")
        if preset is not None and preset.id != "custom":
            candidate_url = preset.base_url
        else:
            candidate_url = (base_url or "").strip()
            if not candidate_url and not preset_id:
                candidate_url = str(getattr(config.llm, "base_url", "") or "").strip()
        try:
            resolved_base_url = validate_openai_base_url(candidate_url)
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc
        resolved_preset_id = preset.id if preset is not None else match_cloud_preset(resolved_base_url)
        effective_preset = get_cloud_preset(resolved_preset_id) or get_cloud_preset("custom")
        key_status = resolve_cloud_key_status(
            preset_id=resolved_preset_id,
            base_url=resolved_base_url,
            config_api_key=str(getattr(config.llm, "api_key", "") or ""),
            config_base_url=str(getattr(config.llm, "base_url", "") or ""),
        )
        if key_status["error"]:
            raise SettingsError(key_status["error"])
        if effective_preset.requires_api_key and not key_status["configured"]:
            env_var = key_status["expected_env_var"]
            raise SettingsError(
                f"尚未設定 {effective_preset.label} API 金鑰，請在伺服器端 config/llm.env 或環境變數設定 {env_var}",
                extra={"missing_env_var": env_var},
            )
        runtime_api_key = key_status["api_key"] or resolve_llm_api_key(
            config, preset_id=resolved_preset_id, base_url=resolved_base_url
        )
        resolve_dep("probe_openai_model", probe_openai_model)(
            resolved_base_url,
            runtime_api_key,
            model,
            label=effective_preset.label,
        )
        extra_body = {}
        # Never retain cloud secrets on config or in runtime_overrides.yaml when backed by server env/file.
        config_api_key = "" if key_status["source"] != "伺服器主設定" else str(getattr(config.llm, "api_key", "") or "")
        cloud_meta = {
            "cloud_preset": resolved_preset_id,
            "key_configured": bool(key_status["configured"]),
            "expected_env_var": key_status["expected_env_var"],
            "key_source": key_status["source"],
        }
    else:
        resolved_base_url = config.llm.base_url
        if "11434" not in (resolved_base_url or ""):
            resolved_base_url = "http://localhost:11434/v1"
        existing_extra = dict(getattr(config.llm, "extra_body", None) or {})
        options = dict(existing_extra.get("options") or {})
        options.update(
            {
                "num_predict": next_max_tokens,
                "num_ctx": options.get("num_ctx", 2048),
                "temperature": options.get("temperature", 0.6),
            }
        )
        extra_body = {
            "reasoning_effort": "none",
            "think": False,
            "keep_alive": -1,
            **existing_extra,
            "options": options,
        }
        config_api_key = config.llm.api_key or "ollama"
        runtime_api_key = config_api_key

    with _RULES_LOCK:
        if not profile_requested:
            next_profile = assistant_profile_snapshot(config)
            next_system_prompt = next_profile["system_prompt"]
        prev_llm = (
            config.llm.provider,
            config.llm.model,
            config.llm.base_url,
            config.llm.api_key,
            config.llm.max_tokens,
            config.llm.response_max_chars,
            config.llm.board.max_items,
            config.llm.assistant_profile,
            dict(config.llm.extra_body) if isinstance(config.llm.extra_body, dict) else config.llm.extra_body,
        )
        prev_semantic_wait = config.reply_streaming.semantic_wait_seconds

        def _rollback() -> None:
            (
                config.llm.provider,
                config.llm.model,
                config.llm.base_url,
                config.llm.api_key,
                config.llm.max_tokens,
                config.llm.response_max_chars,
                config.llm.board.max_items,
                config.llm.assistant_profile,
                config.llm.extra_body,
            ) = prev_llm
            config.reply_streaming.semantic_wait_seconds = prev_semantic_wait

        config.llm.provider = provider
        config.llm.model = model
        config.llm.base_url = resolved_base_url
        config.llm.api_key = config_api_key
        config.llm.max_tokens = next_max_tokens
        config.llm.response_max_chars = next_response_max_chars
        config.llm.board.max_items = next_board_max_items
        if profile_requested:
            from src.config.schema import AssistantProfileConfig

            config.llm.assistant_profile = AssistantProfileConfig(**next_profile)
        profile_changed = profile_requested and previous_profile != next_profile
        config.llm.extra_body = extra_body
        config.reply_streaming.semantic_wait_seconds = next_semantic_wait
        try:
            resolve_dep("switch_llm_endpoint", switch_llm_endpoint)(
                model=model,
                base_url=resolved_base_url,
                extra_body=extra_body,
                api_key=runtime_api_key,
                max_tokens=next_max_tokens,
                response_max_chars=next_response_max_chars,
                system_prompt=next_system_prompt,
                reset_history=profile_changed,
            )
        except Exception:
            _rollback()
            raise
        try:
            persist_overrides(config)
        except Exception as exc:
            _rollback()
            raise SettingsError(f"儲存 LLM 設定失敗：{exc}", status=500) from exc
    logger.info(f"LLM 已切換: {previous} -> {provider}/{model} @ {resolved_base_url}")
    return {
        "model": model,
        "provider": provider,
        "base_url": resolved_base_url,
        **cloud_meta,
        "system_prompt": next_system_prompt,
        "assistant_profile": next_profile,
        "history_reset": profile_changed,
        "response_max_chars": next_response_max_chars,
        "board_max_items": next_board_max_items,
        "semantic_wait_seconds": next_semantic_wait,
    }
