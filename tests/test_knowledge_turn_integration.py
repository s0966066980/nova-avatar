# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Turn-level integration tests for KnowledgeService retrieval, strict_grounding, budget timeout, and exemptions."""
from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.config.schema import WeatherConfig
from src.knowledge import settings
from src.knowledge.config import KnowledgeError
from src.knowledge.schemas import Retrieval, RetrievalRequest, RetrievedChunk
from src.llm.service import _session_llm_instances, session_history
from src.server.voice_session import VoiceTurnSession
from src.weather import ANSWER_CONTEXT

DATASET_A = "kb_alpha"


class _FakeAvatar:
    def __init__(self, sessionid: int = 93):
        self.sessionid = sessionid
        self.messages = []

    def put_msg_txt(self, text, data=None):
        self.messages.append((text, data))

    def flush_talk(self):
        pass

    def configure_media_fence(self, **_kwargs):
        pass


class KnowledgeTurnIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.settings_patch = patch.object(
            settings, "SETTINGS_FILE", Path(self.directory.name) / "knowledge_settings.yaml"
        )
        self.legacy_patch = patch.object(
            settings, "LEGACY_SETTINGS_FILE", Path(self.directory.name) / "ragflow_settings.yaml"
        )
        self.settings_patch.start()
        self.legacy_patch.start()
        _session_llm_instances.pop(93, None)
        settings.save_avatar_settings("alpha", enabled=True, dataset_ids=[DATASET_A])
        self.avatar = _FakeAvatar(93)
        config = SimpleNamespace(
            model=SimpleNamespace(avatar_id="alpha"),
            asr=SimpleNamespace(type="whisper", model_size="base", language="zh"),
            vad=SimpleNamespace(),
            reply_streaming=SimpleNamespace(),
            weather=WeatherConfig(enabled=True, county="臺北市", town=""),
        )
        self.session = VoiceTurnSession(93, config, self.avatar)
        self.session._segmenter = SimpleNamespace(reset=lambda: None, is_speaking=False)
        self.events = []
        self.session.attach_event_sink(lambda raw: self.events.append(json.loads(raw)))

    async def asyncTearDown(self):
        await self.session.close()
        _session_llm_instances.pop(93, None)
        self.legacy_patch.stop()
        self.settings_patch.stop()
        self.directory.cleanup()

    async def _run_turn(self, question="問題", result=None, failure=None, delay: float = 0.0):
        llm_calls = []
        requests: list[RetrievalRequest] = []

        def fake_llm(_text, avatar, **kwargs):
            llm_calls.append(kwargs)
            info = dict(kwargs.get("datainfo") or {})
            info["fragment_sequence"] = 0
            avatar.put_msg_txt("一般回答", info)
            return "一般回答"

        async def fake_retrieve(req: RetrievalRequest):
            requests.append(req)
            if delay > 0:
                await asyncio.sleep(delay)
            if failure:
                raise failure
            return result

        fake_service = SimpleNamespace(retrieve=fake_retrieve)
        with patch("src.server.voice_session.llm_response", side_effect=fake_llm), patch(
            "src.server.voice_session.get_knowledge_service", return_value=fake_service
        ):
            await self.session.start_text_turn(question, interrupt=False)
            await self.session._turn_task
        return llm_calls, requests

    async def test_matched_context_is_injected_with_document_scope(self):
        settings.save_avatar_settings(
            "alpha",
            enabled=True,
            dataset_ids=[DATASET_A],
            document_ids=["doc_1"],
            strict_grounding=True,
        )
        calls, requests = await self._run_turn(
            result=Retrieval(
                status="matched",
                sources=(
                    RetrievedChunk(
                        document_name="手冊",
                        content="可查的事實",
                        document_id="doc_1",
                        dataset_id=DATASET_A,
                        score=0.91,
                    ),
                ),
            )
        )
        self.assertEqual(
            requests,
            [RetrievalRequest(question="問題", dataset_ids=(DATASET_A,), document_ids=("doc_1",))],
        )
        self.assertIn("可查的事實", calls[0]["rag_context"])
        self.assertIn("嚴格依據", calls[0]["rag_context"])
        rag_events = [e for e in self.events if e["type"] == "rag_retrieval"]
        self.assertEqual([e["status"] for e in rag_events], ["matched"])
        self.assertFalse(rag_events[0]["strict_refusal"])
        self.assertEqual(rag_events[0]["sources"][0]["document_id"], "doc_1")

    async def test_empty_with_strict_off_falls_back_to_llm(self):
        settings.save_avatar_settings("alpha", enabled=True, dataset_ids=[DATASET_A], strict_grounding=False)
        calls, _ = await self._run_turn(result=Retrieval(status="empty", sources=()))
        self.assertNotIn("rag_context", calls[0])
        self.assertEqual(self.avatar.messages[0][0], "一般回答")
        self.assertEqual(
            [e["type"] for e in self.events if e["type"] == "assistant_response_done"],
            ["assistant_response_done"],
        )
        rag_events = [e for e in self.events if e["type"] == "rag_retrieval"]
        self.assertEqual([e["status"] for e in rag_events], ["empty"])
        self.assertFalse(rag_events[0]["strict_refusal"])

    async def test_unavailable_with_strict_off_falls_back_to_llm(self):
        settings.save_avatar_settings("alpha", enabled=True, dataset_ids=[DATASET_A], strict_grounding=False)
        calls, _ = await self._run_turn(failure=KnowledgeError("embedding offline"))
        self.assertNotIn("rag_context", calls[0])
        rag_events = [e for e in self.events if e["type"] == "rag_retrieval"]
        self.assertEqual([e["status"] for e in rag_events], ["unavailable"])
        self.assertFalse(rag_events[0]["strict_refusal"])

    async def test_strict_grounding_refuses_on_empty_without_calling_llm(self):
        calls, _ = await self._run_turn(result=Retrieval(status="empty", sources=()))
        self.assertEqual(calls, [])
        self.assertEqual(len(self.avatar.messages), 1)
        refusal_text, envelope = self.avatar.messages[0]
        self.assertEqual(refusal_text, settings.DEFAULT_REFUSAL_MESSAGE)
        self.assertEqual(
            [e["text_delta"] for e in self.events if e["type"] == "assistant_response_delta"],
            [settings.DEFAULT_REFUSAL_MESSAGE],
        )
        rag_events = [e for e in self.events if e["type"] == "rag_retrieval"]
        self.assertEqual([e["status"] for e in rag_events], ["empty"])
        self.assertTrue(rag_events[0]["strict_refusal"])
        self.session.register_fragment(refusal_text, envelope)
        self.session.on_output_audio_frame({**envelope, "fragment_end": True}, active=True)
        self.assertTrue(self.session._commit_history("completed", turn_id=envelope["turn_id"]))
        self.assertEqual(
            session_history(93),
            [
                {"role": "user", "content": "問題"},
                {"role": "assistant", "content": settings.DEFAULT_REFUSAL_MESSAGE},
            ],
        )

    async def test_timeout_budget_yields_unavailable_and_respects_strict_grounding(self):
        with patch.dict("os.environ", {"NOVA_KNOWLEDGE_RETRIEVAL_BUDGET_SECONDS": "0.1"}):
            calls, _ = await self._run_turn(
                result=Retrieval(status="matched", sources=()),
                delay=0.5,
            )
            self.assertEqual(calls, [])
            self.assertEqual(self.avatar.messages[0][0], settings.DEFAULT_REFUSAL_MESSAGE)
            rag_events = [e for e in self.events if e["type"] == "rag_retrieval"]
            self.assertEqual([e["status"] for e in rag_events], ["unavailable"])
            self.assertTrue(rag_events[0]["strict_refusal"])

            # With strict_grounding=False, timeout falls back to LLM
            self.session._turn_id = None
            self.events.clear()
            self.avatar.messages.clear()
            settings.save_avatar_settings(
                "alpha", enabled=True, dataset_ids=[DATASET_A], strict_grounding=False
            )
            calls_relaxed, _ = await self._run_turn(
                result=Retrieval(status="matched", sources=()),
                delay=0.5,
            )
            self.assertEqual(len(calls_relaxed), 1)
            rag_events_relaxed = [e for e in self.events if e["type"] == "rag_retrieval"]
            self.assertEqual([e["status"] for e in rag_events_relaxed], ["unavailable"])
            self.assertFalse(rag_events_relaxed[0]["strict_refusal"])

    async def test_strict_grounding_uses_custom_refusal_and_english_default_locale(self):
        settings.save_avatar_settings(
            "alpha",
            enabled=True,
            dataset_ids=[DATASET_A],
            strict_grounding=True,
            refusal_message="知識庫沒有這項資訊，請洽值班人員。",
        )
        calls, _ = await self._run_turn(result=Retrieval(status="empty", sources=()))
        self.assertEqual(calls, [])
        self.assertEqual(self.avatar.messages[0][0], "知識庫沒有這項資訊，請洽值班人員。")

        self.session._turn_id = None
        self.avatar.messages.clear()
        settings.save_avatar_settings("alpha", enabled=True, dataset_ids=[DATASET_A], strict_grounding=True)
        self.session._conversation["locale"] = "en-US"
        calls, _ = await self._run_turn(question="Question", result=Retrieval(status="empty", sources=()))
        self.assertEqual(calls, [])
        self.assertEqual(self.avatar.messages[0][0], settings.DEFAULT_ENGLISH_REFUSAL_MESSAGE)

    async def test_strict_grounding_exempts_selected_attachments(self):
        calls = []

        def fake_llm(_text, avatar, **kwargs):
            calls.append(kwargs)
            info = dict(kwargs.get("datainfo") or {})
            info["fragment_sequence"] = 0
            avatar.put_msg_txt("附件分析回答", info)
            return "附件分析回答"

        async def fake_retrieve(_req):
            return Retrieval(status="empty", sources=())

        with patch.object(
            self.session.attachments,
            "validate_selection",
            return_value=[(SimpleNamespace(submitted=False), ["page-1"])],
        ), patch(
            "src.server.attachments.vision_ready",
            return_value=True,
        ), patch.object(
            self.session.attachments,
            "prepare_question",
            return_value="問題\n[附件重點]",
        ), patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(retrieve=fake_retrieve),
        ), patch(
            "src.server.voice_session.llm_response",
            side_effect=fake_llm,
        ):
            await self.session.start_text_turn("問題", interrupt=False)
            await self.session._turn_task

        self.assertEqual(len(calls), 1)
        self.assertEqual(self.avatar.messages[0][0], "附件分析回答")
        rag_events = [e for e in self.events if e["type"] == "rag_retrieval"]
        self.assertEqual([e["status"] for e in rag_events], ["empty"])
        self.assertFalse(rag_events[0]["strict_refusal"])

    async def test_strict_grounding_exempts_weather_queries(self):
        calls = []

        def fake_llm(_text, _avatar, **kwargs):
            calls.append(kwargs)
            return "天氣與活動回答"

        async def fake_retrieve(_req):
            raise KnowledgeError("offline")

        def mixed_plan(_config, _text, _history, _confirmed, **_kwargs):
            return {
                "route": "specialist",
                "pure_weather": False,
                "county": "臺北市",
                "town": "",
                "kind": "forecast",
                "start_date": "2026-11-16",
                "end_date": "2026-11-16",
                "clarification": "",
                "context": "",
            }

        async def fake_weather(_query):
            return {
                "status": "available",
                "county": "臺北市",
                "town": "",
                "kind": "forecast",
                "cached": False,
                "query_seconds": 0.01,
                "start_date": "2026-11-16",
                "end_date": "2026-11-16",
                "dataset": "預報",
                "fields": {},
                "probability_note": "",
            }

        with patch("src.server.voice_session.resolve_weather_plan", side_effect=mixed_plan), patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(retrieve=fake_retrieve),
        ), patch(
            "src.server.voice_session.weather_service.query", side_effect=fake_weather
        ), patch(
            "src.server.voice_session.llm_response", side_effect=fake_llm
        ):
            await self.session.start_text_turn("今天臺北天氣如何？順便介紹展館", interrupt=False)
            await self.session._turn_task

        self.assertEqual(len(calls), 1)
        self.assertIn("【本輪氣象工具資料】", calls[0]["rag_context"])
        rag_events = [e for e in self.events if e["type"] == "rag_retrieval"]
        self.assertEqual([e["status"] for e in rag_events], ["unavailable"])
        self.assertFalse(rag_events[0]["strict_refusal"])

        # Disabled weather tool still marks weather_plan.context = ANSWER_CONTEXT; strict RAG must not block it.
        self.session._turn_id = None
        calls.clear()
        self.session.config.weather.enabled = False
        with patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(retrieve=fake_retrieve),
        ), patch("src.server.voice_session.llm_response", side_effect=fake_llm):
            await self.session.start_text_turn("今天臺北天氣如何？", interrupt=False)
            await self.session._turn_task
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["rag_context"], ANSWER_CONTEXT)

    async def test_interruption_during_retrieval_drops_old_result(self):
        started = asyncio.Event()
        llm_calls = []

        async def delayed_retrieve(_req):
            started.set()
            await asyncio.sleep(3600)
            return Retrieval(status="matched", sources=())

        with patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(retrieve=delayed_retrieve),
        ), patch(
            "src.server.voice_session.llm_response",
            side_effect=lambda *_args, **_kwargs: llm_calls.append(1),
        ):
            old = await self.session.start_text_turn("問題", interrupt=False)
            await asyncio.wait_for(started.wait(), timeout=2)
            await self.session.interrupt()
            await asyncio.sleep(0)
        self.assertFalse(llm_calls)
        self.assertFalse(
            [e for e in self.events if e["type"] == "rag_retrieval" and e["turn_id"] == old["turn_id"]]
        )

    async def test_prepare_warms_embedding_server_when_knowledge_enabled_and_is_non_fatal(self):
        ensure_calls = 0

        def fake_ensure():
            nonlocal ensure_calls
            ensure_calls += 1

        fake_service = SimpleNamespace(ensure_embedding_server=fake_ensure)
        with patch.object(self.session, "_prepare_sync"), patch(
            "src.server.voice_session.get_knowledge_service", return_value=fake_service
        ):
            await self.session.prepare()
        self.assertEqual(ensure_calls, 1)
        self.assertEqual(self.session._prepare_error, "")

        # Non-fatal if ensure_embedding_server raises
        def failing_ensure():
            nonlocal ensure_calls
            ensure_calls += 1
            raise RuntimeError("embedding binary missing")

        with patch.object(self.session, "_prepare_sync"), patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(ensure_embedding_server=failing_ensure),
        ):
            await self.session.prepare()
        self.assertEqual(ensure_calls, 2)
        self.assertEqual(self.session._prepare_error, "")
        self.assertFalse(any(e.get("state") == "degraded" for e in self.events))

        # Disabled knowledge does not warm embedding server
        settings.save_avatar_settings("alpha", enabled=False, dataset_ids=[DATASET_A])
        with patch.object(self.session, "_prepare_sync"), patch(
            "src.server.voice_session.get_knowledge_service", return_value=fake_service
        ):
            await self.session.prepare()
        self.assertEqual(ensure_calls, 2)

        # Text-only / vad-disabled session still warms when knowledge is enabled
        settings.save_avatar_settings("alpha", enabled=True, dataset_ids=[DATASET_A])
        self.session.config.vad.enabled = False
        with patch.object(self.session, "_prepare_sync"), patch(
            "src.server.voice_session.get_knowledge_service", return_value=fake_service
        ):
            await self.session.prepare()
        self.assertEqual(ensure_calls, 3)
