# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The one MagpieTTS child process of the server: when it runs, and requests to it.

The model takes GPU memory, so the process lives only while a role speaks with it
(``keep``) or something is using it (``in_use``). A process that dies fails the
fragment it was speaking and is started again.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Lock, Thread, Timer

import numpy as np

from nova_core.utils.logging import logger
from nova_core.utils.paths import get_models_dir, get_project_root
from nova_tts import magpie_worker as protocol

SETUP_COMMAND = "bash services/tts/scripts/setup-magpie-tts.sh"
# A process that says nothing for this long is hung, and is killed.
LOAD_TIMEOUT_SECONDS = 120.0
REQUEST_TIMEOUT_SECONDS = 30.0

# The revisions NeMo-Speech.cpp v0.4.0 pins; setup-magpie-tts.sh downloads exactly these.
_WEIGHTS = "nvidia/magpie_tts_multilingual_357m/19806879b16d3f2ccf28fb112b1bcd16a3c7923e"
_CODEC = ("nvidia/nemo-nano-codec-22khz-1.89kbps-21.5fps/fc00890b604aa2de298d2641ffc6c5f6caf8c4d7/"
          "nemo_nano_codec_22khz_1.89kbps_21.5fps.decoder.f16.gguf")


class MagpieTtsError(RuntimeError):
    """MagpieTTS cannot speak; the text is shown to the administrator."""


def _source_dir() -> Path:
    return get_project_root() / ".local/nemo-speech"


def worker_arguments() -> list[Path]:
    """The library, model, codec and tokenizer the child is started with."""
    models = get_models_dir() / "tts/magpie"
    return [_source_dir() / "build/cuda-tts/bin/libnemo_speech_tts.so",
            models / _WEIGHTS / "magpie_tts_multilingual_357m.v2607.f16.gguf",
            models / _CODEC,
            models / _WEIGHTS / "tokenizer"]


def unavailable_reason() -> str:
    """Why MagpieTTS cannot be chosen on this machine; empty when it can."""
    if all(path.exists() for path in worker_arguments()):
        return ""
    return f"尚未安裝 MagpieTTS，請先執行 {SETUP_COMMAND}"


def _start_process() -> subprocess.Popen:
    if reason := unavailable_reason():
        raise MagpieTtsError(reason)
    source = _source_dir()
    return subprocess.Popen(
        [sys.executable, "-I", protocol.__file__, *map(str, worker_arguments())],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        # The build has these paths compiled in; naming them lets the project folder move.
        env={**os.environ, "MAGPIE_OPENJTALK_DIC_DIR": str(source / "build/cuda-tts/open_jtalk_dic"),
             "MAGPIE_MANDARIN_G2P_DIR": str(source / "src/tts/tokenizer/mandarin_data")},
        # Ctrl-C reaches the server only; it ends the child by closing stdin.
        start_new_session=True,
    )


class MagpieRuntime:
    def __init__(self, start_process: Callable[[], subprocess.Popen] = _start_process) -> None:
        self._start_process = start_process
        self._process: subprocess.Popen | None = None
        self._requests = 0
        self._lock = Lock()  # the process and its pipes: one request at a time
        self._demand = Lock()  # the two fields below
        self._kept = False
        self._users = 0

    # -- when the process runs

    def keep(self, wanted: bool) -> None:
        """Whether a role speaks with MagpieTTS: load it in the background, or release it."""
        with self._demand:
            self._kept = wanted
        if wanted:
            Thread(target=self._load, name="magpie-tts-load", daemon=True).start()
        else:
            self._release_if_unused()

    @contextmanager
    def in_use(self) -> Iterator[None]:
        """Keep the process while the block runs, for example one conversation."""
        with self._demand:
            self._users += 1
        try:
            yield
        finally:
            with self._demand:
                self._users -= 1
            self._release_if_unused()

    def _wanted(self) -> bool:
        with self._demand:
            return self._kept or self._users > 0

    def _release_if_unused(self) -> None:
        if not self._wanted():
            self.stop()

    def ensure_ready(self) -> None:
        """Load the model now; raises ``MagpieTtsError`` when it cannot be loaded."""
        with self._lock:
            self._ensure_process()

    def stop(self) -> None:
        with self._lock:
            self._end_process()

    def _load(self) -> None:
        try:
            with self._lock:
                if self._wanted():
                    self._ensure_process()
        except MagpieTtsError as exc:
            logger.error("MagpieTTS 無法載入：%s", exc)

    # -- everything below holds ``_lock``

    def _ensure_process(self) -> subprocess.Popen:
        if self._process is not None and self._process.poll() is None:
            return self._process
        self._end_process()
        try:
            process = self._process = self._start_process()
        except OSError as exc:
            raise MagpieTtsError(f"MagpieTTS 無法啟動：{exc}") from exc
        timer = Timer(LOAD_TIMEOUT_SECONDS, process.kill)
        timer.start()
        try:
            kind, payload = self._read_frame(process)
        except (OSError, EOFError) as exc:
            self._end_process()
            raise MagpieTtsError("MagpieTTS 載入時意外結束") from exc
        finally:
            timer.cancel()
        if kind != protocol.READY:
            self._end_process()
            raise MagpieTtsError(f"MagpieTTS 載入失敗：{payload.decode('utf-8', 'replace')}")
        logger.info("MagpieTTS ready pid=%s", process.pid)
        return process

    def _end_process(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.kill()
        process.wait()
        for pipe in (process.stdin, process.stdout):
            try:
                pipe.close()
            except OSError:  # unsent bytes of a request to a dead process
                pass

    @staticmethod
    def _read_frame(process: subprocess.Popen) -> tuple[bytes, bytes]:
        def read(size: int) -> bytes:
            data = process.stdout.read(size)
            if len(data) < size:
                raise EOFError
            return data

        kind, size = protocol.FRAME.unpack(read(protocol.FRAME.size))
        return kind, read(size)

    @staticmethod
    def _send(process: subprocess.Popen, request: dict) -> None:
        process.stdin.write(json.dumps(request).encode() + b"\n")
        process.stdin.flush()

    def synthesize(self, text: str, *, language: str, voice: str,
                   alive: Callable[[], bool] = lambda: True) -> np.ndarray:
        """``text`` as 16 kHz float32 PCM; empty once ``alive`` turns False."""
        nothing = np.empty(0, dtype=np.float32)
        with self._lock:
            if not alive():
                return nothing
            process = self._ensure_process()
            self._requests += 1
            request_id, chunks, cancelled = self._requests, [], False
            timer = Timer(REQUEST_TIMEOUT_SECONDS, process.kill)
            timer.start()
            try:
                self._send(process, {"id": request_id, "language": language, "voice": voice, "text": text})
                while True:
                    kind, payload = self._read_frame(process)
                    if kind == protocol.DONE:
                        break
                    if kind == protocol.ERROR:
                        raise MagpieTtsError(f"MagpieTTS 合成失敗：{payload.decode('utf-8', 'replace')}")
                    chunks.append(payload)
                    if not cancelled and not alive():
                        self._send(process, {"cancel": request_id})
                        cancelled = True
            except (OSError, EOFError) as exc:
                self._end_process()
                # Ready again for the next turn rather than only once it asks.
                Thread(target=self._load, name="magpie-tts-restart", daemon=True).start()
                raise MagpieTtsError("MagpieTTS 意外結束，正在重新啟動") from exc
            finally:
                timer.cancel()
        if cancelled:
            return nothing
        return np.frombuffer(b"".join(chunks), dtype="<i2").astype(np.float32) / 32768.0


runtime = MagpieRuntime()

__all__ = ["MagpieRuntime", "MagpieTtsError", "runtime", "unavailable_reason"]
