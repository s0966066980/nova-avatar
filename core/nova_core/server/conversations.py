# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Session-owned language and memory settings; persistent defaults are separate."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import asdict

from aiohttp import web

from nova_contracts.locales import LOCALES
from nova_contracts.tts import TtsError, TtsService, VoicePreparation

from nova_core.config.schema import ConversationConfig
from nova_core.config.overrides import persist_runtime_overrides
from nova_contracts.llm import ContextCapacityQuery, MemoryQuery
from nova_core.server.state import state
from nova_tts import config_section as tts_section


VOICES = {
    locale: [{'id': voice['id'], 'label': voice['label']} for voice in voices]
    for locale, voices in tts_section.EDGE_VOICES.items()
}


def voices_for_tts(tts_type: str | None = None, *, refresh: bool = False) -> dict[str, list[dict]]:
    engine = str(tts_type or 'edgetts').strip().lower()
    if engine == 'googletts':
        catalog = tts_section.list_google_voices(refresh=refresh)
        return {locale: list(catalog.get(locale, ())) for locale in LOCALES}
    if engine == 'magpietts':
        return {locale: [dict(voice) for voice in items] for locale, items in tts_section.MAGPIE_VOICES.items()}
    return {locale: [dict(voice) for voice in items] for locale, items in VOICES.items()}


def defaults(config) -> dict:
    base = asdict(getattr(config, 'conversation', ConversationConfig()))
    tts_cfg = getattr(config, 'tts', None)
    if str(getattr(tts_cfg, 'type', '') or '').strip().lower() == 'googletts':
        for code, item in LOCALES.items():
            base[item.voice_key] = tts_section.resolve_google_voice_for_locale(
                base.get(item.voice_key, ''), getattr(tts_cfg, item.tts_field, ''),
                getattr(tts_cfg, 'ref_file', ''), locale=code)
    return base


def validate(values: dict, current: dict, engine: str = 'edgetts') -> dict:
    """Check a conversation setting change for the TTS `engine` that speaks it.

    Edge TTS, Google Cloud TTS and MagpieTTS let the conversation choose the voice of every
    language; any other engine's ``zh-TW`` voice is the role's own voice
    ID, which the engine validates.
    """
    if not isinstance(values, dict) or set(values) - set(current):
        raise ValueError('無效的對話設定欄位')
    candidate = {**current, **values}
    if candidate['locale'] not in VOICES:
        raise ValueError('不支援的語系')
    limit = candidate['history_max_messages']
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 2000:
        raise ValueError('歷史訊息上限須為 1–2000 的整數')
    # Only what changes or is spoken next: another language's stale voice must not block it.
    checked = {locale: item for locale, item in LOCALES.items()
               if locale == candidate['locale'] or item.voice_key in values}
    normalized_engine = str(engine or 'edgetts').strip().lower()
    voice_source = tts_section.ENGINE_META.get(normalized_engine, {}).get('voice_source')
    if voice_source == tts_section.VOICE_SOURCE_GOOGLE:
        catalog = tts_section.list_google_voices(refresh=False)
        for locale, item in checked.items():
            voice = str(candidate.get(item.voice_key) or '').strip()
            known_ids = {voice_item['id'] for voice_item in catalog.get(locale, ())}
            valid_fallback = (
                catalog.get('source') != 'api'
                and tts_section.is_google_voice_for_locale(voice, locale)
            )
            if voice not in known_ids and not valid_fallback:
                raise ValueError('聲音與語系不符，請從聲音清單選擇')
        return candidate
    if voice_source == tts_section.VOICE_SOURCE_MAGPIE:
        if not all(tts_section.is_magpie_voice_for_locale(candidate[item.voice_key], locale)
                   for locale, item in checked.items()):
            raise ValueError('聲音與語系不符，請從聲音清單選擇')
        return candidate
    for locale, item in checked.items():
        if locale == 'zh-TW' and voice_source != tts_section.VOICE_SOURCE_EDGE:
            continue
        key = item.voice_key
        voice = candidate[key]
        retained_edge = (voice_source == tts_section.VOICE_SOURCE_EDGE and voice == current[key]
                         and tts_section.is_edge_voice_for_locale(voice, locale))
        if voice not in {item['id'] for item in VOICES[locale]} and not retained_edge:
            raise ValueError('聲音與語系不符，請從聲音清單選擇')
    return candidate


def check_language_support(config, locale: str) -> None:
    if locale != 'zh-TW' and getattr(config.tts, 'type', '') not in tts_section.MULTILINGUAL_ENGINES:
        raise ValueError('language_requires_multilingual_tts')


def configure_avatar(avatar, values: dict) -> None:
    config = getattr(avatar, 'config', None)
    if config is None:
        return
    config.conversation = ConversationConfig(**values)
    if getattr(getattr(config, 'llm', None), 'assistant_profile', None) is None:
        return
    profile = deepcopy(config.llm.assistant_profile)
    profile.output_locale = values['locale']
    config.llm.assistant_profile = profile
    tts_type = getattr(getattr(config, 'tts', None), 'type', '')
    if tts_type in tts_section.VOICE_CHOICE_ENGINES:
        config.tts.ref_file = values[LOCALES[values['locale']].voice_key]
        if tts_type != 'edgetts':
            for code, item in LOCALES.items():
                if code != 'zh-TW':
                    setattr(config.tts, item.tts_field, values[item.voice_key])
    if getattr(avatar, 'tts', None) is not None:
        avatar.tts.set_voice(tts_section.voice(config.tts))


async def warm_voice(config, values: dict, tts: TtsService | None = None) -> None:
    """Warm or check the voice the conversation switches to."""
    tts_type = getattr(config.tts, 'type', '')
    target_voice = values[LOCALES[values['locale']].voice_key]
    if tts_type == 'edgetts' and tts is not None:
        voice = tts_section.voice(config.tts).model_copy(update={
            'voice': target_voice,
            'edge_connection_reuse': True,
        })
        try:
            await asyncio.to_thread(tts.prepare_voice, VoicePreparation(voice=voice, timeout_seconds=5))
        except TtsError:
            raise RuntimeError('voice_unavailable') from None
    elif tts_type == 'magpietts' and tts is not None:
        voice = tts_section.voice(config.tts).model_copy(update={'voice': target_voice})
        try:
            await asyncio.to_thread(tts.prepare_voice, VoicePreparation(voice=voice))
        except TtsError:
            raise RuntimeError('voice_unavailable') from None
    elif tts_type == 'googletts':
        if tts is not None:
            voice = tts_section.voice(config.tts).model_copy(update={'voice': target_voice})
            try:
                await asyncio.to_thread(tts.prepare_voice, VoicePreparation(voice=voice, timeout_seconds=5))
            except TtsError as exc:
                reason = exc.extra.get('reason') if isinstance(exc.extra, dict) else None
                if reason == 'google_credentials_not_ready':
                    raise RuntimeError(reason) from None
                raise RuntimeError('voice_unavailable') from None
        elif not (await asyncio.to_thread(tts_section.google_credentials_status)).get('ready'):
            raise RuntimeError('google_credentials_not_ready')


def snapshot(session) -> dict:
    settings = dict(session._conversation)
    full_delay = session._idle_reset_delay()
    clear_delay = min(getattr(session.config.stage, 'clear_display_seconds', 15), full_delay) if full_delay > 0 else 0
    return {
        'sessionid': session.sessionid, 'role': session._presenter,
        'active_profile_id': getattr(session.config, 'profile_id', ''),
        'tts_engine': getattr(getattr(session.config, 'tts', None), 'type', 'edgetts'),
        **settings, 'switching': session._settings_switching,
        'pending_history_max_messages': session._pending_history_limit,
        'idle_reset_seconds': clear_delay,
        'full_reset_seconds': full_delay,
        'profiles': role_memories(session),
        'memory': _memory(session, settings['history_max_messages']),
    }


def _memory(session, limit, profile_id=None) -> dict:
    return session._llm.session_memory(MemoryQuery(
        session_id=session.sessionid, limit=limit, profile_id=profile_id)).model_dump()


def role_memories(session):
    roles = getattr(session, '_role_coordinator', None)
    profiles = roles.profiles.values() if roles is not None else [{'id': '', 'name': '目前角色'}]
    return [{'id': p['id'], 'name': p['name'],
             'memory': _memory(session, session._conversation['history_max_messages'], p['id'])}
            for p in profiles]


async def list_conversations(request):
    if state.config is None:
        return web.json_response({'code': -1, 'msg': '服務尚未就緒'}, status=503)
    capacity = None
    if getattr(state.config.llm, 'provider', '') == 'llamacpp':
        capacity = (await asyncio.to_thread(state.llm.context_capacity, ContextCapacityQuery(
            base_url=state.config.llm.base_url))).capacity
    tts_type = getattr(getattr(state.config, 'tts', None), 'type', 'edgetts')
    sessions = [snapshot(session) for session in state.voice_sessions.values()]
    engines = {tts_type, *(session['tts_engine'] for session in sessions)}
    voice_catalogs = await asyncio.to_thread(lambda: {engine: voices_for_tts(engine) for engine in engines})
    return web.json_response({'code': 0, 'data': {
        'model_context': {'model': state.config.llm.model, 'capacity': capacity},
        'defaults': defaults(state.config), 'voices': voice_catalogs[tts_type],
        'voice_catalogs': voice_catalogs, 'sessions': sessions,
    }})


async def save_defaults(request):
    if state.config is None:
        return web.json_response({'code': -1, 'msg': '服務尚未就緒'}, status=503)
    try:
        body = await request.json()
        values = await asyncio.to_thread(validate, body, defaults(state.config), state.config.tts.type)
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
    session = state.voice_sessions.get(int(request.match_info['sessionid']))
    if session is None:
        return web.json_response({'code': -1, 'msg': '對話已結束，請重新選擇'}, status=404)
    try:
        await session.apply_conversation(await request.json())
        return web.json_response({'code': 0, 'data': snapshot(session)})
    except (ValueError, TypeError, RuntimeError) as exc:
        return web.json_response({'code': -1, 'msg': str(exc)}, status=409)


async def clear_conversation(request):
    session = state.voice_sessions.get(int(request.match_info['sessionid']))
    if session is None:
        return web.json_response({'code': -1, 'msg': '對話已結束，請重新選擇'}, status=404)
    async with session._settings_lock:
        capture, paused = session._capture_requested, session._manual_pause
        try:
            await session.interrupt()
            session.reset_conversation(return_to_main=False)
        finally:
            session._capture_requested, session._manual_pause = capture, paused
            session._refresh_gate()
    return web.json_response({'code': 0, 'data': snapshot(session)})
