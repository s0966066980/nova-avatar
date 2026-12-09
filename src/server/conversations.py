# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Session-owned language and memory settings; persistent defaults are separate."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import asdict

from aiohttp import web

from src.config.locale import (
    DEFAULT_LOCALE,
    EDGE_TTS_VOICES_BY_LOCALE,
    LOCALE_REGISTRY,
    LOCALE_SPECS,
    MELOTTS_VOICES_BY_LOCALE,
    MELOTTS_VOICE_IDS_BY_LOCALE,
    SUPPORTED_LOCALES,
    is_supported_locale,
    voice_field_for_locale,
    whisper_language_for_locale,
)
from src.config.schema import ConversationConfig
from src.config.overrides import persist_runtime_overrides
from src.llm.service import session_memory
from src.server.session_guard import authorize_session_request, session_forbidden_response
from src.server.state import state


VOICES = {
    locale: [dict(voice) for voice in items]
    for locale, items in EDGE_TTS_VOICES_BY_LOCALE.items()
}


def voices_for_tts(tts_type: str | None = None, *, refresh: bool = False) -> dict[str, list[dict]]:
    engine = str(tts_type or 'edgetts').strip().lower()
    if engine == 'googletts':
        from src.tts.engines.google import list_google_voices
        catalog = list_google_voices(refresh=refresh)
        return {locale: catalog[locale] for locale in SUPPORTED_LOCALES}
    if engine == 'melotts':
        return {locale: [dict(voice) for voice in items] for locale, items in MELOTTS_VOICES_BY_LOCALE.items()}
    return {locale: [dict(voice) for voice in items] for locale, items in VOICES.items()}


def defaults(config) -> dict:
    base = asdict(getattr(config, 'conversation', ConversationConfig()))
    tts_cfg = getattr(config, 'tts', None)
    tts_type = str(getattr(tts_cfg, 'type', '') or '').strip().lower()
    if tts_type == 'googletts':
        from src.tts.engines.google import _is_usable_google_voice
        ref_file = str(getattr(tts_cfg, 'ref_file', '') or '').strip()
        for spec in LOCALE_SPECS:
            current_voice = str(base.get(spec.voice_field, '') or '').strip()
            if not _is_usable_google_voice(current_voice) or not current_voice.startswith(spec.google_prefix):
                base[spec.voice_field] = (
                    ref_file
                    if _is_usable_google_voice(ref_file) and ref_file.startswith(spec.google_prefix)
                    else spec.default_google_voice
                )
    elif tts_type == 'melotts':
        ref_file = str(getattr(tts_cfg, 'ref_file', '') or '').strip()
        for spec in LOCALE_SPECS:
            allowed = MELOTTS_VOICE_IDS_BY_LOCALE[spec.code]
            current_voice = str(base.get(spec.voice_field, '') or '').strip()
            if current_voice not in allowed:
                base[spec.voice_field] = (
                    ref_file if ref_file in allowed else spec.default_melotts_voice
                )
    return base


def validate(values: dict, current: dict, *, tts_type: str | None = None, config=None) -> dict:
    if not isinstance(values, dict) or set(values) - set(current):
        raise ValueError('無效的對話設定欄位')
    candidate = {**current, **values}
    if not is_supported_locale(candidate['locale']):
        raise ValueError('不支援的語系')
    limit = candidate['history_max_messages']
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 2000:
        raise ValueError('歷史訊息上限須為 1–2000 的整數')
    engine = str(tts_type or getattr(getattr(config, 'tts', None), 'type', None) or 'edgetts').strip().lower()
    if engine == 'googletts':
        from src.tts.engines.google import (
            _is_usable_google_voice,
            classify_voice_tier,
            list_google_voices,
        )

        catalog = list_google_voices(refresh=False)
        for spec in LOCALE_SPECS:
            voice = str(candidate.get(spec.voice_field) or '').strip()
            known_ids = {voice_item['id'] for voice_item in catalog.get(spec.code, ())}
            valid_fallback = (
                catalog.get('source') != 'api'
                and _is_usable_google_voice(voice)
                and voice.startswith(spec.google_prefix)
                and classify_voice_tier(voice) is not None
            )
            if voice not in known_ids and not valid_fallback:
                raise ValueError('聲音與語系不符，請從聲音清單選擇')
        return candidate
    if engine == 'melotts':
        for spec in LOCALE_SPECS:
            if candidate[spec.voice_field] not in MELOTTS_VOICE_IDS_BY_LOCALE[spec.code]:
                raise ValueError('聲音與語系不符，請從聲音清單選擇')
        return candidate
    for spec in LOCALE_SPECS:
        if candidate[spec.voice_field] not in {voice['id'] for voice in VOICES[spec.code]}:
            raise ValueError('聲音與語系不符，請從聲音清單選擇')
    return candidate


def resolve_asr_language(config, locale: str | None = None) -> str:
    """Resolve the Whisper ASR language code for a session locale.

    Maps supported stage locales (zh-TW/en-US/ja-JP/ko-KR) to Whisper language
    codes (zh/en/ja/ko) while preserving configured ``asr.language`` (such as
    ``auto``) when no session locale is specified.
    """
    if isinstance(locale, str) and locale.strip() and is_supported_locale(locale):
        return whisper_language_for_locale(locale)
    asr_cfg = getattr(config, 'asr', None)
    return str(getattr(asr_cfg, 'language', 'auto') or 'auto')


def check_language_support(config, locale: str) -> None:
    if locale != DEFAULT_LOCALE and getattr(config.asr, 'type', '') != 'whisper':
        raise ValueError('locale_requires_whisper')
    if locale != DEFAULT_LOCALE and getattr(config.tts, 'type', '') not in {'edgetts', 'googletts', 'melotts'}:
        raise ValueError('locale_requires_edge_tts')


def configure_avatar(avatar, values: dict) -> None:
    config = getattr(avatar, 'config', None)
    if config is None:
        return
    config.conversation = ConversationConfig(**values)
    profile = deepcopy(config.llm.assistant_profile)
    profile.output_locale = values['locale']
    config.llm.assistant_profile = profile
    if config.tts.type in {'edgetts', 'googletts', 'melotts'}:
        config.tts.ref_file = values[voice_field_for_locale(values['locale'])]


async def warm_voice(config, values: dict) -> None:
    tts_type = getattr(config.tts, 'type', '')
    if tts_type == 'melotts':
        from src.tts.engines.melo import prewarm_melotts
        voice = values[voice_field_for_locale(values['locale'])]
        await asyncio.to_thread(prewarm_melotts, voice, config=config)
        return
    if tts_type == 'edgetts':
        from src.tts.engines.edge import prewarm_edge_tts
        voice = values[voice_field_for_locale(values['locale'])]
        ready = await asyncio.to_thread(prewarm_edge_tts, voice, decode_pcm=True,
                                        keep_connection=True, timeout_seconds=5)
        if not ready:
            raise RuntimeError('voice_unavailable')
    elif tts_type == 'googletts':
        from src.tts import google_auth

        cred = await asyncio.to_thread(google_auth.credentials_status)
        if not cred.get('ready'):
            raise RuntimeError('google_credentials_not_ready')


def snapshot(session) -> dict:
    settings = dict(session._conversation)
    return {
        'sessionid': session.sessionid, 'role': session._presenter,
        **settings, 'switching': session._settings_switching,
        'pending_history_max_messages': session._pending_history_limit,
        'idle_reset_seconds': session._idle_reset_delay() if session._presenter == 'stage' else 0,
        'full_reset_seconds': 120 if session._presenter == 'stage' else 0,
        'memory': session_memory(session.sessionid, settings['history_max_messages']),
    }


async def list_conversations(request):
    if state.config is None:
        return web.json_response({'code': -1, 'msg': '服務尚未就緒'}, status=503)
    capacity = None
    if getattr(state.config.llm, 'provider', '') == 'llamacpp':
        from src.llm.context_usage import deployed_capacity
        capacity = await asyncio.to_thread(deployed_capacity, state.config.llm.base_url)
    return web.json_response({'code': 0, 'data': {
        'model_context': {'model': state.config.llm.model, 'capacity': capacity},
        'defaults': defaults(state.config),
        'voices': voices_for_tts(getattr(getattr(state.config, 'tts', None), 'type', 'edgetts')),
        'sessions': [snapshot(session) for session in list(state.voice_sessions.values())],
    }})


async def save_defaults(request):
    if state.config is None:
        return web.json_response({'code': -1, 'msg': '服務尚未就緒'}, status=503)
    try:
        values = validate(await request.json(), defaults(state.config), config=state.config)
        previous = getattr(state.config, 'conversation', ConversationConfig())
        state.config.conversation = ConversationConfig(**values)
        try:
            persist_runtime_overrides(state.config)
        except Exception:
            state.config.conversation = previous
            raise
        return web.json_response({'code': 0, 'data': values})
    except (ValueError, TypeError) as exc:
        return web.json_response({'code': -1, 'msg': str(exc)}, status=400)
    except OSError:
        return web.json_response({'code': -1, 'msg': '儲存失敗，已保留上一份預設，請重試'}, status=503)


async def update_conversation(request):
    sessionid = int(request.match_info['sessionid'])
    session = state.voice_sessions.get(sessionid)
    if session is None:
        return web.json_response({'code': -1, 'msg': '對話已結束，請重新選擇'}, status=404)
    try:
        payload = await request.json()
        if not authorize_session_request(request, sessionid, payload=payload, allow_console_stage_control=True):
            return session_forbidden_response()
        settings_payload = (
            {k: v for k, v in payload.items() if k not in {'client_id', 'client_role'}}
            if isinstance(payload, dict) else payload
        )
        await session.apply_conversation(settings_payload)
        return web.json_response({'code': 0, 'data': snapshot(session)})
    except (ValueError, TypeError, RuntimeError) as exc:
        return web.json_response({'code': -1, 'msg': str(exc)}, status=409)


async def clear_conversation(request):
    sessionid = int(request.match_info['sessionid'])
    session = state.voice_sessions.get(sessionid)
    if session is None:
        return web.json_response({'code': -1, 'msg': '對話已結束，請重新選擇'}, status=404)
    payload = None
    if getattr(request, 'body_exists', False) and getattr(request, 'content_type', '') == 'application/json':
        try:
            payload = await request.json()
        except Exception:
            payload = None
    if not authorize_session_request(request, sessionid, payload=payload, allow_console_stage_control=True):
        return session_forbidden_response()
    async with session._settings_lock:
        capture, paused = session._capture_requested, session._manual_pause
        try:
            await session.interrupt()
            session.reset_conversation()
        finally:
            session._capture_requested, session._manual_pause = capture, paused
            session._refresh_gate()
    return web.json_response({'code': 0, 'data': snapshot(session)})
