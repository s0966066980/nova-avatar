#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Isolated BlueMagpie-TTS subprocess worker reading JSON-lines and streaming 48kHz PCM."""
from __future__ import annotations

import contextlib
import gc
import inspect
import json
import os
from pathlib import Path
import queue
import sys
import threading
from typing import Any, Iterator
import uuid

import numpy as np

DEFAULT_SAMPLE_RATE = 48000
DEFAULT_CFG_VALUE = 2.0
WARMUP_TEXT = "語音連線準備完成。"
RESERVED_VOICE_IDS = frozenset({"hung_yi_lee"})

MODEL_REPOS: dict[str, str] = {
    "v1": "OpenFormosa/BlueMagpie-TTS",
    "v2": "OpenFormosa/BlueMagpie-TTS-v2",
}
GATED_VARIANTS = frozenset({"v2"})

_AUTH_ERROR_MARKERS = (
    "gated",
    "401",
    "403",
    "unauthorized",
    "forbidden",
    "authentication",
    "hf_token",
    "access to model",
    "must be authenticated",
)


def _normalize_variant(raw_variant: Any) -> str:
    cleaned = str(raw_variant or "").strip().lower()
    if not cleaned:
        return "v1"
    if cleaned not in MODEL_REPOS:
        raise ValueError(f"Unsupported BlueMagpie-TTS variant: {raw_variant!r} (expected v1 or v2)")
    return cleaned


def _validate_zh_tw_locale(raw_locale: Any) -> str:
    if raw_locale is None or not str(raw_locale).strip():
        return "zh-TW"
    cleaned = str(raw_locale).strip().replace("_", "-").lower()
    if cleaned != "zh-tw":
        raise ValueError(f"BlueMagpie-TTS only supports zh-TW locale, got {raw_locale!r}")
    return "zh-TW"


def _reject_reserved_voice(raw_voice: Any) -> None:
    cleaned = str(raw_voice or "").strip().lower()
    if cleaned in RESERVED_VOICE_IDS:
        raise ValueError("Reserved voice 'hung_yi_lee' is prohibited")


def _has_hf_token() -> bool:
    if os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN"):
        return True
    token_path = Path.home() / ".cache" / "huggingface" / "token"
    if token_path.is_file() and token_path.read_text(encoding="utf-8").strip():
        return True
    try:
        from huggingface_hub import get_token

        return bool(get_token())
    except Exception:
        return False


def _is_gated_auth_error(exc: BaseException) -> bool:
    if "gated" in type(exc).__name__.lower():
        return True
    response = getattr(exc, "response", None)
    if getattr(response, "status_code", None) in (401, 403):
        return True
    msg = str(exc).lower()
    return any(marker in msg for marker in _AUTH_ERROR_MARKERS)


def _v2_auth_error_message(repo_id: str, detail: str | None = None) -> str:
    base = (
        f"{repo_id} is a gated Hugging Face model and requires HF_TOKEN. "
        f"Accept the model license at https://huggingface.co/{repo_id} and set "
        "HF_TOKEN (or HUGGING_FACE_HUB_TOKEN) before loading v2."
    )
    return f"{base} ({detail})" if detail else base


def _resolve_device() -> str:
    raw = os.environ.get("NOVA_BLUEMAGPIE_DEVICE", "auto").strip() or "auto"
    if raw.lower() == "auto":
        try:
            import torch

            return "cuda" if torch.cuda.is_available() else "cpu"
        except Exception:
            return "cpu"
    return raw


def _release_torch_cache() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _to_mono_float32(audio: Any) -> np.ndarray:
    if hasattr(audio, "detach"):
        audio = audio.detach().cpu().numpy()
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = np.squeeze(arr)
        if arr.ndim > 1:
            arr = arr.mean(axis=0)
    arr = np.ascontiguousarray(arr.reshape(-1), dtype=np.float32)
    if arr.size == 0:
        return arr
    return np.clip(arr, -1.0, 1.0)


def _normalize_centroid_tensor(centroid: Any):
    import torch

    if not isinstance(centroid, torch.Tensor):
        centroid = torch.as_tensor(centroid, dtype=torch.float32)
    centroid = centroid.detach().to(device="cpu", dtype=torch.float32)
    if centroid.ndim == 2 and centroid.shape[0] == 1:
        centroid = centroid.squeeze(0)
    if centroid.ndim != 1 or int(centroid.shape[0]) != 192:
        raise ValueError(f"Expected 192-dim speaker centroid, got shape {tuple(centroid.shape)}")
    if not bool(torch.isfinite(centroid).all()):
        raise ValueError("Extracted speaker centroid contains non-finite values")
    return centroid.contiguous()


def _atomic_save_centroid(centroid: Any, centroid_path: Path) -> None:
    import torch

    centroid_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = centroid_path.parent / f".{centroid_path.name}.{uuid.uuid4().hex}.tmp"
    try:
        torch.save(centroid, str(tmp_path))
        os.replace(tmp_path, centroid_path)
    finally:
        tmp_path.unlink(missing_ok=True)


class _BlueMagpiePool:
    """Lazy-loading single-variant BlueMagpie model manager with centroid caching."""

    def __init__(self, device: str = "cpu") -> None:
        self._device = device
        self._model: Any = None
        self._active_variant: str | None = None
        self._sample_rate: int = DEFAULT_SAMPLE_RATE
        self._warmed_variants: set[str] = set()
        self._centroid_cache: dict[str, Any] = {}

    @property
    def active_variant(self) -> str | None:
        return self._active_variant

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    def unload(self) -> bool:
        """Unload active model immediately and release CUDA cache."""
        had_model = self._model is not None or self._active_variant is not None
        model = self._model
        self._model = None
        self._active_variant = None
        self._warmed_variants.clear()
        self._centroid_cache.clear()
        del model
        if had_model:
            _release_torch_cache()
        return had_model

    def _download_model_dir(self, variant: str) -> str:
        from huggingface_hub import snapshot_download

        repo_id = MODEL_REPOS[variant]
        try:
            with contextlib.redirect_stdout(sys.stderr):
                return snapshot_download(repo_id, local_files_only=True)
        except Exception:
            pass

        if variant in GATED_VARIANTS and not _has_hf_token():
            raise RuntimeError(_v2_auth_error_message(repo_id))

        try:
            with contextlib.redirect_stdout(sys.stderr):
                return snapshot_download(repo_id)
        except Exception as exc:
            if variant in GATED_VARIANTS or _is_gated_auth_error(exc):
                if _is_gated_auth_error(exc):
                    raise RuntimeError(_v2_auth_error_message(repo_id, str(exc))) from exc
            raise

    def _ensure_model(self, raw_variant: Any) -> Any:
        variant = _normalize_variant(raw_variant)
        if self._model is not None and self._active_variant == variant:
            return self._model

        from bluemagpie import BlueMagpieModel
        from transformers import PreTrainedTokenizerFast

        model_dir = self._download_model_dir(variant)
        if self._model is not None and self._active_variant != variant:
            self.unload()
        tokenizer_path = os.path.join(model_dir, "tokenizer.json")
        with contextlib.redirect_stdout(sys.stderr):
            tokenizer = PreTrainedTokenizerFast(tokenizer_file=tokenizer_path)
            model = BlueMagpieModel.from_local(
                model_dir,
                tokenizer=tokenizer,
                training=False,
                device=self._device,
            )
        self._model = model
        self._active_variant = variant
        self._sample_rate = int(getattr(model, "sample_rate", DEFAULT_SAMPLE_RATE))
        return model

    def extract_centroid(
        self,
        wav_path: str | Path,
        *,
        centroid_path: str | Path | None = None,
    ) -> tuple[Any, Path | None]:
        """Extract a 192-dim speaker centroid on CPU and optionally cache it atomically."""
        src = Path(wav_path)
        if not src.is_file():
            raise FileNotFoundError(f"Reference WAV not found: {src}")

        import bluemagpie

        extractor = getattr(bluemagpie, "extract_speaker_centroid", None)
        fallback = getattr(bluemagpie, "speaker_embedding_from_wav", None)
        raw_centroid = None
        with contextlib.redirect_stdout(sys.stderr):
            if callable(extractor):
                try:
                    sig = inspect.signature(extractor)
                    if "device" in sig.parameters:
                        raw_centroid = extractor(str(src), device="cpu")
                    else:
                        raw_centroid = extractor(str(src))
                except TypeError:
                    raw_centroid = extractor([str(src)])
            elif callable(fallback):
                raw_centroid = fallback(str(src), device="cpu")
            else:
                raise RuntimeError("bluemagpie package does not expose extract_speaker_centroid")

        centroid = _normalize_centroid_tensor(raw_centroid)
        saved_path: Path | None = None
        if centroid_path is not None and str(centroid_path).strip():
            saved_path = Path(centroid_path)
            _atomic_save_centroid(centroid, saved_path)
            self._centroid_cache[str(saved_path)] = centroid
        return centroid, saved_path

    def _resolve_centroid(
        self,
        *,
        voice: str | None = None,
        ref_wav: str | None = None,
        centroid_path: str | None = None,
    ):
        _reject_reserved_voice(voice)
        cpath_str = str(centroid_path or "").strip()
        rpath_str = str(ref_wav or "").strip()

        if cpath_str:
            cached = self._centroid_cache.get(cpath_str)
            if cached is not None:
                return cached
            cpath = Path(cpath_str)
            if cpath.is_file():
                import torch

                loaded = torch.load(str(cpath), map_location="cpu", weights_only=True)
                centroid = _normalize_centroid_tensor(loaded)
                self._centroid_cache[cpath_str] = centroid
                return centroid
            if rpath_str:
                centroid, _ = self.extract_centroid(rpath_str, centroid_path=cpath)
                return centroid
            raise FileNotFoundError(f"Cached centroid not found and no reference WAV provided: {cpath}")

        if rpath_str:
            centroid, _ = self.extract_centroid(rpath_str)
            return centroid

        return None

    def _build_generate_kwargs(
        self,
        model: Any,
        text: str,
        *,
        centroid: Any = None,
        speed: float = 1.0,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"target_text": text, "cfg_value": DEFAULT_CFG_VALUE}
        if centroid is not None:
            kwargs["speaker_centroid"] = centroid
        if speed != 1.0:
            try:
                sig = inspect.signature(model.generate_streaming)
                if "speed" in sig.parameters:
                    kwargs["speed"] = max(0.5, min(2.0, float(speed)))
            except (TypeError, ValueError):
                pass
        return kwargs

    def iter_stream(
        self,
        text: str,
        *,
        variant: str = "v1",
        locale: str | None = "zh-TW",
        voice: str | None = None,
        ref_wav: str | None = None,
        centroid_path: str | None = None,
        speed: float = 1.0,
    ) -> Iterator[np.ndarray]:
        _validate_zh_tw_locale(locale)
        norm_variant = _normalize_variant(variant)
        model = self._ensure_model(norm_variant)
        centroid = self._resolve_centroid(voice=voice, ref_wav=ref_wav, centroid_path=centroid_path)
        kwargs = self._build_generate_kwargs(model, text, centroid=centroid, speed=speed)
        emitted = False
        with contextlib.redirect_stdout(sys.stderr):
            for piece in model.generate_streaming(**kwargs):
                arr = _to_mono_float32(piece)
                if arr.size > 0:
                    emitted = True
                    yield arr
        if emitted and self._active_variant == norm_variant:
            self._warmed_variants.add(norm_variant)

    def synthesize(
        self,
        text: str,
        *,
        variant: str = "v1",
        locale: str | None = "zh-TW",
        voice: str | None = None,
        ref_wav: str | None = None,
        centroid_path: str | None = None,
        speed: float = 1.0,
    ) -> np.ndarray:
        chunks = list(
            self.iter_stream(
                text,
                variant=variant,
                locale=locale,
                voice=voice,
                ref_wav=ref_wav,
                centroid_path=centroid_path,
                speed=speed,
            )
        )
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        if len(chunks) == 1:
            return chunks[0]
        return np.concatenate(chunks)

    def prewarm(
        self,
        variant: str = "v1",
        text: str | None = None,
        *,
        locale: str | None = "zh-TW",
        voice: str | None = None,
        ref_wav: str | None = None,
        centroid_path: str | None = None,
    ) -> bool:
        """Load target variant and run short warmup synthesis; return True if already warm."""
        _validate_zh_tw_locale(locale)
        _reject_reserved_voice(voice)
        norm_variant = _normalize_variant(variant)
        if norm_variant in self._warmed_variants and self._active_variant == norm_variant and self._model is not None:
            return True
        model = self._ensure_model(norm_variant)
        centroid = None
        if ref_wav or centroid_path:
            centroid = self._resolve_centroid(voice=voice, ref_wav=ref_wav, centroid_path=centroid_path)
        warmup_text = str(text or "").strip() or WARMUP_TEXT
        kwargs = self._build_generate_kwargs(model, warmup_text, centroid=centroid)
        with contextlib.redirect_stdout(sys.stderr):
            for _ in model.generate_streaming(**kwargs):
                pass
        self._warmed_variants.add(norm_variant)
        return False


def main() -> int:
    try:
        import torch

        threads = int(os.environ.get("OMP_NUM_THREADS") or 4)
        if threads > 0:
            torch.set_num_threads(threads)
    except Exception:
        pass

    device = _resolve_device()
    pool = _BlueMagpiePool(device=device)
    print(f"[bluemagpie_worker] device={device}", file=sys.stderr, flush=True)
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
            for raw_line in iter(sys.stdin.readline, ""):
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

    threading.Thread(target=_stdin_reader, name="bluemagpie-stdin", daemon=True).start()

    while True:
        req = req_queue.get()
        if req is None:
            break
        if "_invalid_json" in req:
            _send({"ok": False, "error": f"invalid json: {req['_invalid_json']}"})
            continue

        cmd = str(req.get("cmd") or "synthesize")
        if cmd == "shutdown":
            pool.unload()
            _send({"ok": True})
            return 0
        if cmd == "ping":
            _send(
                {
                    "ok": True,
                    "device": device,
                    "active_variant": pool.active_variant,
                    "loaded": pool.active_variant is not None,
                }
            )
            continue
        if cmd == "unload":
            unloaded = pool.unload()
            _send({"ok": True, "unloaded": unloaded})
            continue
        if cmd == "extract_centroid":
            try:
                wav_path = str(req.get("wav_path") or "").strip()
                centroid_path = req.get("centroid_path")
                if not wav_path:
                    raise ValueError("wav_path is required")
                centroid, saved = pool.extract_centroid(wav_path, centroid_path=centroid_path)
                _send(
                    {
                        "ok": True,
                        "dim": int(centroid.shape[0]),
                        "centroid_path": str(saved) if saved is not None else None,
                    }
                )
            except Exception as exc:
                _send({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            continue

        variant = str(req.get("variant") or "v1").strip()
        locale = req.get("locale")
        voice = req.get("voice")
        ref_wav = req.get("ref_wav")
        centroid_path = req.get("centroid_path")

        if cmd == "prewarm":
            try:
                cached = pool.prewarm(
                    variant,
                    req.get("text"),
                    locale=locale,
                    voice=voice,
                    ref_wav=ref_wav,
                    centroid_path=centroid_path,
                )
                _send({"ok": True, "cached": cached, "variant": pool.active_variant, "device": device})
            except Exception as exc:
                _send({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            continue

        text = str(req.get("text") or "").strip()
        speed = float(req.get("speed") or 1.0)
        if cmd == "synthesize_stream":
            req_id = str(req.get("req_id") or "").strip()
            if not text:
                try:
                    _validate_zh_tw_locale(locale)
                    _normalize_variant(variant)
                    _reject_reserved_voice(voice)
                except Exception as exc:
                    _clear_cancelled(req_id)
                    _send({"ok": False, "req_id": req_id, "error": f"{type(exc).__name__}: {exc}"})
                    continue
                _clear_cancelled(req_id)
                _send({"ok": True, "type": "done", "req_id": req_id, "cancelled": False})
                continue
            try:
                was_cancelled = False
                for pcm in pool.iter_stream(
                    text,
                    variant=variant,
                    locale=locale,
                    voice=voice,
                    ref_wav=ref_wav,
                    centroid_path=centroid_path,
                    speed=speed,
                ):
                    if _is_cancelled(req_id):
                        was_cancelled = True
                        break
                    raw_pcm = pcm.astype("<f4", copy=False).tobytes()
                    _send(
                        {
                            "ok": True,
                            "type": "chunk",
                            "req_id": req_id,
                            "sample_rate": pool.sample_rate,
                            "num_samples": int(pcm.size),
                        },
                        raw_pcm,
                    )
                    if _is_cancelled(req_id):
                        was_cancelled = True
                        break
                _clear_cancelled(req_id)
                _send({"ok": True, "type": "done", "req_id": req_id, "cancelled": was_cancelled})
            except Exception as exc:
                _clear_cancelled(req_id)
                _send({"ok": False, "req_id": req_id, "error": f"{type(exc).__name__}: {exc}"})
            continue

        if not text:
            try:
                _validate_zh_tw_locale(locale)
                _normalize_variant(variant)
                _reject_reserved_voice(voice)
            except Exception as exc:
                _send({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
                continue
            _send({"ok": True, "sample_rate": pool.sample_rate, "num_samples": 0})
            continue

        try:
            pcm = pool.synthesize(
                text,
                variant=variant,
                locale=locale,
                voice=voice,
                ref_wav=ref_wav,
                centroid_path=centroid_path,
                speed=speed,
            )
            raw_pcm = pcm.astype("<f4", copy=False).tobytes()
            _send(
                {
                    "ok": True,
                    "sample_rate": pool.sample_rate,
                    "num_samples": int(pcm.size),
                },
                raw_pcm,
            )
        except Exception as exc:
            _send({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
