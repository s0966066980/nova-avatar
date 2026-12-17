# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import wave

import pytest

from nova_core.training_audio import prepare_audio

pytestmark = pytest.mark.avatar


def test_uploaded_voice_is_resampled_and_padded_without_model_access(tmp_path):
    with wave.open(str(tmp_path / 'upload.audio'), 'wb') as source:
        source.setparams((2, 2, 8000, 0, 'NONE', 'NONE'))
        source.writeframes(b'\x00\x10' * 14400)
    prepare_audio(None, tmp_path, {'seconds': 1})
    with wave.open(str(tmp_path / 'audio.wav'), 'rb') as audio:
        assert audio.getparams()[:4] == (1, 2, 16000, 16000)
        assert any(audio.readframes(14400))
        assert audio.readframes(1600) == bytes(3200)
    with pytest.raises(ValueError, match='秒'):
        prepare_audio(None, tmp_path, {'seconds': 180})


def test_retry_reuses_synthesized_sentences_and_preserves_manual_script(tmp_path, monkeypatch):
    from nova_contracts.tts import TtsError
    from nova_tts.adapter import InProcessTtsService

    seen = []

    def speak(self, request):
        seen.append(request.fragment.text)
        if len(seen) == 2:
            raise TtsError("暫時失敗", status=502)
        return iter([b'\x01\x10' * 16000])

    monkeypatch.setattr(InProcessTtsService, 'prepare_voice', lambda self, request: request.voice)
    monkeypatch.setattr(InProcessTtsService, 'synthesize', speak)
    options = {'seconds': 2, 'script': '甲。乙。', 'tts': 'googletts', 'voice': 'cmn-TW-Wavenet-A'}
    with pytest.raises(TtsError):
        prepare_audio(None, tmp_path, options)
    prepare_audio(None, tmp_path, options)
    assert seen == ['甲。', '乙。', '乙。']
    assert (tmp_path / 'script.txt').read_text() == '甲。乙。'
    with pytest.raises(ValueError, match='秒'):
        prepare_audio(None, tmp_path, dict(options, seconds=1))


def test_generation_uses_managed_model_and_does_not_cut_the_last_word(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import requests

    from nova_tts.adapter import InProcessTtsService

    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs['json']))
        response = requests.Response()
        response.status_code = 503 if len(calls) == 1 else 200
        response._content = ('data: {"choices":[{"delta":{"content":"甲。乙。丙。"}}]}\ndata: [DONE]\n').encode()
        response._content_consumed = True
        return response

    def speak(self, request):
        return iter([b'\x01\x10' * 15000])

    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(InProcessTtsService, 'prepare_voice', lambda self, request: request.voice)
    monkeypatch.setattr(InProcessTtsService, 'synthesize', speak)
    config = SimpleNamespace(llm=SimpleNamespace(endpoints={
        'local': {'provider': 'llamacpp', 'base_url': 'http://localhost:1234/v1'}
    }))
    options = {'seconds': 2, 'prompt': '測試指令', 'endpoint_id': 'local', 'model_id': 'model-a'}
    with pytest.raises(ValueError):
        prepare_audio(config, tmp_path, dict(options, endpoint_id='http://example.org'))
    prepare_audio(config, tmp_path, options)
    assert len(calls) == 2
    assert calls[0][0] == 'http://localhost:1234/v1/chat/completions'
    assert calls[0][1]['model'] == 'model-a'
    assert '測試指令' in calls[0][1]['messages'][-1]['content']
    assert (tmp_path / 'script.txt').read_text() == '甲。\n乙。'
    with wave.open(str(tmp_path / 'audio.wav'), 'rb') as wav:
        assert wav.getnframes() == 32000


def test_cancelling_stops_before_next_paid_sentence(tmp_path, monkeypatch):
    from nova_tts.adapter import InProcessTtsService

    seen = []
    def speak(self, request):
        seen.append(request.fragment.text)
        return iter([b'\x01\x10' * 16000])

    monkeypatch.setattr(InProcessTtsService, 'prepare_voice', lambda self, request: request.voice)
    monkeypatch.setattr(InProcessTtsService, 'synthesize', speak)
    options = {'seconds': 2, 'script': '甲。乙。', 'tts': 'googletts', 'voice': 'cmn-TW-Wavenet-A'}
    with pytest.raises(InterruptedError):
        prepare_audio(None, tmp_path, options, control=lambda: 'cancel' if seen else '')
    assert seen == ['甲。']
