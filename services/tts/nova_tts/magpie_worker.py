# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The child process that holds MagpieTTS; ``magpie_runtime`` starts and talks to it.

Standard library only: it runs as a plain script, apart from the server, so a
crash in the native library ends this process and nothing else.

Usage: ``magpie_worker.py LIBRARY MODEL CODEC TOKENIZER_DIR``. Requests are JSON
lines on stdin (``{"id", "language", "voice", "text"}`` or ``{"cancel": id}``);
answers on stdout are frames of ``FRAME``: a kind, a length and that many bytes.
Closing stdin ends the process.
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import struct
import sys
import threading
from pathlib import Path

FRAME = struct.Struct("<cI")
READY, AUDIO, DONE, ERROR = b"R", b"A", b"D", b"E"
SAMPLE_RATE = 16000
_OK = 0
# Said once at startup, so no visitor waits for the first CUDA graph of a language.
_WARMUP = {"zh": "您好。", "en": "Hello.", "ja": "こんにちは。", "ko": "안녕하세요."}

# The structures of include/nemo_speech/tts.h at v0.4.0. They are append-only and
# start with their own size, so a newer library still accepts these.
_text, _int, _float, _bool = ctypes.c_char_p, ctypes.c_int32, ctypes.c_float, ctypes.c_bool


class _ModelConfig(ctypes.Structure):
    _fields_ = [("size", ctypes.c_size_t), ("magpie_model", _text), ("codec_model", _text),
                ("tokenizer_model_dir", _text), ("text_normalizer_model_dir", _text)]


class _SynthesizerConfig(ctypes.Structure):
    # ``runtime`` stays NULL: the library's own defaults.
    _fields_ = [("size", ctypes.c_size_t), ("model", ctypes.POINTER(_ModelConfig)),
                ("runtime", ctypes.c_void_p), ("default_language_code", _text),
                ("default_voice_name", _text), ("max_batch_size", _int)]


class _SynthesisOptions(ctypes.Structure):
    _fields_ = [("size", ctypes.c_size_t), ("request_id", _text), ("language_code", _text),
                ("speaker", _int), ("seed", _int), ("steps", _int), ("top_k", _int),
                ("temperature", _float), ("override_temperature", _bool),
                ("cfg_scale", _float), ("override_cfg_scale", _bool),
                ("voice_name", _text), ("output_sample_rate", _int)]


_PCM_CALLBACK = ctypes.CFUNCTYPE(_bool, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p)


def speaker_numbers(tokenizer: str) -> dict[str, int]:
    """The checkpoint's own speaker map; the names inside the v2607 GGUF are in another order."""
    path, = Path(tokenizer).glob("*.speakers.json")
    return json.loads(path.read_text("utf-8"))


class _Synthesizer:
    def __init__(self, library: str, model: str, codec: str, tokenizer: str) -> None:
        self._speakers = speaker_numbers(tokenizer)
        lib = self._lib = ctypes.CDLL(library)
        lib.nemo_speech_tts_create.argtypes = [ctypes.POINTER(_SynthesizerConfig), ctypes.POINTER(ctypes.c_void_p)]
        lib.nemo_speech_tts_synthesis_options_default.restype = _SynthesisOptions
        lib.nemo_speech_tts_synthesize_text.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_SynthesisOptions), _text, _PCM_CALLBACK, ctypes.c_void_p, ctypes.c_void_p]
        lib.nemo_speech_tts_last_error.restype = _text
        paths = _ModelConfig(ctypes.sizeof(_ModelConfig), model.encode(), codec.encode(), tokenizer.encode(), None)
        config = _SynthesizerConfig(ctypes.sizeof(_SynthesizerConfig), ctypes.pointer(paths), None, b"zh", None, 1)
        self._handle = ctypes.c_void_p()
        self._check(lib.nemo_speech_tts_create(ctypes.byref(config), ctypes.byref(self._handle)))

    def _check(self, status: int) -> None:
        if status != _OK:
            detail = self._lib.nemo_speech_tts_last_error() or b""
            raise RuntimeError(detail.decode("utf-8", "replace") or f"status {status}")

    def speak(self, language: str, voice: str, text: str, on_pcm) -> None:
        """``on_pcm`` receives s16le 16 kHz bytes and returns False to cancel."""
        options = self._lib.nemo_speech_tts_synthesis_options_default()
        options.language_code, options.speaker = language.encode(), self._speakers[voice]
        options.output_sample_rate = SAMPLE_RATE
        cancelled = False

        def on_chunk(pcm, size, _user) -> bool:
            nonlocal cancelled
            cancelled = cancelled or not on_pcm(ctypes.string_at(pcm, size) if size else b"")
            return not cancelled

        callback = _PCM_CALLBACK(on_chunk)
        status = self._lib.nemo_speech_tts_synthesize_text(
            self._handle, ctypes.byref(options), text.encode(), callback, None, None)
        # v0.4.0 reports a cancelled synthesis as a plain failure.
        if not cancelled:
            self._check(status)


def main(argv: list[str]) -> int:
    # The native library prints to stdout; keep the protocol on a private copy of it.
    answers = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)

    def send(kind: bytes, payload: bytes = b"") -> None:
        answers.write(FRAME.pack(kind, len(payload)) + payload)

    try:
        synthesizer = _Synthesizer(*argv)
        for language, text in _WARMUP.items():
            synthesizer.speak(language, "Aria", text, lambda _pcm: True)
    except Exception as exc:
        send(ERROR, str(exc).encode())
        return 1

    requests: queue.Queue[dict] = queue.Queue()
    cancelled = 0

    def read_requests() -> None:
        nonlocal cancelled
        for line in sys.stdin.buffer:
            request = json.loads(line)
            if "cancel" in request:
                cancelled = request["cancel"]
            else:
                requests.put(request)
        # The server is gone or done with us; do not wait for a running synthesis.
        os._exit(0)

    threading.Thread(target=read_requests, daemon=True).start()
    send(READY)
    while True:
        request = requests.get()

        def on_pcm(pcm: bytes) -> bool:
            # Requests are numbered upwards and run one at a time.
            if cancelled >= request["id"]:
                return False
            if pcm:
                send(AUDIO, pcm)
            return True

        try:
            synthesizer.speak(request["language"], request["voice"], request["text"], on_pcm)
        except Exception as exc:
            send(ERROR, str(exc).encode())
        else:
            send(DONE)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
