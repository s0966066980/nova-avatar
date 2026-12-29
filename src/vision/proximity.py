# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""YOLO person-proximity state machine and isolated worker orchestrator."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any, Optional

from src.config.locale import (
    DEFAULT_LOCALE,
    PROXIMITY_GREETINGS_BY_LOCALE,
    PROXIMITY_INITIAL_GREETINGS_BY_LOCALE,
    normalize_locale,
)
from src.config.schema import ProximityConfig
from src.utils.logging import logger
from src.utils.paths import get_cache_dir, get_models_dir, get_project_root


def resolve_yolo_python() -> Optional[Path]:
    """Return the Python interpreter for the LibreYOLO proximity worker."""
    env_bin = os.environ.get("NOVA_YOLO_PYTHON", "").strip()
    if env_bin:
        candidate = Path(env_bin).expanduser()
        return candidate if candidate.is_file() else None
    exe = Path(sys.executable)
    return exe if exe.is_file() else None


def resolve_proximity_initial_greeting(config: Any, locale: str | None = None) -> str:
    """Return the first-stage proximity greeting prompting the visitor to pick a language."""
    conv_locale = getattr(getattr(config, "conversation", None), "locale", None)
    resolved = normalize_locale(locale or conv_locale)
    return PROXIMITY_INITIAL_GREETINGS_BY_LOCALE[resolved]


def resolve_proximity_greeting(config: Any, locale: str | None = None) -> str:
    """Return second-stage welcome greeting: custom welcome_text for zh-TW, else localized."""
    conv_locale = getattr(getattr(config, "conversation", None), "locale", None)
    resolved = normalize_locale(locale or conv_locale)
    if resolved == DEFAULT_LOCALE:
        welcome = str(getattr(getattr(config, "stage", None), "welcome_text", "") or "").strip()
        if welcome:
            return welcome
    return PROXIMITY_GREETINGS_BY_LOCALE[resolved]


class ProximityTriggerStateMachine:
    """Hysteresis + dwell + cooldown state machine for person-proximity greeting."""

    def __init__(
        self,
        *,
        trigger_distance_m: float = 0.5,
        leave_distance_m: float = 0.8,
        dwell_seconds: float = 0.8,
        absent_reset_seconds: float = 5.0,
        cooldown_seconds: float = 30.0,
    ) -> None:
        self.trigger_distance_m = float(trigger_distance_m)
        self.leave_distance_m = max(self.trigger_distance_m + 0.05, float(leave_distance_m))
        self.dwell_seconds = max(0.0, float(dwell_seconds))
        self.absent_reset_seconds = max(0.0, float(absent_reset_seconds))
        self.cooldown_seconds = max(0.0, float(cooldown_seconds))
        self.engaged = False
        self._enter_since: float | None = None
        self._absent_since: float | None = None
        self.last_trigger_at: float | None = None

    def configure(self, cfg: ProximityConfig) -> None:
        self.trigger_distance_m = float(getattr(cfg, "trigger_distance_m", 0.5))
        self.leave_distance_m = max(
            self.trigger_distance_m + 0.05,
            float(getattr(cfg, "leave_distance_m", self.trigger_distance_m + 0.3)),
        )
        self.dwell_seconds = max(0.0, float(getattr(cfg, "dwell_seconds", 0.8)))
        self.absent_reset_seconds = max(0.0, float(getattr(cfg, "absent_reset_seconds", 5.0)))
        self.cooldown_seconds = max(0.0, float(getattr(cfg, "cooldown_seconds", 30.0)))

    def reset(self) -> None:
        self.engaged = False
        self._enter_since = None
        self._absent_since = None

    def update(self, nearest_distance_m: float | None, now: float) -> bool:
        """Feed one distance reading (meters or None) and return True iff greeting should fire."""
        if self.engaged:
            if nearest_distance_m is not None:
                self._absent_since = None
                if nearest_distance_m > self.leave_distance_m:
                    self.engaged = False
                    self._enter_since = None
            else:
                if self._absent_since is None:
                    self._absent_since = now
                if (now - self._absent_since) >= self.absent_reset_seconds:
                    self.engaged = False
                    self._enter_since = None
                    self._absent_since = None
            return False

        self._absent_since = None
        if nearest_distance_m is None or nearest_distance_m > self.trigger_distance_m:
            self._enter_since = None
            return False

        if self._enter_since is None:
            self._enter_since = now
        if (now - self._enter_since) < self.dwell_seconds:
            return False
        if (
            self.last_trigger_at is not None
            and (now - self.last_trigger_at) < self.cooldown_seconds
        ):
            return False

        self.engaged = True
        self.last_trigger_at = now
        self._enter_since = None
        return True


class ProximityService:
    """Manages the optional YOLO proximity worker and schedules stage greetings."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._reader_thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._config: Any = None
        self._launch_signature: tuple | None = None
        self._state_machine = ProximityTriggerStateMachine()

        self._enabled = False
        self._state = "disabled"
        self._error = ""
        self._nearest_distance_m: float | None = None
        self._person_count = 0
        preview_dir = get_cache_dir() / "proximity"
        preview_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(preview_dir, 0o700)
        except OSError:
            pass
        self._preview_path = preview_dir / "preview.jpg"

    def read_preview_jpeg(self) -> bytes | None:
        """Return latest annotated YOLO preview JPEG bytes if worker is running."""
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            preview_path = self._preview_path
        if not running or not preview_path.is_file():
            return None
        try:
            return preview_path.read_bytes()
        except OSError:
            return None

    def status(self) -> dict[str, Any]:
        worker_py = resolve_yolo_python()
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            return {
                "enabled": self._enabled,
                "available": worker_py is not None,
                "running": running,
                "state": self._state,
                "error": self._error,
                "nearest_distance_m": self._nearest_distance_m,
                "person_count": self._person_count,
                "last_trigger_at": self._state_machine.last_trigger_at,
                "worker_python": str(worker_py) if worker_py else "",
            }

    def _find_idle_stage_session(self):
        from src.server.state import state as server_state

        for session in list(server_state.voice_sessions.values()):
            if getattr(session, "_presenter", "") != "stage":
                continue
            if getattr(session, "_closed", False):
                continue
            if hasattr(session, "_event_sink") and getattr(session, "_event_sink") is None:
                continue
            if (
                getattr(session, "_turn_id", None) is not None
                or getattr(session, "_turn_task", None) is not None
                or getattr(session, "_output_active", False)
                or getattr(session, "_settings_switching", False)
            ):
                return None
            return session
        return None

    def on_stage_connected(self) -> None:
        """Reset proximity trigger state when a stage DataChannel becomes ready."""
        with self._lock:
            self._state_machine.reset()
            self._state_machine.last_trigger_at = None
            logger.info("[Proximity] Stage connected; proximity trigger state reset")

    async def _trigger_stage_greeting(self) -> None:
        session = self._find_idle_stage_session()
        if session is None:
            logger.info("[Proximity] Skipped stage greeting: no idle connected stage session")
            return
        conv = getattr(session, "_conversation", None)
        locale = conv.get("locale") if isinstance(conv, dict) else None
        resolved = normalize_locale(locale)
        greeting = resolve_proximity_initial_greeting(self._config, resolved)
        if not greeting:
            return
        if hasattr(session, "_emit"):
            try:
                session._emit("proximity_greet", locale=resolved, text=greeting)
            except Exception as exc:
                logger.debug("[Proximity] Failed to emit proximity_greet: %s", exc)
        try:
            await session.start_read_aloud_turn(greeting, interrupt=False)
            logger.info("[Proximity] Triggered stage greeting (locale=%s)", resolved)
        except Exception as exc:
            logger.info("[Proximity] Skipped stage greeting: %s", exc)

    def _schedule_greeting(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed() or not loop.is_running():
            return
        asyncio.run_coroutine_threadsafe(self._trigger_stage_greeting(), loop)

    def handle_reading(self, nearest_distance_m: float | None, person_count: int = 0, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            self._nearest_distance_m = nearest_distance_m
            self._person_count = max(0, int(person_count))
            if self._loop is not None and self._find_idle_stage_session() is None:
                self._state_machine._enter_since = None
                return False
            should_greet = self._state_machine.update(nearest_distance_m, ts)
        if should_greet:
            self._schedule_greeting()
        return should_greet

    def _reader_loop(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                msg_type = msg.get("type")
                if msg_type == "status":
                    with self._lock:
                        self._state = str(msg.get("state") or "ready")
                        self._error = str(msg.get("error") or "")
                elif msg_type == "reading":
                    dist = msg.get("nearest_distance_m")
                    dist_val = float(dist) if dist is not None else None
                    count = int(msg.get("person_count") or 0)
                    self.handle_reading(dist_val, count)
        except Exception as exc:
            with self._lock:
                if self._proc is proc:
                    self._state = "error"
                    self._error = str(exc)
        finally:
            with self._lock:
                if self._proc is proc:
                    rc = proc.poll()
                    if self._enabled and self._state not in {"error", "disabled"} and rc not in (None, 0):
                        self._state = "error"
                        self._error = self._error or f"YOLO worker exited (code={rc})"

    def _stop_unlocked(self) -> None:
        proc = self._proc
        self._proc = None
        self._launch_signature = None
        self._nearest_distance_m = None
        self._person_count = 0
        self._state_machine.reset()
        try:
            self._preview_path.unlink(missing_ok=True)
        except OSError:
            pass
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
        finally:
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except Exception:
                    pass

    def stop(self) -> None:
        with self._lock:
            self._enabled = False
            self._state = "disabled"
            self._error = ""
            self._stop_unlocked()

    def apply_config(self, config: Any, loop: asyncio.AbstractEventLoop | None = None) -> None:
        with self._lock:
            self._config = config
            if loop is not None:
                self._loop = loop
            prox = getattr(config, "proximity", None) or ProximityConfig()
            self._state_machine.configure(prox)
            self._enabled = bool(getattr(prox, "enabled", False))
            if not self._enabled:
                self._state = "disabled"
                self._error = ""
                self._stop_unlocked()
                return

            worker_py = resolve_yolo_python()
            if worker_py is None:
                self._stop_unlocked()
                self._state = "unavailable"
                self._error = "找不到可用的 Python 執行環境"
                logger.warning("[Proximity] %s", self._error)
                return

            worker_script = get_project_root() / "scripts" / "workers" / "yolo_proximity_worker.py"
            if not worker_script.is_file():
                self._stop_unlocked()
                self._state = "error"
                self._error = f"找不到 worker 腳本：{worker_script}"
                return

            signature = (
                str(worker_py),
                str(prox.camera_source),
                str(prox.seg_model),
                str(prox.depth_model),
                float(prox.confidence),
                float(prox.poll_fps),
                float(prox.trigger_distance_m),
            )
            if self._proc is not None and self._proc.poll() is None and self._launch_signature == signature:
                return

            self._stop_unlocked()
            env = os.environ.copy()
            root_str = str(get_project_root())
            existing_pp = env.get("PYTHONPATH", "").strip()
            env["PYTHONPATH"] = f"{root_str}{os.pathsep}{existing_pp}" if existing_pp else root_str
            yolo_models = get_models_dir() / "yolo"
            if yolo_models.is_dir():
                env.setdefault("NOVA_YOLO_MODELS_DIR", str(yolo_models))
            self._proc = subprocess.Popen(
                [
                    str(worker_py),
                    str(worker_script),
                    "--camera", str(prox.camera_source),
                    "--seg-model", str(prox.seg_model),
                    "--depth-model", str(prox.depth_model),
                    "--conf", str(prox.confidence),
                    "--fps", str(prox.poll_fps),
                    "--preview-path", str(self._preview_path),
                    "--trigger-distance", str(prox.trigger_distance_m),
                ],
                stdout=subprocess.PIPE,
                stderr=None,
                text=True,
                bufsize=1,
                env=env,
            )
            self._launch_signature = signature
            self._state = "starting"
            self._error = ""
            self._reader_thread = threading.Thread(
                target=self._reader_loop,
                args=(self._proc,),
                name="yolo-proximity-reader",
                daemon=True,
            )
            self._reader_thread.start()


proximity_service = ProximityService()
