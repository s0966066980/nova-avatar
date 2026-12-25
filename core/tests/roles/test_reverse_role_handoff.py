# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""A specialist hands non-specialist questions back through the playback fence."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from nova_core.profiles.routing import route_question
from llm_fakes import FakeLlm
from role_fakes import (answers, async_test, connect, field, remember, route_to,  # noqa: F401
                              session_history, wait_until)

pytestmark = pytest.mark.conversation


def use_weather(voice):
    roles = voice._role_coordinator
    roles._bind(voice, 'weather')
    roles.current_id = 'weather'
    return roles


async def play_announcement(voice):
    _, audio = voice.avatar.messages[-1]
    voice.on_output_audio_frame({**audio, 'fragment_end': True}, True)
    voice.on_output_audio(True)
    for _ in range(3):
        voice.on_output_audio(False)
    await wait_until(lambda: voice._role_coordinator.phase == 'transition')


@pytest.mark.parametrize('presenter', ['console', 'stage'])
@pytest.mark.parametrize('locale', ['zh-TW', 'en-US'])
@pytest.mark.parametrize('input_source', ['text', 'voice'])
@async_test
async def test_reverse_handoff_answers_once_after_playback_with_own_identity(
        field, monkeypatch, presenter, locale, input_source):
    field.router = Mock(return_value=route_to('main', context='訪客想了解服務'))
    voice, events = connect(field, 7, presenter)
    other, _ = connect(field, 8, 'stage' if presenter == 'console' else 'console')
    voice._conversation['locale'] = locale
    # The main role keeps its own earlier history when the visitor returns.
    remember(field, voice, '之前的服務問題', '主角色自己的記憶', 'prior-main')
    roles = use_weather(voice)
    remember(field, voice, '之前的天氣問題', '天氣角色自己的記憶', 'prior-weather')
    roles.library['composition']['main'].update(announcement='請主數位人接續為您介紹。',
                                                announcement_en='Our main avatar will introduce our services.')
    other._turn_id = 'other-conversation'
    other_generation = other._generation
    voice._conversation['voice_en_us'] = 'en-US-JennyNeural'
    roles.confirmed[7] = {'county': '臺南市', 'town': '安平區'}
    llm = answers(field, '主角色的服務介紹')
    question = '介紹你們的服務' if locale == 'zh-TW' else 'Please introduce your services.'
    try:
        if input_source == 'text':
            started = await voice.start_text_turn(question)
            source_turn = started['turn_id']
            await voice._turn_task
        else:
            # Both text and ASR transcripts enter this real generation seam.
            source_turn = voice._turn_id = uuid4().hex
            voice._start_turn_context(source_turn)
            await voice._generate_turn(question, source_turn, voice._generation, input_source='voice')
        assert roles.phase == 'announcement'
        assert roles.current_id == 'weather'
        announcement = roles.library['composition']['main']['announcement_en' if locale == 'en-US' else 'announcement']
        assert voice.avatar.messages[-1][0] == announcement
        # The weather role's answer generated beside routing (ADR 0022) is discarded.
        source_calls = llm.calls
        assert source_calls <= 1
        assert '主角色的服務介紹' not in [text for text, _ in voice.avatar.messages]
        field.weather.query.assert_not_called()
        await play_announcement(voice)
        assert roles.current_id == 'weather'
        assert llm.calls == source_calls
        roles.video_committed(7, {'role_transition_id': roles._transition_id, 'role_transition_end': True})
        await voice._tail_task
        await wait_until(lambda: voice._turn_task is None)
        assert roles.current_id == 'main'
        assert voice.config.profile_id == 'main'
        assert voice.config.llm.assistant_profile.assistant_name != '天氣助手'
        assert voice._conversation['locale'] == locale
        assert roles.confirmed[7] == {'county': '臺南市', 'town': '安平區'}
        assert llm.calls == source_calls + 1
        assert llm.requests[-1].question.text == question
        assert '訪客想了解服務' in llm.requests[-1].role_context
        assert llm.requests[-1].weather is None
        field.router.assert_called_once()
        assert session_history(field, 7, 'main')[-1]['content'] == '主角色自己的記憶'
        assert session_history(field, 7, 'weather')[-1]['content'] == announcement
        assert other._turn_id == 'other-conversation'
        assert other._generation == other_generation
        assert other.config.profile_id == 'main'
        assert len([event for event in events if event['type'] == 'role_handoff']) == 1
        await roles.after_playback(voice, source_turn)
        assert llm.calls == source_calls + 1
        # A new weather question can still hand off in the forward direction.
        field.router.reset_mock()
        roles.router = Mock(return_value=route_to('weather', county='臺南市', town='安平區',
            kind='forecast', start_date='2026-10-29', end_date='2026-10-29'))
        async def weather(_query):
            return {'status': 'available', 'source': 'CWA', 'series': {}}
        field.weather.query = weather
        await voice.start_text_turn('明天台南會下雨嗎？')
        await voice._turn_task
        assert roles.phase == 'announcement'
        assert roles.current_id == 'main'
    finally:
        await voice.close()
        await other.close()


@pytest.mark.parametrize('failure', ['interrupt', 'playback_failure', 'transition_failure'])
@async_test
async def test_cancelled_or_failed_reverse_handoff_keeps_weather_role(field, monkeypatch, failure):
    field.router = Mock(return_value=route_to('main'))
    voice, events = connect(field)
    roles = use_weather(voice)
    llm = answers(field, 'must not be delivered')
    try:
        started = await voice.start_text_turn('介紹你們的服務')
        await voice._turn_task
        assert roles.phase == 'announcement'
        if failure == 'interrupt':
            await voice.interrupt()
        elif failure == 'playback_failure':
            voice._fail_playback_turn()
        else:
            bind = roles._bind_async
            async def fail_target(session, target):
                if target == 'main':
                    raise RuntimeError('target unavailable')
                await bind(session, target)
            monkeypatch.setattr(roles, '_bind_async', fail_target)
            _, audio = voice.avatar.messages[-1]
            voice.on_output_audio_frame({**audio, 'fragment_end': True}, True)
            voice.on_output_audio(True)
            for _ in range(3):
                voice.on_output_audio(False)
            await voice._tail_task
        await roles.after_playback(voice, started['turn_id'])
        assert roles.current_id == voice.config.profile_id == 'weather'
        assert roles.phase == 'ready'
        assert not roles.pending and not roles.continuations
        assert not any(e['type'] == 'role_handoff' for e in events)
        # Only the discarded answer generated beside routing (ADR 0022) ran.
        assert llm.calls <= 1
        assert 'must not be delivered' not in [text for text, _ in voice.avatar.messages]
    finally:
        await voice.close()


@pytest.mark.parametrize('question',['明天台北會下雨嗎？', '明天適合爬山嗎？', '那週末呢？'])
@async_test
async def test_weather_followups_stay_with_specialist(field, question):
    field.router = Mock(return_value=route_to('weather', county='臺北市', town='',
        kind='forecast', start_date='2026-10-29', end_date='2026-10-30'))
    weather = {'status': 'available', 'source': 'CWA', 'series': {}}
    async def query(_):
        return weather
    field.weather.query = query
    voice, _ = connect(field)
    roles = use_weather(voice)
    try:
        voice._turn_id = 'followup'
        voice._start_turn_context('followup')
        plan = await roles.before_generate(voice, question, 'followup', voice._generation)
        assert plan['weather'] == weather
        assert 'handoff_id' not in plan
        assert roles.current_id == 'weather'
        assert not roles.pending
    finally:
        await voice.close()


@async_test
async def test_mixed_question_clarifies_then_can_hand_back_the_nonweather_topic(field):
    field.router = Mock(side_effect=[route_to(None, clarification='您想先問天氣，還是服務介紹？'),
                                     route_to('main', context='先介紹服務')])
    voice, _ = connect(field)
    roles = use_weather(voice)
    try:
        await voice.start_text_turn('明天天氣如何？也介紹一下你們的服務')
        await voice._turn_task
        assert voice.avatar.messages[-1][0] == '您想先問天氣，還是服務介紹？'
        assert roles.current_id == 'weather'
        assert not roles.pending
        await voice.start_text_turn('先介紹服務')
        await voice._turn_task
        assert roles.phase == 'announcement'
        assert roles.current_id == 'weather'
    finally:
        await voice.close()


@async_test
async def test_reverse_handoff_checks_main_attachment_capability_before_announcing(field, monkeypatch):
    from session_fakes import picture
    field.router = Mock(return_value=route_to('main'))
    voice, _ = connect(field)
    roles = use_weather(voice)
    item = voice.attachments.add_batch([('question.png', picture())], 0)[0]
    voice.attachments.select([{'id': item['id']}])
    monkeypatch.setattr('nova_core.server.attachments.vision_ready', lambda config: config.profile_id == 'weather')
    try:
        await voice.start_text_turn('說明附件中的公司服務')
        await voice._turn_task
        assert '接手角色目前無法讀取附件' in voice.avatar.messages[-1][0]
        assert roles.current_id == 'weather'
        assert not roles.pending
        assert voice.attachments.selection == [{'id': item['id']}]
    finally:
        await voice.close()


def test_nonweather_routing_is_not_rejected_for_weather_location_fields(field):
    result = {'target': 'main', 'county': '臺北市', 'town': '中正區'}
    response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))])
    create = Mock(return_value=response)
    class Client:
        def __init__(self, **_): self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
        def close(self): pass
    routed = route_question(field.state.config, field.library, 'weather',
        '比較台北和高雄的公司服務', [], {}, llm=FakeLlm(routing_client_factory=Client))
    assert routed['target'] == 'main'
    assert routed['county'] == routed['town'] == ''
    prompt = create.call_args.kwargs['messages'][0]['content']
    assert '不能自動反向交接' not in prompt
    assert '非專長問題' in prompt


@async_test
async def test_a_new_question_supersedes_continuation_waiting_for_attachment_validation(field, monkeypatch):
    from threading import Event
    from session_fakes import picture
    field.router = Mock(return_value=route_to('main'))
    voice, _ = connect(field)
    roles = voice._role_coordinator
    roles.continuations[7] = {'id': 'old-handoff', 'target_profile_id': 'main',
                              'context': 'stale context', 'readers': {}}
    item = voice.attachments.add_batch([('question.png', picture())], 0)[0]
    checking, resume = Event(), Event()
    def vision_ready(_):
        checking.set()
        assert resume.wait(3)
        return True
    monkeypatch.setattr('nova_core.server.attachments.vision_ready', vision_ready)
    llm = answers(field, 'new answer')
    old = asyncio.create_task(voice.start_text_turn('stale continued question',
        _handoff_id='old-handoff', attachments=[{'id': item['id']}]))
    try:
        assert await asyncio.to_thread(checking.wait, 2)
        current = await voice.start_text_turn('New question', attachments=[])
        await voice._turn_task
        resume.set()
        with pytest.raises(ValueError, match='cancelled'):
            await old
        assert voice._turn_id == current['turn_id']
        llm.assert_called_once()
        assert llm.requests[-1].question.text == 'New question'
        assert not roles.continuations
    finally:
        resume.set()
        await asyncio.gather(old, return_exceptions=True)
        await voice.close()


@async_test
async def test_stale_handoff_failure_cannot_cancel_a_new_forward_handoff(field, monkeypatch):
    from threading import Event
    from unittest.mock import AsyncMock
    from session_fakes import picture
    field.router = Mock(return_value=route_to('weather', county='臺北市', town='',
        kind='forecast', start_date='2026-10-29', end_date='2026-10-29'))
    field.weather.query = AsyncMock(return_value={'status': 'available', 'source': 'CWA', 'series': {}})
    voice, _ = connect(field)
    roles = voice._role_coordinator
    roles.pending[7] = dict(id='old-handoff', source_turn='old-source', target_profile_id='main',
        question='介紹公司服務', context='', readers={})
    # The target was bound by _switch; hold only its attachment acceptance step.
    monkeypatch.setattr(roles, '_switch', AsyncMock())
    item = voice.attachments.add_batch([('question.png', picture())], 0)[0]
    voice.attachments.select([{'id': item['id']}])
    checking, resume = Event(), Event()
    def vision_ready(_):
        checking.set()
        assert resume.wait(3)
        return True
    monkeypatch.setattr('nova_core.server.attachments.vision_ready', vision_ready)
    old = asyncio.create_task(roles.after_playback(voice, 'old-source'))
    try:
        assert await asyncio.to_thread(checking.wait, 2)
        await voice.start_text_turn('明天台北會下雨嗎？', attachments=[])
        await voice._turn_task
        replacement = roles.pending[7]
        assert roles.phase == 'announcement'
        resume.set()
        await old
        assert roles.pending.get(7) is replacement
        assert roles.phase == 'announcement'
        assert roles.error == ''
    finally:
        resume.set()
        await asyncio.gather(old, return_exceptions=True)
        await voice.close()


@async_test
async def test_a_question_waiting_for_the_vision_check_yields_to_a_role_switch(field, monkeypatch):
    from threading import Event
    from session_fakes import picture

    voice, _ = connect(field)
    roles = voice._role_coordinator
    item = voice.attachments.add_batch([('question.png', picture())], 0)[0]
    checking, resume = Event(), Event()

    def vision_ready(_):
        checking.set()
        assert resume.wait(3)
        return True
    monkeypatch.setattr('nova_core.server.attachments.vision_ready', vision_ready)
    question = asyncio.create_task(voice.start_text_turn('這是什麼？', attachments=[{'id': item['id']}]))
    try:
        assert await asyncio.to_thread(checking.wait, 2)
        roles.phase = 'transition'
        resume.set()
        with pytest.raises(RuntimeError, match='轉場'):
            await question
        assert voice._turn_id is None and voice._turn_task is None
    finally:
        roles.phase = 'ready'
        resume.set()
        await asyncio.gather(question, return_exceptions=True)
        await voice.close()


@async_test
async def test_an_upload_in_progress_does_not_cancel_the_handoff(field):
    voice, _ = connect(field)
    roles = voice._role_coordinator
    voice._media_player = None
    roles.pending[7] = pending = dict(id='handoff', source_turn='s', target_profile_id='weather',
                                      question='明天會下雨嗎？', context='', readers={})
    voice._attachment_busy = 1
    try:
        await roles._switch('weather', voice)
        assert roles.current_id == 'weather'
        assert roles.pending.get(7) is pending
    finally:
        voice._attachment_busy = 0
        await voice.close()
