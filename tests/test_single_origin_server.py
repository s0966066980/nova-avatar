# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Tests for single-origin :8010 serving and remote UI backend guards."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from src.knowledge.schemas import KnowledgeStatus
from src.server.routes.knowledge import get_knowledge_settings
from src.server.routes.settings import get_speech_settings, pick_speech_path
from src.server.server import create_app
from src.server.state import state


class SingleOriginStaticTests(unittest.IsolatedAsyncioTestCase):
    async def test_root_and_stage_serve_html_even_from_external_cwd(self):
        original_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp_dir:
            os.chdir(tmp_dir)
            try:
                app = create_app()
                client = TestClient(TestServer(app))
                await client.start_server()
                try:
                    root_resp = await client.get("/")
                    self.assertEqual(root_resp.status, 200)
                    self.assertIn("text/html", root_resp.content_type)
                    root_body = await root_resp.text()
                    self.assertIn("<html", root_body.lower())

                    stage_resp = await client.get("/stage.html")
                    self.assertEqual(stage_resp.status, 200)
                    self.assertIn("text/html", stage_resp.content_type)
                    stage_body = await stage_resp.text()
                    self.assertIn("stage", stage_body.lower())

                    assets_dir = Path(__file__).resolve().parent.parent / "web" / "dist" / "assets"
                    if assets_dir.is_dir():
                        js_assets = sorted(assets_dir.glob("console-*.js"))
                        if js_assets:
                            asset_resp = await client.get(
                                f"/assets/{js_assets[0].name}",
                                headers={"Accept-Encoding": "gzip"},
                                auto_decompress=False,
                            )
                            self.assertEqual(asset_resp.status, 200)
                            self.assertEqual(asset_resp.headers.get("Content-Encoding"), "gzip")
                            self.assertIn("immutable", asset_resp.headers.get("Cache-Control", ""))
                finally:
                    await client.close()
            finally:
                os.chdir(original_cwd)


class RemoteSpeechPathPickerTests(unittest.IsolatedAsyncioTestCase):
    async def test_pick_speech_path_rejects_non_loopback_client_without_tkinter(self):
        async def _json():
            return {"kind": "file"}

        request = SimpleNamespace(
            remote="192.168.1.50",
            headers={"Host": "192.168.1.10:8010"},
            json=_json,
        )
        with patch.dict(sys.modules, {"tkinter": None}):
            response = await pick_speech_path(request)
        self.assertEqual(response.status, 403)
        payload = json.loads(response.text)
        self.assertEqual(payload["code"], -1)
        self.assertEqual(payload["reason"], "remote_client")
        self.assertIn("路徑", payload["msg"])

    async def test_pick_speech_path_rejects_forwarded_non_loopback_client(self):
        async def _json():
            return {"kind": "directory"}

        request = SimpleNamespace(
            remote="127.0.0.1",
            headers={"X-Forwarded-For": "100.64.0.12, 127.0.0.1"},
            json=_json,
        )
        with patch.dict(sys.modules, {"tkinter": None}):
            response = await pick_speech_path(request)
        self.assertEqual(response.status, 403)
        payload = json.loads(response.text)
        self.assertEqual(payload["reason"], "remote_client")

    async def test_pick_speech_path_rejects_headless_linux_without_display(self):
        async def _json():
            return {"kind": "directory"}

        request = SimpleNamespace(
            remote="127.0.0.1",
            headers={"Host": "127.0.0.1:8010"},
            json=_json,
        )
        with patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}, clear=False), patch.object(
            sys, "platform", "linux"
        ), patch.dict(sys.modules, {"tkinter": None}):
            response = await pick_speech_path(request)
        self.assertEqual(response.status, 400)
        payload = json.loads(response.text)
        self.assertEqual(payload["code"], -1)
        self.assertEqual(payload["reason"], "headless")
        self.assertIn("路徑", payload["msg"])

    async def test_get_speech_settings_reports_picker_availability(self):
        previous_config = state.config
        state.config = SimpleNamespace(
            asr=SimpleNamespace(type="whisper", model_size="base", language="zh", device="auto"),
            tts=SimpleNamespace(type="edgetts", mode="auto", ref_file="zh-TW-HsiaoChenNeural", ref_text="", tts_server="", model="", language="zh", speaker="Vivian", instruct="", device="auto", voice_zh_tw="zh-TW-HsiaoChenNeural", voice_en_us="en-US-JennyNeural"),
        )
        try:
            with patch("src.server.routes.settings.speech_snapshot", return_value={"stt": {}, "tts": {}}):
                remote_req = SimpleNamespace(remote="192.168.1.50", headers={})
                with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=False):
                    remote_resp = await get_speech_settings(remote_req)
                self.assertFalse(json.loads(remote_resp.text)["data"]["local_path_picker_available"])

                local_req = SimpleNamespace(remote="127.0.0.1", headers={})
                with patch.dict(os.environ, {"DISPLAY": ""}, clear=False), patch.object(sys, "platform", "linux"):
                    headless_resp = await get_speech_settings(local_req)
                self.assertFalse(json.loads(headless_resp.text)["data"]["local_path_picker_available"])

                with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=False), patch.object(sys, "platform", "linux"):
                    local_resp = await get_speech_settings(local_req)
                self.assertTrue(json.loads(local_resp.text)["data"]["local_path_picker_available"])
        finally:
            state.config = previous_config


class SingleOriginKnowledgeSettingsTests(unittest.IsolatedAsyncioTestCase):
    async def test_knowledge_settings_serves_single_origin_without_external_management_url(self):
        fake_service = SimpleNamespace(
            status=lambda: KnowledgeStatus(
                configured=True,
                ready=True,
                embedding_model="bge-m3",
                embedding_dim=1024,
                embedding_url="http://127.0.0.1:11437/v1",
                storage_path="data/knowledge",
            )
        )
        snapshot = {
            "enabled": False,
            "dataset_ids": [],
            "document_ids": [],
            "strict_grounding": True,
            "refusal_message": "找不到相關資料。",
        }
        with patch("src.server.routes.knowledge.get_knowledge_service", return_value=fake_service), patch(
            "src.server.routes.knowledge.avatar_settings", return_value=snapshot
        ):
            remote_req = SimpleNamespace(query={"avatar_id": "alpha"}, remote="192.168.1.50", headers={})
            remote_resp = await get_knowledge_settings(remote_req)
            remote_data = json.loads(remote_resp.text)["data"]
            self.assertNotIn("management_url", remote_data)
            self.assertTrue(remote_data["configured"])
            self.assertTrue(remote_data["strict_grounding"])

            local_req = SimpleNamespace(query={"avatar_id": "alpha"}, remote="127.0.0.1", headers={})
            local_resp = await get_knowledge_settings(local_req)
            local_data = json.loads(local_resp.text)["data"]
            self.assertNotIn("management_url", local_data)
            self.assertEqual(local_data["embedding_model"], "bge-m3")


class CorsAndLoopbackHardeningTests(unittest.IsolatedAsyncioTestCase):
    async def test_cors_rejects_external_origin_with_credentials_and_allows_local_dev(self):
        app = create_app()
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            evil_resp = await client.get(
                "/health",
                headers={"Origin": "https://evil.example"},
            )
            self.assertNotEqual(evil_resp.headers.get("Access-Control-Allow-Origin"), "https://evil.example")
            self.assertNotEqual(evil_resp.headers.get("Access-Control-Allow-Origin"), "*")
            self.assertNotEqual(evil_resp.headers.get("Access-Control-Allow-Credentials"), "true")

            local_resp = await client.get(
                "/health",
                headers={"Origin": "http://localhost:3000"},
            )
            self.assertEqual(local_resp.headers.get("Access-Control-Allow-Origin"), "http://localhost:3000")
            self.assertEqual(local_resp.headers.get("Access-Control-Allow-Credentials"), "true")
        finally:
            await client.close()

    def test_allowed_cors_origins_uses_configured_listenport_without_hardcoded_8010(self):
        from src.server.server import _allowed_cors_origins

        prev_config = state.config
        try:
            state.config = SimpleNamespace(app=SimpleNamespace(listenport=9090))
            origins = set(_allowed_cors_origins().keys())
            self.assertIn("http://localhost:9090", origins)
            self.assertIn("http://127.0.0.1:9090", origins)
            self.assertNotIn("http://localhost:8010", origins)
            self.assertNotIn("http://127.0.0.1:8010", origins)

            state.config = None
            default_origins = set(_allowed_cors_origins().keys())
            self.assertIn("http://localhost:8010", default_origins)
            self.assertIn("http://127.0.0.1:8010", default_origins)
        finally:
            state.config = prev_config

    def test_is_loopback_request_fails_closed_and_checks_all_xff_hops(self):
        from src.server.request_origin import is_loopback_request

        self.assertFalse(is_loopback_request(SimpleNamespace(remote=None, headers={})))
        self.assertFalse(
            is_loopback_request(
                SimpleNamespace(
                    remote="127.0.0.1",
                    headers={"X-Forwarded-For": "127.0.0.1, 203.0.113.5"},
                )
            )
        )
        self.assertFalse(
            is_loopback_request(
                SimpleNamespace(
                    remote="127.0.0.1",
                    headers={"X-Forwarded-For": "203.0.113.5, 127.0.0.1"},
                )
            )
        )
        self.assertTrue(
            is_loopback_request(
                SimpleNamespace(
                    remote="127.0.0.1",
                    headers={"X-Forwarded-For": "127.0.0.1, ::1"},
                )
            )
        )
        self.assertTrue(
            is_loopback_request(SimpleNamespace(remote="127.0.0.1", headers={}))
        )


def test_app_defines_melotts_background_prewarm_only_once():
    import ast

    app_py = Path(__file__).resolve().parent.parent / "src" / "server" / "app.py"
    tree = ast.parse(app_py.read_text(encoding="utf-8"))
    defs = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_start_melotts_background_locales_prewarm"
    ]
    assert len(defs) == 1


class VideoRouteHardeningTests(unittest.IsolatedAsyncioTestCase):
    async def test_record_unknown_type_returns_400(self):
        from aiohttp import web
        from src.server.routes import video as video_routes

        previous_streams = dict(state.avatar_streams)
        state.avatar_streams[42] = SimpleNamespace(recording=False, width=450, height=450)
        app = web.Application()
        app.router.add_post("/record", video_routes.record)
        client = TestClient(TestServer(app))
        try:
            await client.start_server()
            resp = await client.post("/record", json={"sessionid": 42, "type": "bogus"})
            self.assertEqual(resp.status, 400)
            body = await resp.json()
            self.assertEqual(body["code"], -1)
        finally:
            await client.close()
            state.avatar_streams.clear()
            state.avatar_streams.update(previous_streams)

    async def test_download_record_rejects_traversal_symlinks_dirs_and_control_chars(self):
        from aiohttp import web
        from src.server.routes import video as video_routes

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            records_dir = tmp_path / "records"
            records_dir.mkdir()
            good_file = records_dir / "clip.mp4"
            good_file.write_bytes(b"mp4-data")
            subdir = records_dir / "folder"
            subdir.mkdir()
            outside = tmp_path / "secret.txt"
            outside.write_text("top-secret", encoding="utf-8")
            symlink = records_dir / "link.mp4"
            symlink.symlink_to(outside)

            app = web.Application()
            app.router.add_get("/download/{filename}", video_routes.download_record)
            client = TestClient(TestServer(app))
            with patch("src.server.routes.video.get_data_dir", return_value=tmp_path):
                try:
                    await client.start_server()
                    self.assertEqual((await client.get("/download/link.mp4")).status, 400)
                    self.assertEqual((await client.get("/download/folder")).status, 404)
                    self.assertEqual((await client.get("/download/..%2Fsecret.txt")).status, 400)
                    self.assertEqual((await client.get('/download/bad"name.mp4')).status, 400)
                    self.assertEqual((await client.get("/download/bad%0d%0aname.mp4")).status, 400)

                    ok_resp = await client.get("/download/clip.mp4")
                    self.assertEqual(ok_resp.status, 200)
                    self.assertEqual(await ok_resp.read(), b"mp4-data")
                finally:
                    await client.close()

    async def test_recording_uses_data_dir_offloads_stop_and_rejects_non_dict_json(self):
        import os
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        from src.avatars.base import BaseAvatar
        from src.server.routes import chat as chat_routes, video as video_routes
        from src.server.state import state

        with tempfile.TemporaryDirectory() as tmpdir:
            custom_data = Path(tmpdir) / "custom_data"
            other_cwd = Path(tmpdir) / "other_cwd"
            other_cwd.mkdir()
            prev_cwd = os.getcwd()
            avatar = BaseAvatar.__new__(BaseAvatar)
            avatar.config = SimpleNamespace(sessionid=55)
            avatar.recording = True
            avatar.width = 4
            avatar.height = 4
            avatar.current_record_file = None
            avatar._record_lock = __import__("threading").RLock()
            video_pipe = MagicMock()
            audio_pipe = MagicMock()
            avatar._record_video_pipe = video_pipe
            avatar._record_audio_pipe = audio_pipe

            def fake_mux(cmd, **_kw):
                Path(cmd[-1]).write_bytes(b"muxed-mp4")
                return SimpleNamespace(returncode=0)

            old_streams = dict(state.avatar_streams)
            state.avatar_streams[55] = avatar
            try:
                os.chdir(other_cwd)
                with (
                    patch("src.utils.paths.get_data_dir", return_value=custom_data),
                    patch("src.server.routes.video.get_data_dir", return_value=custom_data),
                    patch("src.avatars.base.subprocess.run", side_effect=fake_mux),
                ):
                    app = web.Application()
                    app.router.add_post("/record", video_routes.record)
                    app.router.add_get("/download/{filename}", video_routes.download_record)
                    app.router.add_post("/human", chat_routes.human)
                    app.router.add_post("/interrupt_talk", chat_routes.interrupt_talk)
                    app.router.add_post("/clear_history", chat_routes.clear_history)
                    client = TestClient(TestServer(app))
                    try:
                        await client.start_server()
                        for route in ("/record", "/human", "/interrupt_talk", "/clear_history"):
                            bad = await client.post(route, json=["not", "a", "dict"])
                            self.assertEqual(bad.status, 400, f"{route} should reject non-dict JSON")
                        with patch("src.server.routes.video.asyncio.to_thread", wraps=__import__("asyncio").to_thread) as to_thread:
                            stop_resp = await client.post(
                                "/record", json={"sessionid": 55, "type": "end_record"}
                            )
                            self.assertEqual(stop_resp.status, 200)
                            to_thread.assert_awaited_once()
                            payload = await stop_resp.json()
                            dl = await client.get(f"/download/{payload['filename']}")
                            self.assertEqual(dl.status, 200)
                            self.assertEqual(await dl.read(), b"muxed-mp4")
                    finally:
                        await client.close()
            finally:
                os.chdir(prev_cwd)
                state.avatar_streams.clear()
                state.avatar_streams.update(old_streams)
