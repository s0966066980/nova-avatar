# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Runtime tests for session-scoped AI stage greeting preparation and chat route guard."""
from __future__ import annotations

import asyncio
import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.config.schema import Config
from src.llm.greeting_generator import GreetingGenerationError
from src.server.routes import chat
from src.server.state import state
from src.server.voice_session import VoiceTurnSession
from tests.test_voice_session import FakeAvatar


def _stage_config(
    *,
    welcome_mode: str = "scripts",
    welcome_text: str = "預設歡迎詞",
    welcome_prompt: str = "產生熱情簡短的歡迎詞",
    welcome_min_chars: int = 10,
    welcome_max_chars: int = 40,
    recommended_prompts_mode: str = "scripts",
    recommended_prompts: list[str] | None = None,
    recommended_prompts_prompt: str = "產生訪客可能想問的問題",
    recommended_prompts_count: int = 3,
    recommended_prompts_max_chars: int = 24,
    recommended_prompts_use_kb: bool = False,
    composer_enabled: bool = False,
    locale: str = "zh-TW",
) -> Config:
    config = Config()
    config.conversation.locale = locale
    config.stage.welcome_mode = welcome_mode
    config.stage.welcome_text = welcome_text
    config.stage.welcome_prompt = welcome_prompt
    config.stage.welcome_min_chars = welcome_min_chars
    config.stage.welcome_max_chars = welcome_max_chars
    config.stage.recommended_prompts_mode = recommended_prompts_mode
    config.stage.recommended_prompts = list(recommended_prompts or [])
    config.stage.recommended_prompts_prompt = recommended_prompts_prompt
    config.stage.recommended_prompts_count = recommended_prompts_count
    config.stage.recommended_prompts_max_chars = recommended_prompts_max_chars
    config.stage.recommended_prompts_use_kb = recommended_prompts_use_kb
    config.stage.composer_enabled = composer_enabled
    return config


class StageGreetingRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def _make_session(self, config: Config, *, presenter: str = "stage"):
        avatar = FakeAvatar()
        avatar.config = deepcopy(config)
        session = VoiceTurnSession(42, config, avatar, presenter=presenter)
        events: list[dict] = []
        session.attach_event_sink(lambda raw: events.append(json.loads(raw)))
        self.addAsyncCleanup(session.close)
        return session, events

    async def test_scripts_mode_does_not_schedule_ai_generation(self):
        config = _stage_config(
            welcome_mode="scripts",
            recommended_prompts_mode="scripts",
            recommended_prompts=["公司簡介"],
        )
        with (
            patch(
                "src.llm.greeting_generator.generate_stage_welcome",
                new_callable=AsyncMock,
            ) as gen_welcome,
            patch(
                "src.llm.greeting_generator.generate_recommended_prompts",
                new_callable=AsyncMock,
            ) as gen_prompts,
        ):
            session, events = self._make_session(config)
            await asyncio.sleep(0.05)

        self.assertIsNone(session._stage_greeting_task)
        self.assertEqual(session._stage_recommended_prompts, [])
        gen_welcome.assert_not_awaited()
        gen_prompts.assert_not_awaited()
        self.assertNotIn("stage_greeting_ready", [e["type"] for e in events])

    async def test_console_presenter_does_not_schedule_ai_generation(self):
        config = _stage_config(welcome_mode="ai", recommended_prompts_mode="ai")
        with (
            patch(
                "src.llm.greeting_generator.generate_stage_welcome",
                new_callable=AsyncMock,
            ) as gen_welcome,
            patch(
                "src.llm.greeting_generator.generate_recommended_prompts",
                new_callable=AsyncMock,
            ) as gen_prompts,
        ):
            session, events = self._make_session(config, presenter="console")
            await asyncio.sleep(0.05)

        self.assertIsNone(session._stage_greeting_task)
        gen_welcome.assert_not_awaited()
        gen_prompts.assert_not_awaited()
        self.assertNotIn("stage_greeting_ready", [e["type"] for e in events])

    async def test_stage_connect_generates_only_ai_sections_and_emits_event(self):
        config = _stage_config(
            welcome_mode="ai",
            recommended_prompts_mode="scripts",
            recommended_prompts=["靜態提問一"],
            locale="en-US",
        )
        with (
            patch(
                "src.llm.greeting_generator.generate_stage_welcome",
                new_callable=AsyncMock,
                return_value={"text": "Welcome to Nova Avatar!", "length": 20, "in_range": True, "attempts": 1},
            ) as gen_welcome,
            patch(
                "src.llm.greeting_generator.generate_recommended_prompts",
                new_callable=AsyncMock,
            ) as gen_prompts,
        ):
            session, events = self._make_session(config)
            task = session._stage_greeting_task
            self.assertIsNotNone(task)
            await task

        gen_welcome.assert_awaited_once()
        self.assertEqual(gen_welcome.await_args.kwargs["locale"], "en-US")
        gen_prompts.assert_not_awaited()
        ready_events = [e for e in events if e["type"] == "stage_greeting_ready"]
        self.assertEqual(len(ready_events), 1)
        payload = ready_events[0]
        self.assertEqual(payload["welcome_mode"], "ai")
        self.assertEqual(payload["welcome_text"], "Welcome to Nova Avatar!")
        self.assertEqual(payload["recommended_prompts_mode"], "scripts")
        self.assertEqual(payload["recommended_prompts"], ["靜態提問一"])
        self.assertEqual(session._stage_recommended_prompts, [])

    async def test_reset_conversation_clears_stale_prompts_and_regenerates(self):
        config = _stage_config(welcome_mode="ai", recommended_prompts_mode="ai")
        welcome_results = [
            {"text": "第一輪 AI 歡迎詞", "length": 9, "in_range": True, "attempts": 1},
            {"text": "第二輪 AI 歡迎詞", "length": 9, "in_range": True, "attempts": 1},
        ]
        prompt_results = [
            {"items": ["問題A", "問題B"], "count": 2, "attempts": 1, "used_kb": False, "kb_names": []},
            {"items": ["問題C", "問題D"], "count": 2, "attempts": 1, "used_kb": False, "kb_names": []},
        ]
        with (
            patch(
                "src.llm.greeting_generator.generate_stage_welcome",
                new_callable=AsyncMock,
                side_effect=welcome_results,
            ),
            patch(
                "src.llm.greeting_generator.generate_recommended_prompts",
                new_callable=AsyncMock,
                side_effect=prompt_results,
            ),
            patch("src.server.voice_session.clear_session_history"),
        ):
            session, events = self._make_session(config)
            await session._stage_greeting_task
            self.assertEqual(session._stage_recommended_prompts, ["問題A", "問題B"])
            first_epoch = session._conversation_epoch

            session.reset_conversation()
            self.assertEqual(session._conversation_epoch, first_epoch + 1)
            self.assertEqual(session._stage_recommended_prompts, [])
            await session._stage_greeting_task

        self.assertEqual(session._stage_recommended_prompts, ["問題C", "問題D"])
        ready_events = [e for e in events if e["type"] == "stage_greeting_ready"]
        self.assertEqual(len(ready_events), 2)
        self.assertEqual(ready_events[1]["welcome_text"], "第二輪 AI 歡迎詞")
        self.assertEqual(ready_events[1]["recommended_prompts"], ["問題C", "問題D"])

    async def test_re_reset_cancels_stale_generation_and_drops_old_result(self):
        config = _stage_config(welcome_mode="scripts", recommended_prompts_mode="ai")
        gate_first = asyncio.Event()
        gate_second = asyncio.Event()
        calls = 0

        async def fake_gen_prompts(*_args, **_kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                await gate_first.wait()
                return {"items": ["過期題目"], "count": 1, "attempts": 1, "used_kb": False, "kb_names": []}
            await gate_second.wait()
            return {"items": ["最新題目"], "count": 1, "attempts": 1, "used_kb": False, "kb_names": []}

        with (
            patch(
                "src.llm.greeting_generator.generate_recommended_prompts",
                side_effect=fake_gen_prompts,
            ),
            patch("src.server.voice_session.clear_session_history"),
        ):
            session, events = self._make_session(config)
            first_task = session._stage_greeting_task
            await asyncio.sleep(0)

            session.reset_conversation()
            second_task = session._stage_greeting_task
            self.assertIsNot(first_task, second_task)
            gate_first.set()
            await asyncio.gather(first_task, return_exceptions=True)
            self.assertTrue(first_task.cancelled())

            gate_second.set()
            await second_task

        self.assertEqual(session._stage_recommended_prompts, ["最新題目"])
        ready_events = [e for e in events if e["type"] == "stage_greeting_ready"]
        self.assertEqual(len(ready_events), 1)
        self.assertEqual(ready_events[0]["recommended_prompts"], ["最新題目"])

    async def test_close_cancels_in_flight_greeting_task(self):
        config = _stage_config(welcome_mode="ai", recommended_prompts_mode="ai")
        started = asyncio.Event()
        blocker = asyncio.Event()

        async def slow_welcome(*_args, **_kwargs):
            started.set()
            await blocker.wait()
            return {"text": "不應送出", "length": 4, "in_range": True, "attempts": 1}

        with (
            patch(
                "src.llm.greeting_generator.generate_stage_welcome",
                side_effect=slow_welcome,
            ),
            patch(
                "src.llm.greeting_generator.generate_recommended_prompts",
                new_callable=AsyncMock,
                return_value={"items": ["不應送出"], "count": 1, "attempts": 1, "used_kb": False, "kb_names": []},
            ),
        ):
            session, events = self._make_session(config)
            task = session._stage_greeting_task
            await started.wait()
            await session.close()
            await asyncio.gather(task, return_exceptions=True)

        self.assertTrue(task.cancelled())
        self.assertEqual(session._stage_recommended_prompts, [])
        self.assertNotIn("stage_greeting_ready", [e["type"] for e in events])

    async def test_graceful_degradation_on_timeout_and_generation_error(self):
        config = _stage_config(welcome_mode="ai", recommended_prompts_mode="ai")
        with (
            patch(
                "src.llm.greeting_generator.generate_stage_welcome",
                new_callable=AsyncMock,
                side_effect=GreetingGenerationError("AI 歡迎詞生成逾時，請稍後重試"),
            ),
            patch(
                "src.llm.greeting_generator.generate_recommended_prompts",
                new_callable=AsyncMock,
                side_effect=asyncio.TimeoutError("boom"),
            ),
            patch("src.server.voice_session.commit_session_history") as commit_hist,
        ):
            session, events = self._make_session(config)
            await session._stage_greeting_task

        self.assertFalse(session._closed)
        self.assertEqual(session._stage_recommended_prompts, [])
        self.assertNotIn("stage_greeting_ready", [e["type"] for e in events])
        commit_hist.assert_not_called()

    async def test_partial_failure_still_emits_successful_ai_section(self):
        config = _stage_config(welcome_mode="ai", recommended_prompts_mode="ai")
        with (
            patch(
                "src.llm.greeting_generator.generate_stage_welcome",
                new_callable=AsyncMock,
                side_effect=GreetingGenerationError("welcome timeout"),
            ),
            patch(
                "src.llm.greeting_generator.generate_recommended_prompts",
                new_callable=AsyncMock,
                return_value={"items": ["現場有哪些展品？"], "count": 1, "attempts": 1, "used_kb": False, "kb_names": []},
            ),
        ):
            session, events = self._make_session(config)
            await session._stage_greeting_task

        self.assertEqual(session._stage_recommended_prompts, ["現場有哪些展品？"])
        ready_events = [e for e in events if e["type"] == "stage_greeting_ready"]
        self.assertEqual(len(ready_events), 1)
        self.assertEqual(ready_events[0]["welcome_text"], "")
        self.assertEqual(ready_events[0]["welcome_mode"], "ai")
        self.assertEqual(ready_events[0]["recommended_prompts"], ["現場有哪些展品？"])
        self.assertEqual(ready_events[0]["recommended_prompts_mode"], "ai")

    async def test_chat_route_accepts_ai_session_prompt_when_composer_disabled(self):
        config = _stage_config(
            composer_enabled=False,
            recommended_prompts_mode="ai",
            recommended_prompts=["靜態題目"],
        )
        orig = {
            name: getattr(state, name, None)
            for name in ("config", "avatar_streams", "voice_sessions", "session_roles", "session_clients")
        }
        state.config = config
        state.avatar_streams = {}
        state.voice_sessions = {}
        state.session_roles = {}
        state.session_clients = {}
        try:
            avatar = SimpleNamespace(config=deepcopy(config), flush_talk=MagicMock())
            stage_session = VoiceTurnSession(202, config, avatar, presenter="stage")
            stage_session.attach_event_sink(lambda _raw: None)
            stage_session._stage_recommended_prompts = ["  AI 推薦題目  "]
            stage_session.start_text_turn = AsyncMock(
                return_value={"turn_id": "t-ai-1", "delivery": "events"}
            )
            state.add_session(202, avatar, role="stage")
            state.voice_sessions[202] = stage_session
            state.session_clients[202] = "stage-owner"

            app = web.Application()
            app.router.add_post("/human", chat.human)
            try:
                async with TestClient(TestServer(app)) as client:
                    denied = await client.post(
                        "/human",
                        json={
                            "type": "chat",
                            "sessionid": 202,
                            "client_id": "stage-owner",
                            "text": "任意未授權問題",
                        },
                    )
                    self.assertEqual(denied.status, 409)
                    self.assertEqual(await denied.text(), "composer_disabled")

                    allowed_ai = await client.post(
                        "/human",
                        json={
                            "type": "chat",
                            "sessionid": 202,
                            "client_id": "stage-owner",
                            "text": "AI 推薦題目",
                        },
                    )
                    self.assertEqual(allowed_ai.status, 200)

                    allowed_static = await client.post(
                        "/human",
                        json={
                            "type": "chat",
                            "sessionid": 202,
                            "client_id": "stage-owner",
                            "text": "靜態題目",
                        },
                    )
                    self.assertEqual(allowed_static.status, 200)
                    self.assertEqual(stage_session.start_text_turn.await_count, 2)
            finally:
                await stage_session.close()
        finally:
            for name, value in orig.items():
                setattr(state, name, value)
