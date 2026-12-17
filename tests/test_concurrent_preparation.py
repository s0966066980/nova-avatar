# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Concurrent pre-answer routing, knowledge retrieval, and attachment preparation."""
from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.config.schema import WeatherConfig
from src.knowledge import settings
from src.knowledge.schemas import Retrieval, RetrievedChunk
from src.llm.service import _session_llm_instances
from src.server.voice_session import VoiceTurnSession

DATASET_A = "kb_concurrent"


class _FakeAvatar:
    def __init__(self, sessionid: int = 97):
        self.sessionid = sessionid
        self.messages = []

    def put_msg_txt(self, text, data=None):
        self.messages.append((text, data))

    def flush_talk(self):
        pass

    def configure_media_fence(self, **_kwargs):
        pass


class ConcurrentPreparationTests(unittest.IsolatedAsyncioTestCase):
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
        _session_llm_instances.pop(97, None)
        settings.save_avatar_settings("alpha", enabled=True, dataset_ids=[DATASET_A])
        self.avatar = _FakeAvatar(97)
        config = SimpleNamespace(
            model=SimpleNamespace(avatar_id="alpha"),
            asr=SimpleNamespace(type="whisper", model_size="base", language="zh"),
            vad=SimpleNamespace(),
            reply_streaming=SimpleNamespace(),
            weather=WeatherConfig(enabled=True, county="", town=""),
        )
        self.session = VoiceTurnSession(97, config, self.avatar)
        self.session._segmenter = SimpleNamespace(reset=lambda: None, is_speaking=False)
        self.events = []
        self.session.attach_event_sink(lambda raw: self.events.append(json.loads(raw)))

    async def asyncTearDown(self):
        await self.session.close()
        _session_llm_instances.pop(97, None)
        self.legacy_patch.stop()
        self.settings_patch.stop()
        self.directory.cleanup()

    async def test_routing_and_knowledge_retrieval_run_concurrently(self):
        timings: dict[str, tuple[float, float]] = {}
        llm_calls = []

        def slow_plan(_config, _text, _history, _confirmed, **_kwargs):
            start = time.perf_counter()
            time.sleep(0.15)
            timings["routing"] = (start, time.perf_counter())
            return {
                "route": "specialist",
                "pure_weather": False,
                "county": "臺北市",
                "town": "",
                "kind": "forecast",
                "start_date": "2026-12-07",
                "end_date": "2026-12-07",
                "clarification": "",
                "context": "",
            }

        async def slow_retrieve(_req):
            start = time.perf_counter()
            await asyncio.sleep(0.15)
            timings["retrieval"] = (start, time.perf_counter())
            return Retrieval(
                status="matched",
                sources=(
                    RetrievedChunk(
                        document_name="展覽手冊",
                        content="展覽開放時間為 09:00-17:00",
                        document_id="doc-1",
                        dataset_id=DATASET_A,
                        score=0.92,
                    ),
                ),
            )

        async def fast_weather(_query):
            return {
                "status": "available",
                "county": "臺北市",
                "town": "",
                "kind": "forecast",
                "cached": False,
                "query_seconds": 0.01,
                "start_date": "2026-12-07",
                "end_date": "2026-12-07",
                "dataset": "預報",
                "fields": {},
                "probability_note": "",
            }

        def fake_llm(_text, _avatar, **kwargs):
            llm_calls.append(kwargs)
            return "綜合回答"

        started = time.perf_counter()
        with patch("src.server.voice_session.resolve_weather_plan", side_effect=slow_plan), patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(retrieve=slow_retrieve),
        ), patch(
            "src.server.voice_session.weather_service.query", side_effect=fast_weather
        ), patch("src.server.voice_session.llm_response", side_effect=fake_llm):
            await self.session.start_text_turn("今天臺北天氣如何？順便介紹展覽開放時間", interrupt=False)
            await self.session._turn_task
        elapsed = time.perf_counter() - started

        # Routing and retrieval overlapped rather than running back-to-back.
        self.assertLess(timings["retrieval"][0], timings["routing"][1])
        self.assertLess(timings["routing"][0], timings["retrieval"][1])
        self.assertLess(elapsed, 0.28)
        self.assertEqual(len(llm_calls), 1)
        self.assertIn("展覽開放時間為 09:00-17:00", llm_calls[0]["rag_context"])
        self.assertIn("【本輪氣象工具資料】", llm_calls[0]["rag_context"])

        stages = self.session.metrics_snapshot()["stage_seconds"]
        self.assertIsNotNone(stages["pre_answer"])
        self.assertIsNotNone(stages["routing"])
        self.assertIsNotNone(stages["retrieval"])

    async def test_routing_and_attachments_preparation_run_concurrently(self):
        timings: dict[str, tuple[float, float]] = {}
        llm_texts = []

        def slow_plan(_config, _text, _history, _confirmed, **_kwargs):
            start = time.perf_counter()
            time.sleep(0.15)
            timings["routing"] = (start, time.perf_counter())
            return {"route": "answer", "pure_weather": False, "context": ""}

        def slow_prepare(question, _resolved, _config, _progress, _is_current):
            start = time.perf_counter()
            time.sleep(0.15)
            timings["attachments"] = (start, time.perf_counter())
            return f"[ATTACHED] {question}"

        def fake_llm(text, _avatar, **_kwargs):
            llm_texts.append(text)
            return "附件分析回答"

        settings.save_avatar_settings("alpha", enabled=False, dataset_ids=[])
        self.session._rag_snapshot = {"enabled": False, "dataset_ids": []}
        self.session.attachments.validate_selection = lambda _sel: [
            (SimpleNamespace(submitted=False), [1])
        ]
        self.session.attachments.prepare_question = slow_prepare

        started = time.perf_counter()
        with patch("src.server.voice_session.resolve_weather_plan", side_effect=slow_plan), patch(
            "src.server.attachments.vision_ready", return_value=True
        ), patch("src.server.voice_session.llm_response", side_effect=fake_llm):
            await self.session.start_text_turn("請幫我分析這份簡報", interrupt=False)
            await self.session._turn_task
        elapsed = time.perf_counter() - started

        self.assertLess(timings["attachments"][0], timings["routing"][1])
        self.assertLess(timings["routing"][0], timings["attachments"][1])
        self.assertLess(elapsed, 0.28)
        self.assertEqual(llm_texts, ["[ATTACHED] 請幫我分析這份簡報"])

    async def test_clarify_cancels_in_flight_retrieval_and_speaks_clarification(self):
        retrieval_cancelled = False
        llm_calls = []

        def clarify_plan(_config, _text, _history, _confirmed, **_kwargs):
            time.sleep(0.05)
            return {
                "route": "clarify",
                "pure_weather": True,
                "clarification": "請問您想查詢臺灣哪個縣市的天氣？",
                "context": "",
            }

        async def slow_retrieve(_req):
            nonlocal retrieval_cancelled
            try:
                await asyncio.sleep(1.0)
                return Retrieval(status="empty", sources=())
            except asyncio.CancelledError:
                retrieval_cancelled = True
                raise

        started = time.perf_counter()
        with patch("src.server.voice_session.resolve_weather_plan", side_effect=clarify_plan), patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(retrieve=slow_retrieve),
        ), patch("src.server.voice_session.llm_response", side_effect=lambda *a, **kw: llm_calls.append(1)):
            await self.session.start_text_turn("大安區明天天氣如何，順便問一下？", interrupt=False)
            if self.session._turn_task:
                await self.session._turn_task
        elapsed = time.perf_counter() - started

        self.assertTrue(retrieval_cancelled)
        self.assertLess(elapsed, 0.4)
        self.assertEqual(llm_calls, [])
        self.assertEqual([e for e in self.events if e["type"] == "rag_retrieval"], [])
        self.assertIn("哪個縣市", self.avatar.messages[-1][0])

    async def test_stage3_pure_weather_discards_speculative_retrieval_without_strict_refusal(self):
        llm_calls = []

        def pure_weather_plan(_config, _text, _history, _confirmed, **_kwargs):
            time.sleep(0.05)
            return {
                "route": "specialist",
                "pure_weather": True,
                "county": "臺北市",
                "town": "大安區",
                "kind": "forecast",
                "start_date": "2026-12-07",
                "end_date": "2026-12-07",
                "clarification": "",
                "context": "",
            }

        async def empty_retrieve(_req):
            return Retrieval(status="empty", sources=())

        async def fast_weather(_query):
            return {
                "status": "available",
                "county": "臺北市",
                "town": "大安區",
                "kind": "forecast",
                "cached": False,
                "query_seconds": 0.01,
                "start_date": "2026-12-07",
                "end_date": "2026-12-07",
                "dataset": "預報",
                "fields": {},
                "probability_note": "",
            }

        with patch("src.server.voice_session.resolve_weather_plan", side_effect=pure_weather_plan), patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(retrieve=empty_retrieve),
        ), patch(
            "src.server.voice_session.weather_service.query", side_effect=fast_weather
        ), patch("src.server.voice_session.llm_response", side_effect=lambda *a, **kw: llm_calls.append(kw) or "大安區晴天"):
            await self.session.start_text_turn("大安區明天天氣如何，順便問一下？", interrupt=False)
            await self.session._turn_task

        self.assertEqual(len(llm_calls), 1)
        self.assertIn("【本輪氣象工具資料】", llm_calls[0]["rag_context"])
        self.assertEqual([e for e in self.events if e["type"] == "rag_retrieval"], [])

    async def test_strict_grounding_refusal_still_triggers_when_concurrent_retrieval_is_empty(self):
        llm_calls = []

        def answer_plan(_config, _text, _history, _confirmed, **_kwargs):
            time.sleep(0.03)
            return {"route": "answer", "pure_weather": False, "context": ""}

        async def empty_retrieve(_req):
            await asyncio.sleep(0.03)
            return Retrieval(status="empty", sources=())

        with patch("src.server.voice_session.resolve_weather_plan", side_effect=answer_plan), patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(retrieve=empty_retrieve),
        ), patch("src.server.voice_session.llm_response", side_effect=lambda *a, **kw: llm_calls.append(1)):
            await self.session.start_text_turn("你們有賣什麼產品？", interrupt=False)
            if self.session._turn_task:
                await self.session._turn_task

        self.assertEqual(llm_calls, [])
        rag_events = [e for e in self.events if e["type"] == "rag_retrieval"]
        self.assertEqual(len(rag_events), 1)
        self.assertTrue(rag_events[0]["strict_refusal"])
        self.assertEqual(len(self.avatar.messages), 1)

    async def test_interruption_during_concurrent_preparation_cancels_retrieval(self):
        retrieval_cancelled = False
        retrieval_started = asyncio.Event()
        llm_calls = []

        def slow_plan(_config, _text, _history, _confirmed, **_kwargs):
            time.sleep(0.4)
            return {"route": "answer", "pure_weather": False, "context": ""}

        async def slow_retrieve(_req):
            nonlocal retrieval_cancelled
            retrieval_started.set()
            try:
                await asyncio.sleep(1.0)
                return Retrieval(status="empty", sources=())
            except asyncio.CancelledError:
                retrieval_cancelled = True
                raise

        with patch("src.server.voice_session.resolve_weather_plan", side_effect=slow_plan), patch(
            "src.server.voice_session.get_knowledge_service",
            return_value=SimpleNamespace(retrieve=slow_retrieve),
        ), patch("src.server.voice_session.llm_response", side_effect=lambda *a, **kw: llm_calls.append(1)):
            await self.session.start_text_turn("請介紹公司歷史", interrupt=False)
            await asyncio.wait_for(retrieval_started.wait(), timeout=1.0)
            await self.session.interrupt()

        self.assertTrue(retrieval_cancelled)
        self.assertEqual(llm_calls, [])
        self.assertEqual([e for e in self.events if e["type"] == "rag_retrieval"], [])


if __name__ == "__main__":
    unittest.main()
