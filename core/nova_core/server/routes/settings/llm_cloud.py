# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Administrator operations for answering through registered cloud endpoints."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from pathlib import Path

from nova_contracts.common import ServiceError
from nova_contracts.llm import LocalModelsQuery
from nova_core.profiles.composition import enabled_profiles
from nova_core.profiles.store import profile_config
from nova_core.server.routes.settings.shared import _json
from nova_core.server.state import state
from nova_llm.adapter import (
    CloudModelError,
    cloud_models,
    managed_endpoint,
    test_cloud_model,
    update_cloud_endpoint,
)
from nova_llm.config_section import EndpointError, apply_endpoint, is_cloud, local_server_settings

_MUTATION = asyncio.Lock()


def _model(body):
    model = body.get("model")
    if not isinstance(model, str) or not model.strip() or len(model) > 250:
        raise CloudModelError("請輸入有效的模型 ID")
    return model.strip()


def _key(body):
    key = body.get("api_key")
    if (not isinstance(key, str) or not key.strip() or len(key) > 4096
            or not key.strip().isascii() or not key.strip().isprintable()
            or any(ch.isspace() for ch in key.strip())):
        raise CloudModelError("請輸入有效的 API Key")
    return key.strip()


async def _payload(request):
    body = await request.json()
    if not isinstance(body, dict):
        raise CloudModelError("請求格式不正確")
    return body


def _stage_uses(name):
    roles = state.roles
    if roles is not None and roles.snapshot().get("applying"):
        return True
    if (roles is None or not roles.profiles_applied) and getattr(state.config.llm, "endpoint", "") == name:
        return True
    libraries = []
    if roles is not None:
        libraries.extend((roles.library if roles.profiles_applied else None, roles.pending_library))
    for sid, voice in state.voice_sessions.items():
        if state.session_roles.get(sid) != "stage":
            continue
        if voice.config.llm.endpoint == name:
            return True
        libraries.append(getattr(voice.role_coordinator, "library", None))
    return any(profile["llm"]["endpoint"] == name
               for library in libraries if library for profile in enabled_profiles(library))


def _shared_llm_settings(trial_voice):
    """Settings that may use the owned model before this console trial ends."""
    roles = state.roles
    if roles is not None and roles.profiles_applied:
        for profile in enabled_profiles(roles.library):
            yield profile_config(state.config, profile).llm
    else:
        yield state.config.llm

    for voice in state.voice_sessions.values():
        if voice is not trial_voice:
            yield voice.config.llm
        runtime = voice.role_coordinator
        if runtime is None or not (runtime.profiles_applied or runtime.enabled):
            continue
        for profile in enabled_profiles(runtime.library):
            if profile["id"] == voice.config.profile_id:
                continue  # Its effective settings are already covered above, or are the trial's.
            config = profile_config(runtime.base_config, profile)
            voice.apply_console_answer_model(config)
            yield config.llm


def _can_trial(voice):
    roles = voice.role_coordinator
    return voice._is_conversation_idle() and (roles is None or roles.phase in {"ready", "disabled"})


async def _start_trial_local_model(voice, settings, model):
    wanted = local_server_settings(settings, model=model.removesuffix(".gguf"))
    for active in _shared_llm_settings(voice):
        if active.provider == "llamacpp" and local_server_settings(
                active, model=active.model.removesuffix(".gguf")) != wanted:
            raise CloudModelError("另一位角色需要目前的本機模型，請選擇同一個模型或其他端點")
    if state.switching or state.settings_applying or (state.roles and state.roles.snapshot().get("applying")):
        raise CloudModelError("正在套用設定，請稍後再試")
    state.settings_applying = True
    try:
        catalog = await asyncio.to_thread(state.llm.list_local_models, LocalModelsQuery(
            models_dir=wanted.models_dir))
        choice = next((item for item in catalog.models if model in {item.name, Path(item.path).name}), None)
        if choice is None:
            raise CloudModelError("請選擇伺服器登錄的本機模型")
        task = asyncio.create_task(asyncio.to_thread(
            state.llm.start_local_server, local_server_settings(settings, model=choice.name)))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # Keep other publications fenced until the owned server operation ends.
            await asyncio.gather(task, return_exceptions=True)
            raise
        return choice.name
    finally:
        state.settings_applying = False


async def endpoint_action(request):
    if not state.config:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        endpoint = managed_endpoint(state.config.llm, request.match_info["endpoint"])
        if request.path.endswith("/models"):
            if endpoint.host_key():
                return _json({"code": -1, "msg": "請用伺服器設定的金鑰重新偵測"}, status=409)
            models = await cloud_models(endpoint, api_key=_key(await _payload(request)))
            return _json({"code": 0, "data": {"models": [{"name": model} for model in models]}})
        if request.path.endswith("/test"):
            body = await _payload(request)
            await test_cloud_model(endpoint, _model(body))
            return _json({"code": 0, "msg": "金鑰與模型已通過串流測試"})
        async with _MUTATION:
            if request.path.endswith("/disclosure"):
                body = await _payload(request)
                enabled = body.get("allow_knowledge")
                if type(enabled) is not bool:
                    raise CloudModelError("請指定是否允許送出知識庫摘錄")
                data = await asyncio.to_thread(update_cloud_endpoint, endpoint, allow_knowledge=enabled)
            else:
                if endpoint.host_key():
                    return _json({"code": -1, "msg": "此金鑰由伺服器設定"}, status=409)
                if request.method == "DELETE":
                    if _stage_uses(endpoint.name):
                        return _json({"code": -1, "msg": "請先將舞台切換到其他端點並等候生效"}, status=409)
                    state.removing_llm_keys.add(endpoint.name)
                    try:
                        data = await asyncio.to_thread(update_cloud_endpoint, endpoint, api_key="")
                    finally:
                        state.removing_llm_keys.discard(endpoint.name)
                else:
                    body = await _payload(request)
                    key = _key(body)
                    await test_cloud_model(endpoint, _model(body), api_key=key)
                    data = await asyncio.to_thread(update_cloud_endpoint, endpoint, api_key=key)
            return _json({"code": 0, "data": data})
    except (CloudModelError, EndpointError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    except (ValueError, TypeError):
        return _json({"code": -1, "msg": "請求格式不正確"}, status=400)


async def set_console_model(request):
    if not state.config or not state.llm:
        return _json({"code": -1, "msg": "服務尚未就緒"}, status=503)
    try:
        body = await _payload(request)
        sid = body.get("sessionid")
        voice = state.voice_sessions.get(sid) if type(sid) is int else None
        if voice is None or state.session_roles.get(sid) != "console":
            return _json({"code": -1, "msg": "請先連線到控制台對話"}, status=409)
        if not _can_trial(voice):
            return _json({"code": -1, "msg": "請等目前的對話輪次結束"}, status=409)
        model = _model(body)
        endpoint = body.get("endpoint")
        if not isinstance(endpoint, str):
            raise CloudModelError("請選擇回答模型端點")
        current_config = voice.config
        settings = deepcopy(current_config.llm)
        target = apply_endpoint(settings, endpoint)
        if is_cloud(target.provider):
            key, _ = await asyncio.to_thread(target.effective)
            if target.provider != "openai" and not key:
                raise CloudModelError("請先設定此回答模型的 API Key")
        elif target.provider == "llamacpp" and (settings.base_url, model) != (
                current_config.llm.base_url, current_config.llm.model):
            model = await _start_trial_local_model(voice, settings, model)
        if state.voice_sessions.get(sid) is not voice or voice.config is not current_config or not _can_trial(voice):
            return _json({"code": -1, "msg": "對話狀態已變更，請再試一次"}, status=409)
        if endpoint in state.removing_llm_keys:
            return _json({"code": -1, "msg": "此端點的 API Key 正在移除，請稍後再試"}, status=409)
        voice.set_console_answer_model(endpoint, model)
        return _json({"code": 0, "data": {"endpoint": endpoint, "model": model}})
    except (CloudModelError, EndpointError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    except ServiceError:
        return _json({"code": -1, "msg": "無法載入所選的本機回答模型"}, status=503)
    except (ValueError, TypeError):
        return _json({"code": -1, "msg": "請求格式不正確"}, status=400)
