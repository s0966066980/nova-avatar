#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Isolated Chatterbox subprocess worker reading JSON-lines on stdin and writing PCM/WAV."""
from __future__ import annotations

import contextlib
import gc
import inspect
import io
import json
import os
import queue
import re
import sys
import threading
from typing import Any
import wave

import numpy as np

DEFAULT_SAMPLE_RATE = 24000
SUPPORTED_VARIANTS = ("multilingual", "turbo")

_LOCALE_ALIASES: dict[str, str] = {
    "zh-tw": "zh-TW",
    "zh": "zh-TW",
    "en-us": "en-US",
    "en": "en-US",
    "ja-jp": "ja-JP",
    "ja": "ja-JP",
    "ko-kr": "ko-KR",
    "ko": "ko-KR",
}

MULTILINGUAL_LOCALE_TO_LANG: dict[str, str] = {
    "zh-TW": "zh",
    "en-US": "en",
    "ja-JP": "ja",
    "ko-KR": "ko",
}

_WARMUP_TEXT_BY_LOCALE: dict[str, str] = {
    "zh-TW": "你好。",
    "en-US": "Hello.",
    "ja-JP": "こんにちは。",
    "ko-KR": "안녕하세요.",
}

_STRONG_SPLIT_RE = re.compile(r"([。！？!?\n]+)")
_MINOR_SPLIT_RE = re.compile(r"([；;：:，,、]+)")
_HAS_SPEAKABLE_RE = re.compile(r"[^\W_]", re.UNICODE)
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\u3040-\u30ff\uac00-\ud7af\u3130-\u318f]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z0-9']+")


def estimate_max_new_tokens(text: str, locale: str | None = None) -> int:
    """Estimate a safe speech-token ceiling to prevent T3 runaway hallucinations."""
    del locale
    cleaned = str(text or "").strip()
    cjk_count = len(_CJK_CHAR_RE.findall(cleaned))
    latin_words = len(_LATIN_WORD_RE.findall(cleaned))
    estimated = cjk_count * 7 + latin_words * 10 + 25
    return max(55, min(360, estimated))


def _resolve_device() -> str:
    raw = os.environ.get("NOVA_CHATTERBOX_DEVICE", "auto").strip() or "auto"
    if raw.lower() == "auto":
        try:
            import torch

            return "cuda" if torch.cuda.is_available() else "cpu"
        except Exception:
            return "cpu"
    return raw


def normalize_chatterbox_variant(variant: str | None) -> str:
    cleaned = str(variant or "multilingual").strip().lower() or "multilingual"
    if cleaned not in SUPPORTED_VARIANTS:
        raise ValueError(f"Unsupported Chatterbox variant: {variant!r}")
    return cleaned


def resolve_variant_and_language(
    variant: str | None,
    locale: str | None = None,
) -> tuple[str, str, str | None]:
    """Return ``(variant, canonical_locale, language_id)`` or raise ``ValueError``."""
    resolved_variant = normalize_chatterbox_variant(variant)
    raw_locale = str(locale or "").strip()
    if not raw_locale:
        canonical = "en-US" if resolved_variant == "turbo" else "zh-TW"
    else:
        canonical = _LOCALE_ALIASES.get(raw_locale.replace("_", "-").lower(), "")
        if not canonical:
            raise ValueError(f"Unsupported Chatterbox locale: {locale!r}")

    if resolved_variant == "turbo":
        if canonical != "en-US":
            raise ValueError(f"Chatterbox-Turbo only supports en-US, got {locale!r}")
        return resolved_variant, canonical, None

    return resolved_variant, canonical, MULTILINGUAL_LOCALE_TO_LANG[canonical]


def _to_mono_float32(audio: Any) -> np.ndarray:
    if hasattr(audio, "detach"):
        audio = audio.detach().cpu().numpy()
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = np.squeeze(arr)
        if arr.ndim > 1:
            arr = arr.mean(axis=0)
    return np.clip(np.ascontiguousarray(arr.reshape(-1), dtype=np.float32), -1.0, 1.0)


def _encode_wav_bytes(pcm: np.ndarray, sample_rate: int) -> bytes:
    clipped = np.clip(np.asarray(pcm, dtype=np.float32), -1.0, 1.0)
    pcm16 = np.round(clipped * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _split_keeping_delimiter(pattern: re.Pattern[str], text: str) -> list[str]:
    parts = pattern.split(text)
    pieces: list[str] = []
    idx = 0
    while idx < len(parts):
        head = parts[idx]
        delim = parts[idx + 1] if idx + 1 < len(parts) else ""
        combined = f"{head}{delim}".strip()
        if combined:
            pieces.append(combined)
        idx += 2
    return pieces


def split_clauses(locale: str, text: str) -> list[str]:
    """Split long input into natural clauses while keeping short fragments intact."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return []
    is_en = locale == "en-US"
    max_len = 65 if is_en else 18
    min_len = 18 if is_en else 8

    raw_sentences = _split_keeping_delimiter(_STRONG_SPLIT_RE, cleaned) or [cleaned]
    candidates: list[str] = []
    for sentence in raw_sentences:
        if len(sentence) <= max_len:
            candidates.append(sentence)
            continue
        minor_parts = _split_keeping_delimiter(_MINOR_SPLIT_RE, sentence)
        if len(minor_parts) <= 1:
            candidates.append(sentence)
            continue
        buf = ""
        sentence_clauses: list[str] = []
        for part in minor_parts:
            buf = f"{buf} {part}".strip() if (is_en and buf) else f"{buf}{part}"
            if len(buf) >= min_len:
                sentence_clauses.append(buf)
                buf = ""
        if buf:
            sep = " " if is_en else ""
            if sentence_clauses and (len(sentence_clauses[-1]) + len(sep) + len(buf)) <= max_len:
                sentence_clauses[-1] = f"{sentence_clauses[-1]}{sep}{buf}"
            else:
                sentence_clauses.append(buf)
        candidates.extend(sentence_clauses)

    return [c.strip() for c in candidates if c.strip() and _HAS_SPEAKABLE_RE.search(c)]


class _ChatterboxEnginePool:
    """Lazy-loading single-resident pool for Chatterbox Multilingual / Turbo."""

    def __init__(self, device: str = "cpu") -> None:
        self._device = device
        self._active_variant: str | None = None
        self._model: Any = None
        self._sample_rate: int = DEFAULT_SAMPLE_RATE
        self._warmed_variant: str | None = None
        self._prepared_ref_wav: str | None = None

    @property
    def active_variant(self) -> str | None:
        return self._active_variant

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    def unload(self) -> bool:
        """Unload the active Chatterbox model and release CUDA cache."""
        model = self._model
        self._model = None
        self._active_variant = None
        self._warmed_variant = None
        self._prepared_ref_wav = None
        if model is None:
            return False
        del model
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        return True

    def _get_model(self, variant: str) -> Any:
        if self._model is not None and self._active_variant == variant:
            return self._model
        if self._model is not None and self._active_variant != variant:
            self.unload()

        with contextlib.redirect_stdout(sys.stderr):
            if variant == "multilingual":
                from chatterbox.mtl_tts import ChatterboxMultilingualTTS

                model = ChatterboxMultilingualTTS.from_pretrained(device=self._device)
            else:
                from chatterbox.tts_turbo import ChatterboxTurboTTS

                model = ChatterboxTurboTTS.from_pretrained(device=self._device)

        self._model = model
        self._active_variant = variant
        self._sample_rate = int(getattr(model, "sr", DEFAULT_SAMPLE_RATE) or DEFAULT_SAMPLE_RATE)
        self._prepared_ref_wav = None
        return model

    @staticmethod
    def _supports_capped_multilingual_inference(model: Any, lang_id: str | None) -> bool:
        if lang_id is None:
            return False
        if not all(hasattr(model, attr) for attr in ("t3", "s3gen", "tokenizer", "conds", "watermarker")):
            return False
        conds = getattr(model, "conds", None)
        return (
            hasattr(model.t3, "inference")
            and hasattr(model.t3, "hp")
            and hasattr(model.s3gen, "inference")
            and getattr(conds, "t3", None) is not None
            and getattr(conds, "gen", None) is not None
        )

    def _generate_multilingual_capped(
        self,
        model: Any,
        text: str,
        *,
        language_id: str,
        max_new_tokens: int,
    ) -> Any:
        import torch
        import torch.nn.functional as F
        from chatterbox.mtl_tts import drop_invalid_tokens, punc_norm

        norm_text = punc_norm(text)
        text_tokens = model.tokenizer.text_to_tokens(
            norm_text,
            language_id=language_id.lower(),
        ).to(model.device)
        text_tokens = torch.cat([text_tokens, text_tokens], dim=0)
        text_tokens = F.pad(text_tokens, (1, 0), value=model.t3.hp.start_text_token)
        text_tokens = F.pad(text_tokens, (0, 1), value=model.t3.hp.stop_text_token)

        with torch.inference_mode():
            speech_tokens = model.t3.inference(
                t3_cond=model.conds.t3,
                text_tokens=text_tokens,
                max_new_tokens=int(max_new_tokens),
                temperature=0.8,
                cfg_weight=0.5,
                repetition_penalty=2.0,
                min_p=0.05,
                top_p=1.0,
            )
            speech_tokens = drop_invalid_tokens(speech_tokens[0]).to(model.device)
            wav, _ = model.s3gen.inference(
                speech_tokens=speech_tokens,
                ref_dict=model.conds.gen,
            )
            wav_np = wav.squeeze(0).detach().cpu().numpy()
            return model.watermarker.apply_watermark(wav_np, sample_rate=self._sample_rate)

    def synthesize(
        self,
        text: str,
        *,
        variant: str = "multilingual",
        locale: str | None = None,
        reference_wav_path: str | None = None,
        max_new_tokens: int | None = None,
    ) -> tuple[np.ndarray, int]:
        resolved_variant, canonical_locale, lang_id = resolve_variant_and_language(variant, locale)
        model = self._get_model(resolved_variant)
        ref_wav = str(reference_wav_path or "").strip() or None
        capped_tokens = (
            max(1, int(max_new_tokens))
            if max_new_tokens is not None
            else estimate_max_new_tokens(text, canonical_locale)
        )

        with contextlib.redirect_stdout(sys.stderr):
            has_prepare = hasattr(model, "prepare_conditionals")
            if ref_wav is not None and has_prepare:
                if self._prepared_ref_wav != ref_wav:
                    model.prepare_conditionals(ref_wav)
                    self._prepared_ref_wav = ref_wav

            if self._supports_capped_multilingual_inference(model, lang_id):
                assert lang_id is not None
                wav = self._generate_multilingual_capped(
                    model,
                    text,
                    language_id=lang_id,
                    max_new_tokens=capped_tokens,
                )
            else:
                kwargs: dict[str, Any] = {}
                if ref_wav is not None and not has_prepare:
                    kwargs["audio_prompt_path"] = ref_wav
                try:
                    sig = inspect.signature(model.generate)
                    if "max_new_tokens" in sig.parameters:
                        kwargs["max_new_tokens"] = capped_tokens
                except (TypeError, ValueError):
                    pass
                if lang_id is not None:
                    wav = model.generate(text, language_id=lang_id, **kwargs)
                else:
                    wav = model.generate(text, **kwargs)

        pcm = _to_mono_float32(wav)
        if pcm.size > 0 and self._active_variant == resolved_variant:
            self._warmed_variant = resolved_variant
        return pcm, self._sample_rate

    def prewarm(
        self,
        *,
        variant: str = "multilingual",
        locale: str | None = None,
        text: str | None = None,
        reference_wav_path: str | None = None,
    ) -> bool:
        """Load the active variant and run a short warmup synthesis; return True if already warm."""
        resolved_variant, canonical_locale, _ = resolve_variant_and_language(variant, locale)
        if self._model is not None and self._warmed_variant == resolved_variant:
            return True
        self._get_model(resolved_variant)
        warmup_text = str(text or "").strip() or _WARMUP_TEXT_BY_LOCALE.get(
            canonical_locale, "Hello."
        )
        self.synthesize(
            warmup_text,
            variant=resolved_variant,
            locale=canonical_locale,
            reference_wav_path=reference_wav_path,
            max_new_tokens=45,
        )
        self._warmed_variant = resolved_variant
        return False


def main() -> int:
    device = _resolve_device()
    pool = _ChatterboxEnginePool(device=device)
    print(f"[chatterbox_worker] device={device}", file=sys.stderr, flush=True)
    out_buf = sys.stdout.buffer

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

    threading.Thread(target=_stdin_reader, name="chatterbox-stdin", daemon=True).start()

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
            _send({"ok": True, "device": device, "active_variant": pool.active_variant})
            continue
        if cmd == "unload":
            unloaded = pool.unload()
            _send({"ok": True, "unloaded": unloaded, "device": device})
            continue

        variant = str(req.get("variant") or "multilingual").strip()
        locale = req.get("locale")
        ref_wav_path = req.get("reference_wav_path")

        if cmd == "prewarm":
            try:
                cached = pool.prewarm(
                    variant=variant,
                    locale=locale,
                    text=req.get("text"),
                    reference_wav_path=ref_wav_path,
                )
                _send(
                    {
                        "ok": True,
                        "cached": cached,
                        "device": device,
                        "variant": pool.active_variant,
                    }
                )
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
            try:
                resolved_variant, canonical_locale, _ = resolve_variant_and_language(variant, locale)
                clauses = split_clauses(canonical_locale, text)
                if not clauses:
                    _clear_cancelled(req_id)
                    _send({"ok": True, "type": "done", "req_id": req_id, "cancelled": False})
                    continue
                was_cancelled = False
                for clause in clauses:
                    if _is_cancelled(req_id):
                        was_cancelled = True
                        break
                    pcm, sr = pool.synthesize(
                        clause,
                        variant=resolved_variant,
                        locale=canonical_locale,
                        reference_wav_path=ref_wav_path,
                    )
                    if _is_cancelled(req_id):
                        was_cancelled = True
                        break
                    if pcm.size > 0:
                        raw_pcm = pcm.astype("<f4", copy=False).tobytes()
                        _send(
                            {
                                "ok": True,
                                "type": "chunk",
                                "req_id": req_id,
                                "sample_rate": sr,
                                "num_samples": int(pcm.size),
                            },
                            raw_pcm,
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
                    _send(
                        {
                            "ok": True,
                            "format": "wav",
                            "sample_rate": pool.sample_rate,
                            "num_bytes": 0,
                        }
                    )
                else:
                    _send({"ok": True, "sample_rate": pool.sample_rate, "num_samples": 0})
                continue
            try:
                pcm, sr = pool.synthesize(
                    text,
                    variant=variant,
                    locale=locale,
                    reference_wav_path=ref_wav_path,
                )
                if fmt == "wav":
                    wav_bytes = _encode_wav_bytes(pcm, sr)
                    _send(
                        {
                            "ok": True,
                            "format": "wav",
                            "sample_rate": sr,
                            "num_bytes": len(wav_bytes),
                        },
                        wav_bytes,
                    )
                else:
                    raw_pcm = pcm.astype("<f4", copy=False).tobytes()
                    _send(
                        {
                            "ok": True,
                            "sample_rate": sr,
                            "num_samples": int(pcm.size),
                        },
                        raw_pcm,
                    )
            except Exception as exc:
                _send({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            continue

        _send({"ok": False, "error": f"Unknown command: {cmd}"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
