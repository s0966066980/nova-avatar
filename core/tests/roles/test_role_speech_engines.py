# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""A live handoff speaks with each role's configured engine and voice."""
import asyncio
import json

import pytest

from nova_contracts.tts import TtsEngineSettings
from nova_core.profiles.store import profile_config
from nova_core.server.speaking_avatar import SpeakingAvatar
from nova_core.server.voice_session import VoiceTurnSession
from nova_tts.adapter import InProcessTtsService
from role_fakes import Avatar, answers, async_test, field, route_to, wait_until  # noqa: F401

pytestmark = pytest.mark.conversation


class MediaPlayerAvatar(Avatar):
    def configure_pending_audio(self, probe):
        self.pending_audio = probe


class SpeechEngine:
    """External synthesis requests the test can complete or fail."""

    def __init__(self, engine, config, sink):
        self.engine, self.config, self.sink = engine, config, sink
        self.requests = []

    def put_msg_txt(self, text, event):
        self.requests.append((text, event, self.config.tts.ref_file))

    def flush_talk(self):
        self.requests.clear()

    def has_pending_work(self):
        return bool(self.requests)

    async def fail(self, event):
        await asyncio.to_thread(self.sink.notify_fragment_synthesis_failed, event, 'tts_exhausted_before_audio')


def finish_audio(voice, event):
    voice.on_output_audio_frame(dict(event, fragment_end=True), True)
    voice.on_output_audio(True)
    for _ in range(3):
        voice.on_output_audio(False)


@pytest.mark.parametrize('failure_at', [None, 'announcement', 'answer'])
@async_test
async def test_handoffs_keep_each_roles_voice_through_playback_and_failure(field, failure_at):
    field.library['composition']['members'][0]['tools']['weather']['enabled'] = False
    field.router = lambda *_: route_to('weather')
    field.profiles['weather']['tts'].update(type='googletts', ref_file='cmn-TW-Standard-A',
                                            voice_en_us='en-US-Neural2-C')
    engines = {}

    def create_engine(engine, config, sink):
        engines[engine] = SpeechEngine(engine, config, sink)
        return engines[engine]

    config = profile_config(field.state.config, field.profiles['main'])
    config.conversation.locale = 'en-US'
    renderer = MediaPlayerAvatar(config, 8)
    speech = InProcessTtsService(TtsEngineSettings(), create_engine=create_engine)
    avatar = SpeakingAvatar(renderer, speech=speech)
    voice = VoiceTurnSession(8, config, avatar, presenter='stage', llm=field.llm)
    field.register(voice)
    roles = voice._role_coordinator
    roles.edge = lambda *_: dict(kind='effect', effect='fade', duration=.001)
    events = []
    voice.attach_event_sink(lambda payload: events.append(json.loads(payload)))
    answers(field, 'The specialist can answer your question.')

    try:
        await voice.start_text_turn('Can the specialist help?')
        await voice._turn_task
        assert roles.snapshot()['phase'] == 'announcement'
        edge = engines['edgetts']
        _, announcement, spoken_voice = edge.requests[-1]
        assert spoken_voice == 'en-US-JennyNeural'
        if failure_at != 'announcement':
            finish_audio(voice, announcement)
            await wait_until(lambda: 'googletts' in engines and engines['googletts'].requests)
            destination = engines['googletts']
            _, failed, spoken_voice = destination.requests[-1]
            assert spoken_voice == 'en-US-Neural2-C'
            assert any(event['type'] == 'role_transition_completed' for event in events)
            # A late failure from the old engine cannot cancel the active role's turn.
            await edge.fail(announcement)
            assert not any(event.get('state') == 'error' for event in events)
            expected_role = 'weather'
        else:
            destination, failed = edge, announcement
            expected_role = 'main'

        if failure_at is None:
            finish_audio(voice, failed)
            await wait_until(lambda: voice._turn_id is None)
            roles.router = lambda *_: route_to('main')
            await voice.start_text_turn('Can I come back to the main avatar?', interrupt=False)
            await voice._turn_task
            _, back_announcement, back_voice = destination.requests[-1]
            assert back_voice == 'en-US-Neural2-C'
            # Audio from the previous turn cannot become a fragment of this turn.
            before = len(events)
            voice.on_output_audio_frame(dict(failed, fragment_end=True), True)
            assert len(events) == before
            finish_audio(voice, back_announcement)
            await wait_until(lambda: roles.snapshot()['active_profile_id'] == 'main' and edge.requests)
            assert edge.requests[-1][2] == 'en-US-JennyNeural'
            return

        await destination.fail(failed)
        await wait_until(lambda: any(event.get('state') == 'error' for event in events))
        assert roles.snapshot()['active_profile_id'] == expected_role
        assert any(event['type'] == 'role_transition_completed' for event in events) == (failure_at == 'answer')
        error = next(event for event in events if event.get('state') == 'error')
        assert (error['error'], error['turn_id']) == ('tts_error_before_commit', failed['turn_id'])

        await voice.start_text_turn('Can I try again?', interrupt=False)
        await voice._turn_task
        assert destination.requests[-1][2] == spoken_voice
        assert roles.snapshot()['active_profile_id'] == expected_role
    finally:
        await voice.close()
