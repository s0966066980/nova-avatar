# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Attachment isolation, atomic validation and request-only vision context."""
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from PIL import Image
import pypdfium2 as pdfium

from src.config.schema import Config
from src.llm.context_usage import measure_request
from src.llm.engines.openai import OpenAILLM
from src.server.attachments import AttachmentError, AttachmentStore, page_numbers, repair_json_evidence


def image_bytes():
    output = BytesIO()
    Image.new('RGB', (64, 32), 'white').save(output, 'PNG')
    return output.getvalue()


@pytest.fixture
def store():
    value = AttachmentStore()
    yield value
    value.close()


def test_batch_is_atomic_and_identifiers_are_session_owned(store):
    with pytest.raises(AttachmentError):
        store.add_batch([('ok.png', image_bytes()), ('bad.pdf', b'not a pdf')], store.generation)
    assert store.snapshot()['files'] == []
    item = store.add_batch([('../../sample.png', image_bytes())], store.generation)[0]
    assert item['name'] == 'sample.png'
    with AttachmentStoreContext() as other:
        with pytest.raises(AttachmentError, match='missing_attachment'):
            other.validate_selection([{'id': item['id']}])


class AttachmentStoreContext:
    def __enter__(self):
        self.store = AttachmentStore()
        return self.store

    def __exit__(self, *_):
        self.store.close()


def test_reset_invalidates_pending_upload_and_deletes_raw_files(store):
    generation = store.generation
    item = store.add_batch([('one.png', image_bytes())], generation)[0]
    path = store._files[item['id']].path
    store.clear()
    assert not path.exists()
    with pytest.raises(AttachmentError, match='session_reset'):
        store.add_batch([('late.png', image_bytes())], generation)


def test_disabling_input_only_removes_unsent_files(store):
    first, second = store.add_batch([('sent.png', image_bytes()), ('draft.png', image_bytes())], store.generation)
    store.select([{'id': first['id']}], submitted=True)
    store.clear(drafts_only=True)
    assert [item['id'] for item in store.snapshot()['files']] == [first['id']]
    assert store.selection == [{'id': first['id']}]
    store.select([])
    assert store.validate_selection([]) == []


def test_selection_and_session_quotas(store):
    with patch('src.server.attachments.MAX_FILES', 1):
        store.add_batch([('one.png', image_bytes())], store.generation)
        with pytest.raises(AttachmentError, match='session_quota'):
            store.add_batch([('two.png', image_bytes())], store.generation)
    with pytest.raises(AttachmentError, match='reference_limit'):
        store.validate_selection([{'id': 'missing'}] * 5)


def test_page_ranges_have_bounds_and_no_silent_truncation():
    assert page_numbers('1-3,5,2', 10) == [1, 2, 3, 5]
    with pytest.raises(AttachmentError, match='page_limit'):
        page_numbers('', 41)
    for invalid in ['0', '3-1', '1-11', '1-a', '1,']:
        with pytest.raises(AttachmentError):
            page_numbers(invalid, 10)


def test_real_pdf_pages_are_validated_rendered_and_released(store):
    output = BytesIO()
    with pdfium.PdfDocument.new() as document:
        for _ in range(3):
            document.new_page(300, 400).close()
        document.save(output)
    item = store.add_batch([('pages.pdf', output.getvalue())], store.generation)[0]
    assert item['pages'] == 3
    units = list(store._units(store.validate_selection([{'id': item['id'], 'pages': '2-3'}])))
    assert [unit[0] for unit in units] == ['pages.pdf — page 2', 'pages.pdf — page 3']
    for _, text, image in units:
        assert text == ''
        assert max(image.size) <= 1024
        image.close()


def test_pdf_with_empty_open_password_but_encryption_is_rejected(store):
    output = BytesIO()
    with pdfium.PdfDocument.new() as document:
        document.new_page(100, 100).close()
        document.save(output)
    with patch('src.server.attachments.pdfium.raw.FPDF_GetSecurityHandlerRevision', return_value=4):
        with pytest.raises(AttachmentError, match='encrypted_pdf'):
            store.add_batch([('encrypted.pdf', output.getvalue())], store.generation)
    assert store.snapshot()['files'] == []


def test_current_request_has_image_but_retained_history_does_not(store):
    config = Config()
    config.llm.assistant_profile.output_locale = 'en-US'
    item = store.add_batch([('test.png', image_bytes())], store.generation)[0]
    resolved = store.select([{'id': item['id']}], submitted=True)
    progress = Mock()
    stream = Mock()
    stream.__iter__ = Mock(return_value=iter([SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content='''{"relevant":true,"observations":"A number"}'''))])]))
    with patch('openai.OpenAI') as reader:
        reader.return_value.chat.completions.create.return_value = stream
        question = store.prepare_question('Read this number', resolved, config, progress, lambda: True)
    assert question.parts[1]['type'] == 'image_url'
    engine = OpenAILLM(config=config, api_key='local')
    engine.observe_context = False
    engine._client = Mock()
    engine._client.chat.completions.create.return_value = []
    transaction = engine.begin_history_turn(question, turn_id='image')
    list(engine.chat_stream(question, 'Role and restrictions', history_transaction=transaction))
    content = engine._client.chat.completions.create.call_args.kwargs['messages'][-1]['content']
    assert any(part['type'] == 'image_url' for part in content)
    assert content[-1]['text'].endswith('[Session language: English. Answer in English.]')
    engine.commit_history_turn(transaction, assistant_text='A number', terminal_reason='completed')
    history = engine.conversation_history
    assert 'test.png' in history[0]['content']
    assert type(history[0]['content']) is str
    assert 'base64' not in str(history)


def test_image_context_is_not_falsely_measured_by_text_tokenizer():
    messages = [{'role': 'user', 'content': [{'type': 'text', 'text': 'hello'},
                {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + 'X' * 200000}}]}]
    with patch('src.llm.context_usage.deployed_capacity', return_value=8192), patch('src.llm.context_usage.requests.post') as post:
        result = measure_request('http://localhost/v1', messages, 500, local=True, model='local')
    post.assert_not_called()
    assert result['estimated'] is True
    assert result['visual_tokens_unknown'] is True
    assert result['input_tokens'] < 100


def test_cancelled_analysis_does_not_submit_to_model(store):
    item = store.add_batch([('test.png', image_bytes())], store.generation)[0]
    with pytest.raises(AttachmentError, match='cancelled'):
        store.prepare_question('read', store.validate_selection([{'id': item['id']}]), Config(), Mock(), lambda: False)


def test_field_question_preserves_exact_source_and_excludes_unrelated_codes(store):
    import json
    output = BytesIO()
    with pdfium.PdfDocument.new() as document:
        for _ in range(3):
            document.new_page(300, 400).close()
        document.save(output)
    item = store.add_batch([('records.pdf', output.getvalue())], store.generation)[0]

    class Stream(list):
        def close(self):
            pass

    def observation(text):
        # Simulate the small model incorrectly considering every page relevant.
        payload = json.dumps({'relevant': True, 'requested_field': None,
                              'field_quote': None, 'observations': text})
        return Stream([SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=payload))])])

    classified = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=json.dumps({'field_aliases': ['Order number', '訂單編號']})))])
    units = [(f'records.pdf — page {index + 1}', text, Image.new('RGB', (30, 40))) for index, text in enumerate(
        ['Document code: 572904', '訂單編號：836197', 'Beta: 27 units'])]
    with patch.object(store, '_units', return_value=iter(units)), patch('openai.OpenAI') as factory:
        factory.return_value.chat.completions.create.side_effect = [classified,
            observation('Document code: 572904'), observation('Order number: 836197'), observation('Beta: 27')]
        question = store.prepare_question('What is the order number?', store.validate_selection([{'id': item['id']}]),
                                          Config(), Mock(), lambda: True)
    content = question.parts[0]['text']
    assert '訂單編號：836197' in content
    assert '572904' not in content
    assert 'Beta: 27' not in content


def test_cancel_before_acceptance_rejects_late_request_without_interrupting_old_turn():
    import asyncio
    from src.server.voice_session import VoiceTurnSession
    from tests.test_voice_session import FakeAvatar, FakeASR, FakeSegmenter

    async def exercise():
        session = VoiceTurnSession(7, Config(), FakeAvatar())
        session._segmenter, session._asr = FakeSegmenter(), FakeASR()
        session.attach_event_sink(lambda raw: None)
        try:
            with patch('src.server.voice_session.llm_response', return_value='An existing answer'):
                await session.start_text_turn('old question', request_id='old')
                await session._turn_task
            old_turn = session._turn_id
            await session.cancel_text_request('cancelled-upload')
            assert session._turn_id == old_turn
            with pytest.raises(ValueError, match='cancelled'):
                await session.start_text_turn('late question', request_id='cancelled-upload')
            assert session._turn_id == old_turn
        finally:
            await session.close()

    asyncio.run(exercise())


def test_repair_json_evidence_handles_truncation_and_codeblocks():
    # 1. Normal JSON
    normal = '{"relevant": true, "requested_field": null, "field_quote": null, "observations": "All clear."}'
    assert repair_json_evidence(normal)['observations'] == 'All clear.'

    # 2. Markdown codeblock
    wrapped = '```json\n{"relevant": true, "requested_field": null, "field_quote": null, "observations": "In block"}\n```'
    assert repair_json_evidence(wrapped)['observations'] == 'In block'

    # 3. Truncated JSON without closing quote/brace
    truncated = '{"relevant": true, "requested_field": null, "field_quote": null, "observations": "Truncated sentence'
    repaired = repair_json_evidence(truncated)
    assert repaired is not None
    assert repaired['relevant'] is True
    assert repaired['observations'] == 'Truncated sentence'

    # 4. Completely invalid
    assert repair_json_evidence('not json at all') is None


def test_page_evidence_two_tier_fallback_on_corrupt_json(store):
    output = BytesIO()
    with pdfium.PdfDocument.new() as document:
        document.new_page(300, 400).close()
        document.save(output)
    item = store.add_batch([('doc.pdf', output.getvalue())], store.generation)[0]

    class Stream(list):
        def close(self):
            pass

    # Tier 2 fallback: LLM returns broken JSON, but extracted text is present -> fallback to extracted text
    units_with_text = [('doc.pdf — page 1', 'Extracted page content here', Image.new('RGB', (30, 40)))]
    broken_stream = Stream([SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content='Not valid JSON'))])])
    with patch.object(store, '_units', return_value=iter(units_with_text)), patch('openai.OpenAI') as factory:
        factory.return_value.chat.completions.create.return_value = broken_stream
        question = store.prepare_question('Summary', store.validate_selection([{'id': item['id']}]),
                                          Config(), Mock(), lambda: True)
    assert 'Extracted page content here' in question.parts[0]['text']

    # When no extracted text is available and JSON is broken -> raises AttachmentError('analysis_unreadable')
    units_empty_text = [('doc.pdf — page 1', '', Image.new('RGB', (30, 40)))]
    with patch.object(store, '_units', return_value=iter(units_empty_text)), patch('openai.OpenAI') as factory:
        factory.return_value.chat.completions.create.return_value = Stream(
            [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content='Not valid JSON'))])])
        with pytest.raises(AttachmentError, match='analysis_unreadable'):
            store.prepare_question('Summary', store.validate_selection([{'id': item['id']}]),
                                   Config(), Mock(), lambda: True)


def test_field_aliases_classification_fallback(store):
    import json
    output = BytesIO()
    with pdfium.PdfDocument.new() as document:
        for _ in range(2):
            document.new_page(300, 400).close()
        document.save(output)
    item = store.add_batch([('multi.pdf', output.getvalue())], store.generation)[0]

    class Stream(list):
        def close(self):
            pass

    def page_stream():
        payload = json.dumps({'relevant': True, 'requested_field': None, 'field_quote': None, 'observations': 'Page ok'})
        return Stream([SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=payload))])])

    # Classified returns invalid JSON
    classified_bad = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='Bad JSON'))])
    units = [(f'multi.pdf — page {i + 1}', f'Text {i + 1}', Image.new('RGB', (30, 40))) for i in range(2)]

    with patch.object(store, '_units', return_value=iter(units)), patch('openai.OpenAI') as factory:
        factory.return_value.chat.completions.create.side_effect = [classified_bad, page_stream(), page_stream()]
        question = store.prepare_question('Analyze this', store.validate_selection([{'id': item['id']}]),
                                          Config(), Mock(), lambda: True)
    assert 'Page ok' in question.parts[0]['text']

    # Classified returns empty choices
    classified_empty = SimpleNamespace(choices=[])
    units_empty = [(f'multi.pdf — page {i + 1}', f'Text {i + 1}', Image.new('RGB', (30, 40))) for i in range(2)]
    with patch.object(store, '_units', return_value=iter(units_empty)), patch('openai.OpenAI') as factory:
        factory.return_value.chat.completions.create.side_effect = [classified_empty, page_stream(), page_stream()]
        question = store.prepare_question('Analyze this', store.validate_selection([{'id': item['id']}]),
                                          Config(), Mock(), lambda: True)
    assert 'Page ok' in question.parts[0]['text']


def test_upload_preserves_http_conflict_when_cleanup_raises_attachment_error(monkeypatch):
    import asyncio
    from aiohttp import FormData, web
    from aiohttp.test_utils import TestClient, TestServer
    from src.server.routes import attachments as attachment_routes
    from src.server.state import state

    async def run():
        cfg = Config()
        cfg.stage.composer_enabled = True
        store = AttachmentStore()
        session = SimpleNamespace(
            _closed=False,
            _presenter='stage',
            _attachment_busy=0,
            attachments=store,
            note_interaction=Mock(),
        )
        monkeypatch.setattr(state, 'config', cfg, raising=False)
        monkeypatch.setattr(state, 'voice_sessions', {1: session}, raising=False)
        monkeypatch.setattr(attachment_routes, 'vision_ready', lambda _c: True)
        monkeypatch.setattr(attachment_routes, 'authorize_session_request', lambda *_a, **_k: True)

        original_add_batch = store.add_batch

        def add_and_disable(values, generation):
            added = original_add_batch(values, generation)
            cfg.stage.composer_enabled = False
            # Simulate concurrent clear so cleanup remove() raises AttachmentError.
            store.clear()
            return added

        monkeypatch.setattr(store, 'add_batch', add_and_disable)

        app = web.Application()
        attachment_routes.register(app)
        async with TestClient(TestServer(app)) as client:
            form = FormData()
            form.add_field('file', BytesIO(image_bytes()), filename='dot.png', content_type='image/png')
            resp = await client.post('/api/conversations/1/attachments', data=form)
            assert resp.status == 409

    asyncio.run(run())

