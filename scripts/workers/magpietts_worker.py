#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Isolated NVIDIA MagpieTTS subprocess worker backed by libnemo_speech_tts.so."""
from __future__ import annotations

import ctypes
import io
import json
import os
from pathlib import Path
import queue
import sys
import threading
from typing import Any
import wave

import numpy as np

TARGET_SAMPLE_RATE = 16000
NEMO_SPEECH_TTS_OK = 0
NEMO_SPEECH_TTS_ERROR_CANCELLED = 4

SPEAKER_CANONICAL_BY_CASEFOLD: dict[str, str] = {
    "aria": "Aria",
    "sofia": "Sofia",
    "jason": "Jason",
    "john": "John",
    "leo": "Leo",
}
DEFAULT_SPEAKER = "Aria"

LOCALE_TO_LANG: dict[str, str] = {
    "zh-tw": "zh",
    "zh": "zh",
    "en-us": "en",
    "en": "en",
    "ja-jp": "ja",
    "ja": "ja",
    "ko-kr": "ko",
    "ko": "ko",
}

_WARMUP_TEXT_BY_LANG: dict[str, str] = {
    "zh": "你好。",
    "en": "Hello.",
    "ja": "こんにちは。",
    "ko": "안녕하세요.",
}


class _ModelConfig(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_size_t),
        ("magpie_model", ctypes.c_char_p),
        ("codec_model", ctypes.c_char_p),
        ("tokenizer_model_dir", ctypes.c_char_p),
        ("text_normalizer_model_dir", ctypes.c_char_p),
    ]


class _RuntimeConfig(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_size_t),
        ("speaker", ctypes.c_int32),
        ("threads", ctypes.c_int32),
        ("codec_threads", ctypes.c_int32),
        ("seed", ctypes.c_int32),
        ("steps", ctypes.c_int32),
        ("top_k", ctypes.c_int32),
        ("chunk_frames", ctypes.c_int32),
        ("codec_queue_depth", ctypes.c_int32),
        ("codec_history_frames", ctypes.c_int32),
        ("codec_future_frames", ctypes.c_int32),
        ("window_ms", ctypes.c_int32),
        ("temperature", ctypes.c_float),
        ("override_temperature", ctypes.c_bool),
        ("cfg_scale", ctypes.c_float),
        ("override_cfg_scale", ctypes.c_bool),
        ("use_cfg", ctypes.c_bool),
        ("use_local_transformer", ctypes.c_bool),
        ("use_kv_cache", ctypes.c_bool),
        ("use_stateful_codec", ctypes.c_bool),
        ("codec_cpu", ctypes.c_bool),
        ("flush_partial_chunk", ctypes.c_bool),
        ("verbose", ctypes.c_bool),
        ("lt_backend", ctypes.c_int),
        ("sampling_backend", ctypes.c_int),
        ("uma_mode", ctypes.c_int),
        ("longform_mode", ctypes.c_int),
        ("lt_fp32", ctypes.c_bool),
    ]


class _SynthConfig(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_size_t),
        ("model", ctypes.POINTER(_ModelConfig)),
        ("runtime", ctypes.POINTER(_RuntimeConfig)),
        ("default_language_code", ctypes.c_char_p),
        ("default_voice_name", ctypes.c_char_p),
        ("max_batch_size", ctypes.c_int32),
    ]


class _SynthOptions(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_size_t),
        ("request_id", ctypes.c_char_p),
        ("language_code", ctypes.c_char_p),
        ("speaker", ctypes.c_int32),
        ("seed", ctypes.c_int32),
        ("steps", ctypes.c_int32),
        ("top_k", ctypes.c_int32),
        ("temperature", ctypes.c_float),
        ("override_temperature", ctypes.c_bool),
        ("cfg_scale", ctypes.c_float),
        ("override_cfg_scale", ctypes.c_bool),
        ("voice_name", ctypes.c_char_p),
        ("output_sample_rate", ctypes.c_int32),
    ]


_PCM_CALLBACK = ctypes.CFUNCTYPE(
    ctypes.c_bool,
    ctypes.POINTER(ctypes.c_uint8),
    ctypes.c_size_t,
    ctypes.c_void_p,
)


def _open_protocol_stdout() -> tuple[Any, bool]:
    """Isolate binary IPC stdout from C++/ggml/CUDA FD-1 writes."""
    if sys.stdout is sys.__stdout__:
        try:
            fd = sys.stdout.fileno()
        except Exception:
            fd = -1
        if fd == 1:
            sys.stdout.flush()
            sys.stderr.flush()
            protocol_fd = os.dup(1)
            os.dup2(2, 1)
            sys.stdout = sys.stderr
            return os.fdopen(protocol_fd, "wb", buffering=0), True
    return sys.stdout.buffer, False


def resolve_magpie_assets(root: Path | None = None) -> dict[str, Path]:
    """Resolve ``lib``, ``model``, ``codec``, and ``tokenizer`` paths for MagpieTTS."""
    project_root = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    search_roots = [
        project_root / "models" / "tts" / "magpie",
        project_root / ".local" / "jetson" / "magpie-tts",
    ]

    lib_env = os.environ.get("NOVA_MAGPIETTS_LIB", "").strip()
    lib_candidates = (
        [Path(lib_env).expanduser()]
        if lib_env
        else [
            project_root / ".local" / "jetson" / "nemo-speech-src" / "build" / "cuda-tts" / "bin" / "libnemo_speech_tts.so",
            project_root / ".local" / "jetson" / "nemo-speech" / "lib" / "libnemo_speech_tts.so",
            project_root / "models" / "tts" / "magpie" / "libnemo_speech_tts.so",
        ]
    )
    lib_path = next((p for p in lib_candidates if p.is_file()), None)
    if lib_path is None:
        raise FileNotFoundError("找不到 libnemo_speech_tts.so，請先執行 bash scripts/ops/setup-magpie-tts.sh")

    def _find_first(env_name: str, pattern: str, *, is_dir: bool = False) -> Path | None:
        env_val = os.environ.get(env_name, "").strip()
        if env_val:
            cand = Path(env_val).expanduser()
            return cand if (cand.is_dir() if is_dir else cand.is_file()) else None
        for base in search_roots:
            if not base.is_dir():
                continue
            matches = sorted(base.rglob(pattern))
            for cand in matches:
                if (cand.is_dir() and any(cand.iterdir())) if is_dir else cand.is_file():
                    return cand
        return None

    model_path = _find_first("NOVA_MAGPIETTS_MODEL", "magpie_tts_multilingual_357m*.gguf")
    if model_path is None:
        raise FileNotFoundError("找不到 MagpieTTS GGUF 權重檔（magpie_tts_multilingual_357m*.gguf）")

    codec_path = _find_first("NOVA_MAGPIETTS_CODEC", "nemo_nano_codec*.gguf")
    if codec_path is None:
        raise FileNotFoundError("找不到 NanoCodec GGUF 權重檔（nemo_nano_codec*.gguf）")

    tokenizer_dir = _find_first("NOVA_MAGPIETTS_TOKENIZER", "tokenizer", is_dir=True)
    if tokenizer_dir is None:
        raise FileNotFoundError("找不到 MagpieTTS tokenizer 目錄")

    return {
        "lib": lib_path,
        "model": model_path,
        "codec": codec_path,
        "tokenizer": tokenizer_dir,
    }


def normalize_lang_and_voice(locale: str | None, voice: str | None) -> tuple[str, str]:
    """Normalize Nova Avatar locale and voice into MagpieTTS (language_code, voice_name)."""
    raw_loc = str(locale or "").strip().replace("_", "-").lower() or "zh-tw"
    lang = LOCALE_TO_LANG.get(raw_loc)
    if lang is None:
        raise ValueError(f"Unsupported MagpieTTS locale: {locale!r}")

    raw_voice = str(voice or "").strip().lower()
    if not raw_voice or raw_voice in {"default", "magpie", "magpietts"}:
        return lang, DEFAULT_SPEAKER
    canonical = SPEAKER_CANONICAL_BY_CASEFOLD.get(raw_voice)
    if canonical is None:
        raise ValueError(f"Unsupported MagpieTTS speaker: {voice!r}")
    return lang, canonical


def _encode_wav_bytes(pcm: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> bytes:
    clipped = np.clip(np.asarray(pcm, dtype=np.float32), -1.0, 1.0)
    pcm16 = np.round(clipped * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


class _MagpieNativePool:
    """Lazy-loading single-handle wrapper around libnemo_speech_tts.so."""

    def __init__(self) -> None:
        self._lib: Any = None
        self._handle: ctypes.c_void_p | None = None
        self._warmed_langs: set[str] = set()
        self._sample_rate: int = TARGET_SAMPLE_RATE

    @property
    def is_loaded(self) -> bool:
        return self._handle is not None

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    def _ensure_lib(self, assets: dict[str, Path]) -> Any:
        if self._lib is not None:
            return self._lib
        lib = ctypes.CDLL(str(assets["lib"]))
        lib.nemo_speech_tts_runtime_config_default.argtypes = []
        lib.nemo_speech_tts_runtime_config_default.restype = _RuntimeConfig
        lib.nemo_speech_tts_synthesis_options_default.argtypes = []
        lib.nemo_speech_tts_synthesis_options_default.restype = _SynthOptions
        lib.nemo_speech_tts_create.argtypes = [ctypes.POINTER(_SynthConfig), ctypes.POINTER(ctypes.c_void_p)]
        lib.nemo_speech_tts_create.restype = ctypes.c_int
        lib.nemo_speech_tts_destroy.argtypes = [ctypes.c_void_p]
        lib.nemo_speech_tts_destroy.restype = None
        lib.nemo_speech_tts_sample_rate.argtypes = [ctypes.c_void_p]
        lib.nemo_speech_tts_sample_rate.restype = ctypes.c_int32
        lib.nemo_speech_tts_synthesize_text.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_SynthOptions),
            ctypes.c_char_p,
            _PCM_CALLBACK,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        lib.nemo_speech_tts_synthesize_text.restype = ctypes.c_int
        lib.nemo_speech_tts_last_error.argtypes = []
        lib.nemo_speech_tts_last_error.restype = ctypes.c_char_p
        self._lib = lib
        return lib

    def _ensure_handle(self) -> tuple[Any, ctypes.c_void_p]:
        assets = resolve_magpie_assets()
        lib = self._ensure_lib(assets)
        if self._handle is not None:
            return lib, self._handle

        magpie_b = str(assets["model"]).encode("utf-8")
        codec_b = str(assets["codec"]).encode("utf-8")
        tok_b = str(assets["tokenizer"]).encode("utf-8")
        mc = _ModelConfig(
            size=ctypes.sizeof(_ModelConfig),
            magpie_model=magpie_b,
            codec_model=codec_b,
            tokenizer_model_dir=tok_b,
            text_normalizer_model_dir=None,
        )
        rc = lib.nemo_speech_tts_runtime_config_default()
        raw_threads = os.environ.get("NOVA_MAGPIETTS_THREADS", "").strip()
        if raw_threads:
            try:
                rc.threads = max(0, int(raw_threads))
            except ValueError:
                pass
        default_lang_b = b"zh"
        default_voice_b = DEFAULT_SPEAKER.encode("utf-8")
        sc = _SynthConfig(
            size=ctypes.sizeof(_SynthConfig),
            model=ctypes.pointer(mc),
            runtime=ctypes.pointer(rc),
            default_language_code=default_lang_b,
            default_voice_name=default_voice_b,
            max_batch_size=1,
        )
        handle = ctypes.c_void_p()
        status = lib.nemo_speech_tts_create(ctypes.pointer(sc), ctypes.pointer(handle))
        if status != NEMO_SPEECH_TTS_OK or not handle:
            err = lib.nemo_speech_tts_last_error()
            err_msg = err.decode("utf-8", errors="replace") if err else f"status={status}"
            raise RuntimeError(f"MagpieTTS 初始化失敗: {err_msg}")
        self._handle = handle
        self._warmed_langs.clear()
        return lib, handle

    def unload(self) -> bool:
        handle = self._handle
        self._handle = None
        self._warmed_langs.clear()
        if handle is None or self._lib is None:
            return False
        self._lib.nemo_speech_tts_destroy(handle)
        return True

    def prewarm(self, *, locale: str | None = None, voice: str | None = None) -> bool:
        lang, canonical_voice = normalize_lang_and_voice(locale, voice)
        already_loaded = self._handle is not None and lang in self._warmed_langs
        warmup_text = _WARMUP_TEXT_BY_LANG.get(lang, "Hello.")
        if already_loaded:
            return True
        self.stream_synthesize(
            warmup_text,
            locale=locale,
            voice=canonical_voice,
            on_chunk=lambda _pcm: None,
        )
        self._warmed_langs.add(lang)
        return False

    def stream_synthesize(
        self,
        text: str,
        *,
        locale: str | None = None,
        voice: str | None = None,
        on_chunk: Any,
        cancel_check: Any = None,
    ) -> bool:
        cleaned = str(text or "").strip()
        if not cleaned:
            return False
        lang, canonical_voice = normalize_lang_and_voice(locale, voice)
        lib, handle = self._ensure_handle()

        opts = lib.nemo_speech_tts_synthesis_options_default()
        lang_b = lang.encode("utf-8")
        voice_b = canonical_voice.encode("utf-8")
        text_b = cleaned.encode("utf-8")
        opts.language_code = lang_b
        opts.voice_name = voice_b
        opts.output_sample_rate = TARGET_SAMPLE_RATE

        cancelled = False

        def _on_pcm(ptr, n_bytes, _user_data) -> bool:
            nonlocal cancelled
            if callable(cancel_check) and cancel_check():
                cancelled = True
                return False
            if n_bytes <= 0 or not ptr:
                return True
            raw = ctypes.string_at(ptr, n_bytes)
            pcm_i16 = np.frombuffer(raw, dtype="<i2")
            if pcm_i16.size > 0:
                pcm_f32 = (pcm_i16.astype(np.float32) / 32768.0).copy()
                on_chunk(pcm_f32)
            return True

        cb = _PCM_CALLBACK(_on_pcm)
        status = lib.nemo_speech_tts_synthesize_text(
            handle,
            ctypes.pointer(opts),
            text_b,
            cb,
            None,
            None,
        )
        if status == NEMO_SPEECH_TTS_ERROR_CANCELLED or cancelled:
            return True
        if status != NEMO_SPEECH_TTS_OK:
            err = lib.nemo_speech_tts_last_error()
            err_msg = err.decode("utf-8", errors="replace") if err else f"status={status}"
            raise RuntimeError(f"MagpieTTS 合成失敗: {err_msg}")
        self._warmed_langs.add(lang)
        return False


def main() -> int:
    out_buf, owns_protocol_fd = _open_protocol_stdout()
    pool = _MagpieNativePool()

    def _send(header: dict[str, Any], payload: bytes = b"") -> None:
        line = (json.dumps(header, ensure_ascii=False) + "\n").encode("utf-8")
        out_buf.write(line)
        if payload:
            out_buf.write(payload)
        out_buf.flush()

    req_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()
    cancel_lock = threading.Lock()
    cancelled_ids: set[str] = set()

    def _is_cancelled(req_id: str) -> bool:
        if not req_id:
            return False
        with cancel_lock:
            return req_id in cancelled_ids

    def _clear_cancelled(req_id: str) -> None:
        if not req_id:
            return
        with cancel_lock:
            cancelled_ids.discard(req_id)

    def _stdin_reader() -> None:
        try:
            for raw_line in sys.stdin:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except Exception as exc:
                    req_queue.put({"_invalid_json": str(exc)})
                    continue
                if not isinstance(req, dict):
                    req_queue.put({"_invalid_json": "request must be a JSON object"})
                    continue
                if str(req.get("cmd") or "") == "cancel":
                    req_id = str(req.get("req_id") or "").strip()
                    if req_id:
                        with cancel_lock:
                            cancelled_ids.add(req_id)
                    continue
                req_queue.put(req)
        finally:
            req_queue.put(None)

    threading.Thread(target=_stdin_reader, name="magpie-stdin", daemon=True).start()

    try:
        while True:
            req = req_queue.get()
            if req is None:
                break
            if "_invalid_json" in req:
                _send({"ok": False, "error": f"invalid json: {req['_invalid_json']}"})
                continue

            cmd = str(req.get("cmd") or "synthesize").strip().lower()
            if cmd == "shutdown":
                pool.unload()
                _send({"ok": True})
                return 0
            if cmd == "ping":
                _send({"ok": True, "loaded": pool.is_loaded, "sample_rate": pool.sample_rate})
                continue
            if cmd == "unload":
                unloaded = pool.unload()
                _send({"ok": True, "unloaded": unloaded})
                continue

            locale = req.get("locale")
            voice = req.get("voice")

            if cmd == "prewarm":
                try:
                    cached = pool.prewarm(locale=locale, voice=voice)
                    _send({"ok": True, "cached": cached, "loaded": pool.is_loaded})
                except Exception as exc:
                    _send({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
                continue

            text = str(req.get("text") or "").strip()
            if cmd == "synthesize_stream":
                req_id = str(req.get("req_id") or "").strip()
                if not text:
                    _clear_cancelled(req_id)
                    _send({"ok": True, "type": "done", "req_id": req_id, "cancelled": False})
                    continue

                def _emit_chunk(pcm: np.ndarray) -> None:
                    if pcm.size <= 0:
                        return
                    raw_pcm = pcm.astype("<f4", copy=False).tobytes()
                    _send(
                        {
                            "ok": True,
                            "type": "chunk",
                            "req_id": req_id,
                            "sample_rate": TARGET_SAMPLE_RATE,
                            "num_samples": int(pcm.size),
                        },
                        raw_pcm,
                    )

                try:
                    was_cancelled = pool.stream_synthesize(
                        text,
                        locale=locale,
                        voice=voice,
                        on_chunk=_emit_chunk,
                        cancel_check=lambda: _is_cancelled(req_id),
                    )
                    _clear_cancelled(req_id)
                    _send({"ok": True, "type": "done", "req_id": req_id, "cancelled": was_cancelled})
                except Exception as exc:
                    _clear_cancelled(req_id)
                    _send({"ok": False, "req_id": req_id, "error": f"{type(exc).__name__}: {exc}"})
                continue

            if cmd == "synthesize":
                fmt = str(req.get("format") or "pcm").strip().lower()
                if not text:
                    if fmt == "wav":
                        _send({"ok": True, "format": "wav", "sample_rate": TARGET_SAMPLE_RATE, "num_bytes": 0})
                    else:
                        _send({"ok": True, "sample_rate": TARGET_SAMPLE_RATE, "num_samples": 0})
                    continue
                try:
                    chunks: list[np.ndarray] = []
                    pool.stream_synthesize(
                        text,
                        locale=locale,
                        voice=voice,
                        on_chunk=chunks.append,
                    )
                    pcm = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
                    if fmt == "wav":
                        wav_bytes = _encode_wav_bytes(pcm, TARGET_SAMPLE_RATE)
                        _send(
                            {
                                "ok": True,
                                "format": "wav",
                                "sample_rate": TARGET_SAMPLE_RATE,
                                "num_bytes": len(wav_bytes),
                            },
                            wav_bytes,
                        )
                    else:
                        raw_pcm = pcm.astype("<f4", copy=False).tobytes()
                        _send(
                            {
                                "ok": True,
                                "sample_rate": TARGET_SAMPLE_RATE,
                                "num_samples": int(pcm.size),
                            },
                            raw_pcm,
                        )
                except Exception as exc:
                    _send({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
                continue

            _send({"ok": False, "error": f"Unknown command: {cmd}"})
        return 0
    finally:
        pool.unload()
        if owns_protocol_fd:
            try:
                out_buf.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
