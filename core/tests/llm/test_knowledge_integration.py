# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Optional knowledge retrieval stays transient, per-avatar, and fail-open for turns."""
from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from llm_fakes import FakeLlm, answering
from nova_contracts.common import ServiceError
from nova_contracts.llm import Retrieval, RetrievalRequest, RetrievedChunk
from nova_core.config.schema import Config
from nova_core.profiles import knowledge_scope as settings
from nova_core.server.voice_session import VoiceTurnSession
from nova_llm.base import BaseLLM
from nova_llm.knowledge.service import retrieval_prompt
from session_fakes import FakeAvatar
from speech_fakes import engine_answer

pytestmark = pytest.mark.llm


class KnowledgePromptTests(unittest.TestCase):
    def test_retrieval_context_is_transient(self):
        class StubLLM(BaseLLM):
            def __init__(self, config):
                super().__init__(config)
                self.prompts = []
                self.committed = []

            def chat_stream(self, message, system_prompt=None, **_kwargs):
                self.prompts.append(system_prompt)
                yield "這是一般回答。"

            def begin_history_turn(self, message, *, turn_id):
                return turn_id

            def commit_history_turn(self, transaction, *, assistant_text, terminal_reason):
                self.committed.append(assistant_text)

        llm = StubLLM(Config())
        context = retrieval_prompt([{"document_name": "手冊", "content": "只限本輪的資料"}])
        engine_answer(llm, "問題", rag_context=context)
        spoken = engine_answer(llm, "另一個問題")
        self.assertIn("只限本輪的資料", llm.prompts[0])
        self.assertNotIn("只限本輪的資料", llm.prompts[1])
        self.assertNotIn("只限本輪的資料", " ".join(llm.committed))
        self.assertEqual(spoken, "這是一般回答。")
        self.assertEqual(llm.committed[-1], spoken)


class KnowledgeTurnTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path_patch = patch.object(
            settings, "SETTINGS_FILE", Path(self.directory.name) / "knowledge_settings.yaml"
        )
        self.path_patch.start()
        settings.SETTINGS_FILE.write_text(
            "avatars: {alpha: {enabled: true, dataset_ids: [kb_alpha]}}", encoding="utf-8")
        self.avatar = FakeAvatar()
        config = SimpleNamespace(
            model=SimpleNamespace(avatar_id="alpha"),
            asr=SimpleNamespace(type="whisper", model_size="base"),
            vad=SimpleNamespace(),
            reply_streaming=SimpleNamespace(),
        )
        self.session = VoiceTurnSession(93, config, self.avatar, llm=FakeLlm())
        self.session._segmenter = SimpleNamespace(reset=lambda: None, is_speaking=False)
        self.events = []
        self.session.attach_event_sink(lambda raw: self.events.append(json.loads(raw)))

    async def asyncTearDown(self):
        await self.session.close()
        self.path_patch.stop()
        self.directory.cleanup()

    async def _turn(self, result=None, failure=None):
        async def fake_retrieve(request: RetrievalRequest):
            self.assertEqual(request.question, "問題")
            self.assertEqual(request.dataset_ids, ("kb_alpha",))
            if failure:
                raise failure
            return result

        with answering(self.session, "一般回答") as llm, patch.object(
            self.session._llm, "retrieve", fake_retrieve
        ):
            await self.session.start_text_turn("問題", interrupt=False)
            await self.session._turn_task
        return llm.request

    async def test_matched_context_is_only_this_turns_prompt(self):
        request = await self._turn(
            Retrieval(
                status="matched",
                sources=(
                    RetrievedChunk(
                        document_name="手冊",
                        content="可查的事實",
                        document_id="doc_1",
                        dataset_id="kb_alpha",
                    ),
                ),
            )
        )
        self.assertEqual([chunk.content for chunk in request.retrieval], ["可查的事實"])
        self.assertEqual([e["status"] for e in self.events if e["type"] == "rag_retrieval"], ["matched"])

    async def test_no_hit_keeps_retrieval_status_out_of_the_answer(self):
        request = await self._turn(Retrieval(status="empty", sources=()))
        self.assertEqual(request.retrieval, ())
        self.assertEqual(self.avatar.messages[0][0], "一般回答")
        self.assertEqual(
            [e["status"] for e in self.events if e["type"] == "rag_retrieval"],
            ["empty"],
        )

    async def test_failure_continues_existing_answer(self):
        request = await self._turn(failure=ServiceError("embedding offline"))
        self.assertEqual(request.retrieval, ())
        self.assertEqual([e["status"] for e in self.events if e["type"] == "rag_retrieval"], ["unavailable"])

    async def test_interruption_during_retrieval_drops_old_result(self):
        started = asyncio.Event()

        async def delayed_retrieve(_request: RetrievalRequest):
            started.set()
            await asyncio.sleep(3600)
            return Retrieval(status="matched", sources=())

        with answering(self.session, "") as llm, patch.object(
            self.session._llm, "retrieve", delayed_retrieve
        ):
            old = await self.session.start_text_turn("問題", interrupt=False)
            await asyncio.wait_for(started.wait(), timeout=2)
            await self.session.interrupt()
            await asyncio.sleep(0)
        self.assertEqual(llm.calls, 0)
        self.assertFalse([e for e in self.events if e["type"] == "rag_retrieval" and e["turn_id"] == old["turn_id"]])

    async def test_retrieval_gets_the_question_before_until_the_visitor_changes(self):
        asked = []

        async def retrieve(request: RetrievalRequest):
            asked.append((request.question, request.previous_question))
            return Retrieval(status="empty", sources=())

        async def ask(question):
            await self.session.start_text_turn(question, interrupt=True)
            await self.session._turn_task

        with answering(self.session, "一般回答"), patch.object(self.session._llm, "retrieve", retrieve):
            await ask("HBM 是什麼？")
            await ask("那有哪些公司在做？")
            # A handoff retrieves once more within the same turn.
            await self.session._answer_inputs(
                "那有哪些公司在做？", self.session._asked[0], self.session._generation)
            self.session.reset_conversation()
            await ask("它的缺點呢？")
        self.assertEqual(asked, [
            ("HBM 是什麼？", ""),
            ("那有哪些公司在做？", "HBM 是什麼？"),
            ("那有哪些公司在做？", "HBM 是什麼？"),
            ("它的缺點呢？", ""),
        ])

    async def test_turn_uses_its_profiles_document_filter(self):
        config = Config()
        config.profile_id = "main"
        config.profile_rag = {
            "enabled": True,
            "dataset_ids": ["kb_alpha"],
            "document_scope": "selected",
            "document_ids": ["doc_1"],
        }
        session = VoiceTurnSession(99, config, FakeAvatar(), llm=FakeLlm())
        retrieve = AsyncMock(
            return_value=Retrieval(
                status="matched",
                sources=(
                    RetrievedChunk(
                        document_name="角色專屬文本",
                        content="僅此角色的事實",
                        document_id="doc_1",
                        dataset_id="kb_alpha",
                    ),
                ),
            )
        )
        try:
            with patch.object(session._llm, "retrieve", retrieve), answering(session, "回答") as llm:
                await session.start_text_turn("文件問題")
                await session._turn_task
            retrieve.assert_awaited_once_with(
                RetrievalRequest(question="文件問題", dataset_ids=("kb_alpha",), document_ids=("doc_1",))
            )
            self.assertEqual([chunk.content for chunk in llm.request.retrieval], ["僅此角色的事實"])
        finally:
            await session.close()
