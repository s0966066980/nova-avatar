# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""後臺製作數字人角色的任務佇列。"""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from src.avatars.builder import BuildError, build_character, suggest_avatar_id, uploads_dir
from src.avatars.catalog import IMPORTABLE_ENGINES, is_safe_avatar_id
from src.avatars.face_detectors import S3FD, list_face_detectors
from src.server.runtime_settings import SettingsError
from src.utils.logging import logger

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv"}


@dataclass
class ImportJob:
    id: str
    engine: str
    avatar_id: str
    status: str = "queued"
    progress: int = 0
    message: str = "排隊中"
    error: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "engine": self.engine,
            "avatar_id": self.avatar_id,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "error": self.error,
            "created_at": self.created_at,
        }


_JOBS: Dict[str, ImportJob] = {}
_WORKER_LOCK = threading.Lock()


def _cleanup_upload_path(video_path: Optional[Path], *, root: Optional[Path] = None) -> None:
    if video_path is None:
        return
    try:
        if video_path.exists():
            video_path.unlink()
        parent = video_path.parent
        expected_root = root if root is not None else uploads_dir()
        if parent.is_dir() and parent.parent == expected_root and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass


def import_in_progress() -> bool:
    return _WORKER_LOCK.locked()


def get_job(job_id: str) -> Optional[ImportJob]:
    return _JOBS.get(job_id)


def start_import_job(
    *,
    engine: str,
    video_path: Path,
    original_name: str,
    avatar_id: str = "",
    overwrite: bool = False,
    session_count: int = 0,
    quality: Optional[Dict[str, Any]] = None,
    green_screen: bool = False,
    face_detector: str = S3FD,
) -> ImportJob:
    engine = (engine or "").strip().lower()
    if engine not in IMPORTABLE_ENGINES:
        raise SettingsError("目前僅支援使用 MuseTalk 從影片製作角色")
    detector = next((item for item in list_face_detectors() if item["id"] == face_detector), None)
    if detector is None:
        raise SettingsError("不支援的臉部偵測器", status=400)
    if not detector["available"]:
        raise SettingsError(detector["reason"], status=400)
    if session_count > 0:
        raise SettingsError(
            "製作角色會佔用 GPU，請先斷開當前連線",
            status=409,
            extra={"need_disconnect": True},
        )

    chosen_id = (avatar_id or "").strip()
    if not chosen_id:
        chosen_id = suggest_avatar_id(engine, original_name)
    if not is_safe_avatar_id(chosen_id):
        raise SettingsError("角色名稱只能使用字母、數字、下劃線和短橫線")

    if not _WORKER_LOCK.acquire(blocking=False):
        raise SettingsError("已有角色正在製作，請稍後再試", status=409)

    job = ImportJob(id=uuid.uuid4().hex[:12], engine=engine, avatar_id=chosen_id)
    _JOBS[job.id] = job
    thread = threading.Thread(
        target=_run_job,
        args=(job, video_path, overwrite, quality, green_screen, face_detector),
        daemon=True,
        name=f"avatar-import-{job.id}",
    )
    try:
        thread.start()
    except Exception:
        _JOBS.pop(job.id, None)
        _WORKER_LOCK.release()
        _cleanup_upload_path(video_path)
        raise
    return job


def _run_job(
    job: ImportJob,
    video_path: Path,
    overwrite: bool,
    quality: Optional[Dict[str, Any]] = None,
    green_screen: bool = False,
    face_detector: str = S3FD,
) -> None:
    def progress(percent: int, message: str) -> None:
        job.progress = max(0, min(100, int(percent)))
        job.message = message
        job.status = "running"

    job.status = "running"
    job.message = "開始製作"
    try:
        build_character(
            job.engine,
            video_path,
            job.avatar_id,
            overwrite=overwrite,
            progress=progress,
            quality=quality,
            green_screen=green_screen,
            face_detector=face_detector,
        )
        job.status = "done"
        job.progress = 100
        job.message = "角色製作完成"
    except BuildError as exc:
        job.status = "failed"
        job.error = str(exc)
        job.message = str(exc)
        logger.warning(f"製作角色失敗: {exc}")
    except Exception as exc:
        job.status = "failed"
        job.error = f"製作角色失敗: {exc}"
        job.message = job.error
        logger.exception("製作角色失敗")
    finally:
        _WORKER_LOCK.release()
        _cleanup_upload_path(video_path)
