# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit and API tests for opt-in YOLO person-proximity auto-greeting."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer
import numpy as np
import pytest
import torch

from src.config import overrides
from src.config.locale import (
    PROXIMITY_GREETINGS_BY_LOCALE,
    PROXIMITY_INITIAL_GREETINGS_BY_LOCALE,
)
from src.config.schema import Config, ProximityConfig
from src.server.server import create_app
from src.server.settings.proximity import validate_proximity_settings
from src.server.state import state
from src.server.voice.events import handle_control
from src.vision.gtr.runtime import (
    postprocess_depth_meters,
    postprocess_seg,
    preprocess_seg_rgb,
    unwrap_state_dict,
)
from src.vision.proximity import (
    ProximityService,
    ProximityTriggerStateMachine,
    resolve_proximity_greeting,
    resolve_proximity_initial_greeting,
    resolve_yolo_python,
)


def test_proximity_state_machine_default_half_meter_dwell_hysteresis_and_cooldown() -> None:
    sm = ProximityTriggerStateMachine(
        trigger_distance_m=0.5,
        leave_distance_m=0.8,
        dwell_seconds=0.8,
        absent_reset_seconds=5.0,
        cooldown_seconds=30.0,
    )

    # Distance > 0.5m never triggers.
    assert sm.update(0.6, 1.0) is False
    assert sm.update(0.55, 2.0) is False

    # Entering <= 0.5m requires continuous dwell >= 0.8s.
    assert sm.update(0.45, 10.0) is False
    assert sm.update(0.42, 10.5) is False
    assert sm.update(0.40, 10.8) is True
    assert sm.engaged is True

    # Re-reading close distance while engaged must not re-trigger.
    assert sm.update(0.35, 11.5) is False

    # Moving to 0.65m (within leave hysteresis <= 0.8m) must keep engaged.
    assert sm.update(0.65, 12.0) is False
    assert sm.engaged is True

    # Moving past leave threshold (> 0.8m) resets engaged, but cooldown (30s) blocks early trigger.
    assert sm.update(0.95, 15.0) is False
    assert sm.engaged is False
    assert sm.update(0.45, 20.0) is False
    assert sm.update(0.45, 25.0) is False

    # Once cooldown (>= 40.8s) has elapsed, re-entry triggers cleanly.
    assert sm.update(0.45, 41.0) is True

    # Absence for >= 5.0s also resets engaged.
    assert sm.update(None, 42.0) is False
    assert sm.engaged is True
    assert sm.update(None, 47.0) is False
    assert sm.engaged is False


def test_resolve_proximity_greeting_prefers_welcome_text_else_locale_default() -> None:
    cfg = Config()
    cfg.stage.welcome_text = "  歡迎來到智慧導覽台  "
    assert resolve_proximity_greeting(cfg, "zh-TW") == "歡迎來到智慧導覽台"
    assert resolve_proximity_greeting(cfg, "en-US") == PROXIMITY_GREETINGS_BY_LOCALE["en-US"]
    assert PROXIMITY_INITIAL_GREETINGS_BY_LOCALE["zh-TW"] == "請選擇使用語言"
    assert resolve_proximity_initial_greeting(cfg, "zh-TW") == "請選擇使用語言"

    cfg.stage.welcome_text = ""
    for locale, expected in PROXIMITY_GREETINGS_BY_LOCALE.items():
        assert resolve_proximity_greeting(cfg, locale) == expected


def test_proximity_service_respects_active_turn_and_graceful_missing_env(tmp_path, monkeypatch) -> None:
    svc = ProximityService()
    cfg = Config()
    cfg.proximity.enabled = True

    monkeypatch.setattr("src.vision.proximity.resolve_yolo_python", lambda: None)
    svc.apply_config(cfg)
    status = svc.status()
    assert status["enabled"] is True
    assert status["available"] is False
    assert status["running"] is False
    assert status["state"] == "unavailable"

    # Active turn must NOT be interrupted by proximity greeting.
    busy_stage = SimpleNamespace(
        _presenter="stage",
        _closed=False,
        _turn_id="active-turn",
        _turn_task=None,
        _output_active=False,
        _settings_switching=False,
        _conversation={"locale": "ja-JP"},
        start_read_aloud_turn=AsyncMock(),
    )
    idle_stage = SimpleNamespace(
        _presenter="stage",
        _closed=False,
        _turn_id=None,
        _turn_task=None,
        _output_active=False,
        _settings_switching=False,
        _conversation={"locale": "ja-JP"},
        _emit=lambda *a, **kw: emitted.append((a, kw)),
        start_read_aloud_turn=AsyncMock(),
    )
    emitted: list[tuple] = []

    monkeypatch.setattr(state, "voice_sessions", {1: busy_stage})
    asyncio.run(svc._trigger_stage_greeting())
    busy_stage.start_read_aloud_turn.assert_not_awaited()

    monkeypatch.setattr(state, "voice_sessions", {2: idle_stage})
    asyncio.run(svc._trigger_stage_greeting())
    assert emitted == [(("proximity_greet",), {"locale": "ja-JP", "text": PROXIMITY_INITIAL_GREETINGS_BY_LOCALE["ja-JP"]})]
    idle_stage.start_read_aloud_turn.assert_awaited_once_with(
        PROXIMITY_INITIAL_GREETINGS_BY_LOCALE["ja-JP"],
        interrupt=False,
    )


def test_handle_reading_waits_for_connected_stage_and_resets_on_connect(monkeypatch) -> None:
    svc = ProximityService()
    svc._loop = SimpleNamespace(is_closed=lambda: False, is_running=lambda: True)
    svc._state_machine.dwell_seconds = 0.0

    # No stage connected yet: must NOT consume engaged or last_trigger_at.
    monkeypatch.setattr(state, "voice_sessions", {})
    assert svc.handle_reading(0.4, 1, now=10.0) is False
    assert svc._state_machine.engaged is False
    assert svc._state_machine.last_trigger_at is None

    # Disconnected stage (_event_sink=None) also must NOT trigger.
    pending_stage = SimpleNamespace(
        _presenter="stage",
        _closed=False,
        _event_sink=None,
        _turn_id=None,
        _turn_task=None,
        _output_active=False,
        _settings_switching=False,
    )
    monkeypatch.setattr(state, "voice_sessions", {1: pending_stage})
    assert svc.handle_reading(0.4, 1, now=11.0) is False
    assert svc._state_machine.engaged is False

    # Connected stage triggers cleanly, and on_stage_connected() resets state.
    connected_stage = SimpleNamespace(
        _presenter="stage",
        _closed=False,
        _event_sink=lambda _msg: None,
        _turn_id=None,
        _turn_task=None,
        _output_active=False,
        _settings_switching=False,
    )
    monkeypatch.setattr(state, "voice_sessions", {2: connected_stage})
    monkeypatch.setattr(svc, "_schedule_greeting", lambda: None)
    assert svc.handle_reading(0.4, 1, now=12.0) is True
    assert svc._state_machine.engaged is True

    svc.on_stage_connected()
    assert svc._state_machine.engaged is False
    assert svc._state_machine.last_trigger_at is None


def test_proximity_locale_select_switches_locale_and_speaks_second_greeting() -> None:
    cfg = Config()
    cfg.stage.welcome_text = "中文客製歡迎詞"
    calls: list[tuple] = []

    async def _apply_ctrl(ctrl, **_kw):
        calls.append(("locale", ctrl["locale"]))
        return True

    async def _speak(text, interrupt=True):
        calls.append(("speak", text, interrupt))

    session = SimpleNamespace(
        config=cfg,
        _apply_conversation_control=_apply_ctrl,
        start_read_aloud_turn=_speak,
    )

    async def _run():
        handle_control(session, '{"type":"proximity_locale_select","locale":"ja-JP"}')
        await asyncio.sleep(0.05)

    asyncio.run(_run())
    assert calls == [
        ("locale", "ja-JP"),
        ("speak", PROXIMITY_GREETINGS_BY_LOCALE["ja-JP"], True),
    ]


def test_proximity_worker_distance_computation_skips_non_person_classes() -> None:
    worker_path = Path(__file__).resolve().parents[1] / "scripts" / "workers" / "yolo_proximity_worker.py"
    spec = importlib.util.spec_from_file_location("yolo_proximity_worker", worker_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    masks = np.zeros((2, 10, 10), dtype=np.float32)
    masks[0, :, :] = 1.0  # class 2 (car) at 0.3m — must be ignored
    masks[1, 2:8, 2:8] = 1.0  # class 0 (person) at 0.48m

    seg_res = SimpleNamespace(
        masks=SimpleNamespace(data=masks),
        boxes=SimpleNamespace(
            cls=np.array([2.0, 0.0], dtype=np.float32),
            conf=np.array([0.95, 0.88], dtype=np.float32),
        ),
    )
    depth_map = np.full((10, 10), 0.30, dtype=np.float32)
    depth_map[2:8, 2:8] = 0.48
    depth_res = SimpleNamespace(depth=SimpleNamespace(data=depth_map))

    count, dist, conf = mod.compute_nearest_person_distance(seg_res, depth_res, (10, 10))
    assert count == 1
    assert dist == pytest.approx(0.48, abs=0.01)
    assert conf == pytest.approx(0.88, abs=0.01)


def test_proximity_settings_validation_persistence_and_routes(tmp_path, monkeypatch) -> None:
    overrides_path = tmp_path / "runtime_overrides.yaml"
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", overrides_path)

    cfg = Config()
    validated = validate_proximity_settings(
        {"enabled": True, "trigger_distance_m": 0.5, "cooldown_seconds": 25},
        cfg.proximity,
    )
    assert validated.enabled is True
    assert validated.trigger_distance_m == 0.5
    assert validated.leave_distance_m == 0.8
    assert validated.cooldown_seconds == 25.0

    with pytest.raises(ValueError, match="離開重設距離必須大於觸發距離"):
        validate_proximity_settings(
            {"trigger_distance_m": 1.0, "leave_distance_m": 0.8},
            cfg.proximity,
        )

    monkeypatch.setattr(state, "config", Config())
    monkeypatch.setattr("src.vision.proximity.resolve_yolo_python", lambda: None)

    async def _exercise():
        app = create_app()
        async with TestClient(TestServer(app)) as client:
            res = await client.get("/api/proximity")
            assert res.status == 200
            body = await res.json()
            assert body["code"] == 0
            assert body["data"]["trigger_distance_m"] == 0.5
            assert body["data"]["enabled"] is False

            put_res = await client.put(
                "/api/proximity",
                json={"enabled": True, "trigger_distance_m": 0.6, "cooldown_seconds": 45},
            )
            assert put_res.status == 200
            put_body = await put_res.json()
            assert put_body["data"]["enabled"] is True
            assert put_body["data"]["trigger_distance_m"] == 0.6
            assert put_body["data"]["leave_distance_m"] == 0.8
            assert put_body["data"]["status"]["state"] == "unavailable"

            preview_res = await client.get("/api/proximity/preview.jpg")
            assert preview_res.status == 404

    asyncio.run(_exercise())
    loaded = overrides.load_runtime_overrides()
    assert loaded["proximity"]["trigger_distance_m"] == 0.6
    assert loaded["proximity"]["cooldown_seconds"] == 45.0


def test_proximity_locale_select_aborts_greeting_on_failed_switch() -> None:
    cfg = Config()
    speak = AsyncMock()
    session = SimpleNamespace(
        config=cfg,
        _apply_conversation_control=AsyncMock(return_value=False),
        start_read_aloud_turn=speak,
    )

    async def _run():
        handle_control(session, '{"type":"proximity_locale_select","locale":"ja-JP"}')
        await asyncio.sleep(0.05)

    asyncio.run(_run())
    speak.assert_not_awaited()


def test_proximity_preserves_leave_distance_and_rejects_bad_camera_source() -> None:
    from src.config.schema import ProximityConfig

    current = ProximityConfig(enabled=False, trigger_distance_m=0.5, leave_distance_m=2.0)
    updated = validate_proximity_settings({"enabled": True}, current)
    assert updated.enabled is True
    assert updated.leave_distance_m == 2.0

    bumped = validate_proximity_settings({"trigger_distance_m": 2.0}, current)
    assert bumped.leave_distance_m == 2.3

    for bad_source in ("--help", "-i", "0\x00evil", "0\nevil", "0\revil"):
        with pytest.raises(ValueError):
            validate_proximity_settings({"camera_source": bad_source}, current)


def test_proximity_worker_preview_rendering_and_service_read(tmp_path) -> None:
    worker_path = Path(__file__).resolve().parents[1] / "scripts" / "workers" / "yolo_proximity_worker.py"
    spec = importlib.util.spec_from_file_location("yolo_proximity_worker_preview", worker_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    detections = [{"distance_m": 0.45, "confidence": 0.91, "bbox": [20, 30, 100, 110]}]
    annotated = mod.render_proximity_preview(frame, detections, trigger_distance_m=0.5, fps=5.2)
    assert annotated.shape == frame.shape
    assert np.any(annotated != frame)

    preview_file = tmp_path / "preview.jpg"
    mod._write_preview_jpeg(str(preview_file), annotated)
    assert preview_file.is_file()
    raw_bytes = preview_file.read_bytes()
    assert raw_bytes.startswith(b"\xff\xd8")

    svc = ProximityService()
    svc._preview_path = preview_file
    assert svc.read_preview_jpeg() is None  # worker not running
    svc._proc = SimpleNamespace(poll=lambda: None)
    assert svc.read_preview_jpeg() == raw_bytes


def test_libreyolo_gtr_runtime_helpers_and_defaults(monkeypatch) -> None:
    monkeypatch.delenv("NOVA_YOLO_PYTHON", raising=False)
    assert resolve_yolo_python() == Path(sys.executable)

    cfg = ProximityConfig()
    assert cfg.seg_model == "LibreGTRs-seg.pt"
    assert cfg.depth_model == "LibreGTRs-depth.pt"

    assert unwrap_state_dict({"ema": {"module": {"w": 1}}}) == {"w": 1}
    assert unwrap_state_dict({"model": {"w": 2}}) == {"w": 2}

    rgb = np.zeros((120, 160, 3), dtype=np.uint8)
    tensor = preprocess_seg_rgb(rgb, input_size=640)
    assert tuple(tensor.shape) == (1, 3, 640, 640)

    # Inverse-depth output of 2.0 corresponds to 0.5 metres.
    inv_depth_tensor = torch.full((1, 32, 32), 2.0, dtype=torch.float32)
    depth_m = postprocess_depth_meters(inv_depth_tensor, original_size=(160, 120))
    assert depth_m.shape == (120, 160)
    assert float(np.median(depth_m)) == pytest.approx(0.5, abs=0.01)

    seg_outputs = {
        "pred_logits": torch.tensor([[[10.0, -10.0], [-10.0, -10.0]]], dtype=torch.float32),
        "pred_boxes": torch.tensor([[[0.5, 0.5, 0.5, 0.5], [0.1, 0.1, 0.1, 0.1]]], dtype=torch.float32),
        "pred_masks": torch.tensor(
            [
                [
                    [[5.0, 5.0], [5.0, 5.0]],
                    [[-5.0, -5.0], [-5.0, -5.0]],
                ]
            ],
            dtype=torch.float32,
        ),
    }
    decoded = postprocess_seg(seg_outputs, conf_thres=0.5, original_size=(160, 120))
    assert list(decoded["classes"]) == [0]
    assert decoded["masks"].shape == (1, 120, 160)
    assert bool(decoded["masks"][0].all()) is True


def test_chunked_gla_matches_recurrent_gla() -> None:
    from src.vision.gtr.attention import _recurrent_gla, chunked_gla, recurrent_gla

    torch.manual_seed(42)
    q = torch.randn(1, 130, 3, 16)
    k = torch.randn(1, 130, 3, 16)
    v = torch.randn(1, 130, 3, 32)
    g = -torch.rand(1, 130, 3, 16) * 0.2

    ref = _recurrent_gla(q, k, v, g)
    fast = chunked_gla(q, k, v, g, chunk_size=64)
    routed = recurrent_gla(q, k, v, g)

    assert float((ref - fast).abs().max()) < 1e-4
    assert float((ref - routed).abs().max()) < 1e-4


def test_gtr_download_timeout_sha256_and_weights_only(tmp_path, monkeypatch) -> None:
    import hashlib
    import io
    from unittest.mock import MagicMock
    from src.vision.gtr import runtime

    payload = b"fake-weights-content"
    good_sha = hashlib.sha256(payload).hexdigest()
    captured_calls: list[tuple[str, float | None]] = []

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    def _fake_urlopen(url, timeout=None):
        captured_calls.append((url, timeout))
        return _FakeResp(payload)

    monkeypatch.setattr(runtime.urllib.request, "urlopen", _fake_urlopen)

    # Matching sha256 downloads atomically with explicit timeout.
    target = runtime.resolve_or_download_weight(
        "LibreGTRs-seg.pt",
        [tmp_path / "ok"],
        expected_sha256=good_sha,
    )
    assert target.read_bytes() == payload
    assert captured_calls[0][1] == 60.0

    # Mismatched sha256 raises ValueError and leaves no file/temp behind.
    bad_dir = tmp_path / "bad"
    with pytest.raises(ValueError, match="SHA-256"):
        runtime.resolve_or_download_weight(
            "LibreGTRs-seg.pt",
            [bad_dir],
            expected_sha256="0" * 64,
        )
    assert not (bad_dir / "LibreGTRs-seg.pt").exists()
    assert list(bad_dir.glob("*.tmp")) == []

    # GTRProximityEngine loads both checkpoints with weights_only=True.
    seg_file = tmp_path / "LibreGTRs-seg.pt"
    depth_file = tmp_path / "LibreGTRs-depth.pt"
    seg_file.write_bytes(b"seg")
    depth_file.write_bytes(b"depth")
    load_kwargs: list[dict] = []

    def _fake_torch_load(path, **kwargs):
        load_kwargs.append(kwargs)
        return {"w": torch.zeros(1)}

    fake_model = MagicMock()
    fake_model.deploy.return_value = fake_model
    fake_model.to.return_value = fake_model
    monkeypatch.setattr(runtime, "LibreGTRModel", lambda **_: fake_model)
    monkeypatch.setattr(runtime, "LibreGTRDepthModel", lambda **_: fake_model)
    monkeypatch.setattr(runtime.torch, "load", _fake_torch_load)

    runtime.GTRProximityEngine(
        seg_model_path=str(seg_file),
        depth_model_path=str(depth_file),
        device="cpu",
    )
    assert len(load_kwargs) == 2
    assert all(kw.get("weights_only") is True for kw in load_kwargs)
