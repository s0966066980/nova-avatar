# Derived from Kedreamix/Linly-Talker-Stream.
# Copyright [Linly-talker-stream@kedreamix].
# Licensed under the Apache License, Version 2.0.
#
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE for details.
# Originally based on LiveTalking (C) 2024 LiveTalking@lipku https://github.com/lipku/LiveTalking (Apache-2.0).

"""Record one session's rendered video and audio into an MP4 through ffmpeg.

Render threads write frames while HTTP handlers start and stop the recording.
ffmpeg gets one process per stream, because raw video and PCM each need its
own stdin; the two files are merged without re-encoding when it stops.
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from threading import RLock
from typing import Iterable, NamedTuple, Optional

import numpy as np

from nova_core.utils.logging import logger

# Finished recordings; /download serves files from here.
RECORDS_DIR = Path("data/records")
VIDEO_FPS = 25
AUDIO_SAMPLE_RATE = 16000
STOP_TIMEOUT_SECONDS = 30.0
MERGE_TIMEOUT_SECONDS = 120.0


async def run_ffmpeg(*arguments: str, timeout: float = MERGE_TIMEOUT_SECONDS) -> int:
    """Run ffmpeg with an argv list (no shell) and wait without blocking the loop."""
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", *arguments,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        return await asyncio.wait_for(process.wait(), timeout)
    except BaseException:
        # Timed out, or the request was cancelled: do not leave ffmpeg running.
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise


def _spawn_encoder(*arguments: str) -> subprocess.Popen:
    return subprocess.Popen(
        ["ffmpeg", "-y", *arguments],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def close_encoders(encoders: Iterable, timeout: float = STOP_TIMEOUT_SECONDS) -> None:
    """End each encoder's input and wait for its file (blocking); kill one that hangs."""
    for encoder in encoders:
        try:
            encoder.stdin.close()
        except (OSError, ValueError) as exc:
            logger.warning("[錄製] 關閉 ffmpeg 輸入失敗: %s", exc)
        try:
            encoder.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            logger.error("[錄製] ffmpeg 未在 %g 秒內結束，強制終止", timeout)
            encoder.kill()
            encoder.wait()


class _Take(NamedTuple):
    """A recording taken out of service: what is left to close and clean up."""

    encoders: tuple
    directory: Path

    @property
    def video(self) -> Path:
        return self.directory / "video.mp4"

    @property
    def audio(self) -> Path:
        return self.directory / "audio.aac"


class SessionRecorder:
    """The recording of one session; at most one runs at a time."""

    def __init__(self, sessionid) -> None:
        self.sessionid = sessionid
        self.recording = False
        self.width = self.height = 0
        self.current_file: Optional[str] = None
        self._lock = RLock()
        self._directory: Optional[Path] = None
        self._encoders: dict[str, subprocess.Popen] = {}

    def start(self) -> None:
        with self._lock:
            if self.recording:
                logger.warning("[錄製] 已經在錄製中，忽略本次呼叫 sessionid=%s", self.sessionid)
                return
            self._directory = Path(tempfile.mkdtemp(prefix=f"nova-record-{self.sessionid}-"))
            self.recording = True
            # ffmpeg needs the frame size; without one, the first frame starts it.
            if self.width and self.height:
                self._start_encoders()
        logger.info("[錄製] 開始 sessionid=%s", self.sessionid)

    def _start_encoders(self) -> None:
        take = _Take((), self._directory)
        self._encoders = {
            "video": _spawn_encoder(
                "-an", "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "bgr24",
                "-s", f"{self.width}x{self.height}", "-r", str(VIDEO_FPS), "-i", "-",
                "-pix_fmt", "yuv420p", "-vcodec", "h264", str(take.video)),
            "audio": _spawn_encoder(
                "-vn", "-f", "s16le", "-ac", "1", "-ar", str(AUDIO_SAMPLE_RATE), "-i", "-",
                "-acodec", "aac", str(take.audio)),
        }

    def write_video(self, image: np.ndarray) -> None:
        if not self.width:
            self.height, self.width = image.shape[:2]
        if self.recording:
            with self._lock:
                if self.recording and not self._encoders:
                    self._start_encoders()
                self._write("video", image)

    def write_audio(self, pcm: np.ndarray) -> None:
        if self.recording:
            with self._lock:
                self._write("audio", pcm)

    def _write(self, stream: str, data: np.ndarray) -> None:
        encoder = self._encoders.get(stream)
        if not self.recording or encoder is None:
            return
        try:
            # The array's own memory: a 1080p frame is 6 MB, not worth copying.
            encoder.stdin.write(np.ascontiguousarray(data).data)
        except (OSError, ValueError) as exc:
            logger.warning("[錄製] 寫入 ffmpeg 失敗，停止寫入: %s", exc)
            self._encoders[stream] = None
            close_encoders((encoder,))

    def _detach(self) -> Optional[_Take]:
        """Stop accepting frames and hand over what is left to finish."""
        with self._lock:
            directory, self._directory = self._directory, None
            encoders, self._encoders = self._encoders, {}
            self.recording = False
        if directory is None:
            return None
        return _Take(tuple(filter(None, encoders.values())), directory)

    async def stop(self) -> Optional[str]:
        """Finish the recording; the merged file, or ``None`` when nothing was kept."""
        take = await asyncio.to_thread(self._detach)
        if take is None:
            logger.warning("[錄製] 當前未在錄製狀態，忽略停止請求 sessionid=%s", self.sessionid)
            return None
        self.current_file = None
        try:
            await asyncio.to_thread(close_encoders, take.encoders)
            if not (take.video.is_file() and take.audio.is_file()):
                logger.error("[錄製] ffmpeg 未產生暫存檔（可能尚未收到第一幀資料）")
                return None
            self.current_file = await self._merge(take)
            return self.current_file
        finally:
            await asyncio.to_thread(shutil.rmtree, take.directory, ignore_errors=True)

    async def _merge(self, take: _Take) -> Optional[str]:
        output = await asyncio.to_thread(self._reserve_output)
        kept = False
        try:
            # -y replaces only the empty file reserved for this recording.
            code = await run_ffmpeg("-y", "-i", str(take.audio), "-i", str(take.video),
                                    "-c:v", "copy", "-c:a", "copy", str(output))
            kept = code == 0 and output.stat().st_size > 0
        finally:
            if not kept:
                output.unlink(missing_ok=True)
        if not kept:
            logger.error("[錄製] 合併失敗 returncode=%s: %s", code, output)
            return None
        logger.info("[錄製] 完成，輸出檔案: %s", output)
        return str(output)

    def _reserve_output(self) -> Path:
        """An empty file of our own: two recordings may finish in the same second."""
        RECORDS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        with tempfile.NamedTemporaryFile(
            dir=RECORDS_DIR, prefix=f"record_{stamp}_session{self.sessionid}_", suffix=".mp4", delete=False,
        ) as file:
            return Path(file.name)

    async def discard(self) -> None:
        """Drop an unfinished recording (the session is closing)."""
        take = await asyncio.to_thread(self._detach)
        if take is None:
            return
        logger.info("[錄製] 工作階段關閉，捨棄未完成的錄製 sessionid=%s", self.sessionid)
        try:
            await asyncio.to_thread(close_encoders, take.encoders)
        finally:
            await asyncio.to_thread(shutil.rmtree, take.directory, ignore_errors=True)
