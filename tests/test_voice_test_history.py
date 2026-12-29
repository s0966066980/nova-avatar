# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for console-triggered voice validation history."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.server.routes.voice_tests import run_voice_test
from src.server.state import state
from src.server.voice_test_history import VoiceTestHistory, evaluate_voice_test


def passing_metrics() -> dict:
    return {
        "turn_id": "turn-1",
        "first_audio_seconds": 1.4,
        "interrupt_stop_seconds": None,
        "listening_resume_seconds": None,
        "max_media_debt_seconds": 0.3,
        "max_abs_av_offset_seconds": 0.05,
        "stale_drops": {},
        "stage_seconds": {"llm_first_token": 0.2, "tts_first_pcm": 0.4},
    }


class VoiceTestEvaluationTests(unittest.TestCase):
    def test_existing_single_turn_gates_pass_and_multi_turn_gates_are_na(self):
        checks, passed = evaluate_voice_test("completed", passing_metrics(), "回答")

        self.assertTrue(passed)
        self.assertTrue(checks["first_audio_seconds"]["passed"])
        self.assertFalse(checks["interrupt_stop_seconds"]["applicable"])
        self.assertIsNone(checks["listening_resume_seconds"]["passed"])

    def test_missing_audio_or_stale_output_fails(self):
        metrics = passing_metrics()
        metrics["first_audio_seconds"] = None
        metrics["stale_drops"] = {"tts:cancelled": 1}

        checks, passed = evaluate_voice_test("completed", metrics, "回答")

        self.assertFalse(passed)
        self.assertFalse(checks["first_audio_seconds"]["passed"])
        self.assertFalse(checks["stale_drops_total"]["passed"])

    def test_late_video_backpressure_is_not_classified_as_stale_output(self):
        metrics = passing_metrics()
        metrics["stale_drops"] = {"webrtc_video:late_video": 5}

        checks, passed = evaluate_voice_test("completed", metrics, "回答")

        self.assertTrue(passed)
        self.assertTrue(checks["stale_drops_total"]["passed"])
        self.assertEqual(checks["late_video_drops_total"]["value"], 5)
        self.assertFalse(checks["late_video_drops_total"]["applicable"])


class VoiceTestHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "voice-tests.json"

    def tearDown(self):
        self.tempdir.cleanup()

    def test_run_is_persisted_then_completed_by_turn_id(self):
        history = VoiceTestHistory(self.path)
        started = history.begin(
            turn_id="turn-1",
            prompt="請自我介紹",
            session_id=123456,
            environment={"avatar": "musetalk"},
        )

        self.assertEqual(started["status"], "running")
        self.assertNotIn("pipeline_mode", started)
        completed = history.complete(
            {
                "turn_id": "turn-1",
                "terminal_reason": "completed",
                "assistant_response": "你好，我是 Nova Avatar。",
                "metrics": passing_metrics(),
            }
        )

        self.assertTrue(completed["passed"])
        self.assertEqual(completed["status"], "passed")
        self.assertEqual(completed["assistant_response"], "你好，我是 Nova Avatar。")
        reloaded = VoiceTestHistory(self.path).list()
        self.assertEqual(reloaded[0]["prompt"], "請自我介紹")
        self.assertEqual(reloaded[0]["metrics"]["first_audio_seconds"], 1.4)

    def test_normal_conversation_metrics_are_not_persisted(self):
        history = VoiceTestHistory(self.path)
        self.assertIsNone(
            history.complete(
                {
                    "turn_id": "not-a-test",
                    "terminal_reason": "completed",
                    "assistant_response": "private conversation",
                    "metrics": passing_metrics(),
                }
            )
        )
        self.assertEqual(history.list(), [])

    def test_running_record_becomes_interrupted_after_restart(self):
        self.path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "results": [
                        {
                            "id": "record-1",
                            "turn_id": "turn-1",
                            "status": "running",
                            "passed": None,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        record = VoiceTestHistory(self.path).list()[0]

        self.assertEqual(record["status"], "interrupted")
        self.assertEqual(record["terminal_reason"], "server_restarted")
        self.assertFalse(record["passed"])

    def test_completed_history_is_reclassified_when_metric_schema_changes(self):
        metrics = passing_metrics()
        metrics["stale_drops"] = {"webrtc_video:late_video": 2}
        self.path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "results": [
                        {
                            "id": "record-1",
                            "turn_id": "turn-1",
                            "status": "failed",
                            "passed": False,
                            "terminal_reason": "completed",
                            "assistant_response": "回答",
                            "metrics": metrics,
                            "checks": {},
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        record = VoiceTestHistory(self.path).list()[0]

        self.assertEqual(record["status"], "passed")
        self.assertTrue(record["checks"]["stale_drops_total"]["passed"])

    def test_clear_returns_removed_count(self):
        history = VoiceTestHistory(self.path)
        history.begin(
            turn_id="turn-1",
            prompt="測試",
            session_id=1,
            environment={},
        )

        self.assertEqual(history.clear(), 1)
        self.assertEqual(history.list(), [])

    def test_running_state_is_exposed_for_safe_clear_guard(self):
        history = VoiceTestHistory(self.path)
        history.begin(
            turn_id="turn-1",
            prompt="測試",
            session_id=1,
            environment={},
        )
        self.assertTrue(history.has_running)

        history.complete(
            {
                "turn_id": "turn-1",
                "terminal_reason": "completed",
                "assistant_response": "回答",
                "metrics": passing_metrics(),
            }
        )
        self.assertFalse(history.has_running)


class _FakeVoiceSession:
    event_sink_ready = True

    async def start_text_turn(self, prompt, *, interrupt):
        self.prompt = prompt
        self.interrupt = interrupt
        return {
            "turn_id": "turn-route",
            "delivery": "events",
        }


class VoiceTestRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_run_registers_prompt_and_environment_without_interrupting(self):
        previous = (
            state.config,
            state.voice_test_history,
            state.voice_sessions,
            state.avatar_streams,
        )
        tempdir = tempfile.TemporaryDirectory()
        voice_session = _FakeVoiceSession()
        state.config = SimpleNamespace(
            model=SimpleNamespace(type="musetalk", avatar_id="avatar1"),
            llm=SimpleNamespace(provider="llamacpp", model="nova.gguf"),
            asr=SimpleNamespace(type="whisper"),
            tts=SimpleNamespace(type="edgetts"),
        )
        state.voice_test_history = VoiceTestHistory(
            Path(tempdir.name) / "history.json"
        )
        state.voice_sessions = {123456: voice_session}
        state.avatar_streams = {123456: object()}
        app = web.Application()
        app.router.add_post("/api/voice-tests/run", run_voice_test)
        client = TestClient(TestServer(app))

        try:
            await client.start_server()
            response = await client.post(
                "/api/voice-tests/run",
                json={
                    "sessionid": 123456,
                    "prompt": "請完整回答",
                    "label": "路由測試",
                },
            )
            payload = await response.json()

            self.assertEqual(response.status, 202)
            self.assertEqual(payload["turn_id"], "turn-route")
            self.assertEqual(payload["record"]["prompt"], "請完整回答")
            self.assertEqual(payload["record"]["environment"]["avatar"], "musetalk")
            self.assertEqual(payload["record"]["environment"]["llm"], "llamacpp")
            self.assertNotIn("reply_mode", payload["record"]["environment"])
            self.assertFalse(voice_session.interrupt)
        finally:
            await client.close()
            tempdir.cleanup()
            (
                state.config,
                state.voice_test_history,
                state.voice_sessions,
                state.avatar_streams,
            ) = previous

    async def test_run_rejects_non_dict_json_and_wrong_client_id(self):
        previous = (
            state.config,
            state.voice_test_history,
            state.voice_sessions,
            state.avatar_streams,
        )
        previous_clients = dict(state.session_clients)
        previous_roles = dict(state.session_roles)
        tempdir = tempfile.TemporaryDirectory()
        state.config = SimpleNamespace(
            model=SimpleNamespace(type="musetalk", avatar_id="avatar1"),
            llm=SimpleNamespace(provider="llamacpp", model="nova.gguf"),
            asr=SimpleNamespace(type="whisper"),
            tts=SimpleNamespace(type="edgetts"),
        )
        state.voice_test_history = VoiceTestHistory(
            Path(tempdir.name) / "history.json"
        )
        state.voice_sessions = {777: _FakeVoiceSession()}
        state.avatar_streams = {777: object()}
        state.session_clients[777] = "owner-client-id"
        state.session_roles[777] = "console"
        app = web.Application()
        app.router.add_post("/api/voice-tests/run", run_voice_test)
        client = TestClient(TestServer(app))

        try:
            await client.start_server()
            bad_json_resp = await client.post("/api/voice-tests/run", json=["not", "a", "dict"])
            self.assertEqual(bad_json_resp.status, 400)

            forbidden_resp = await client.post(
                "/api/voice-tests/run",
                json={"sessionid": 777, "prompt": "hi", "client_id": "wrong-client"},
            )
            self.assertEqual(forbidden_resp.status, 403)
        finally:
            await client.close()
            tempdir.cleanup()
            state.session_clients.clear()
            state.session_clients.update(previous_clients)
            state.session_roles.clear()
            state.session_roles.update(previous_roles)
            (
                state.config,
                state.voice_test_history,
                state.voice_sessions,
                state.avatar_streams,
            ) = previous


def test_history_kept_under_logs_moves_to_data_on_first_use(tmp_path, monkeypatch):
    from src.server import voice_test_history as module

    assert module.DEFAULT_HISTORY_PATH.parent.name == "data"
    legacy = tmp_path / "logs" / "voice-test-history.json"
    legacy.parent.mkdir()
    legacy.write_text(json.dumps({"schema_version": 2, "results": []}), encoding="utf-8")
    target = tmp_path / "data" / "voice-test-history.json"
    monkeypatch.setattr(module, "DEFAULT_HISTORY_PATH", target)
    monkeypatch.setattr(module, "_LEGACY_HISTORY_PATH", legacy)
    monkeypatch.delenv("NOVA_AVATAR_VOICE_TEST_HISTORY", raising=False)

    history = VoiceTestHistory()

    assert history.path == target
    assert target.exists() and not legacy.exists()
