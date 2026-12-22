#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Isolated Chatterbox subprocess worker reading JSON-lines on stdin and writing PCM/WAV."""
from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator
import gc
import importlib.util
import inspect
import io
import json
import os
from pathlib import Path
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
    estimated = cjk_count * 6 + latin_words * 10 + 25
    return max(55, min(360, estimated))


def _resolve_cfm_steps(s3gen_trt_active: bool) -> int | None:
    raw = os.environ.get("NOVA_CHATTERBOX_CFM_STEPS", "").strip()
    if raw:
        try:
            return max(1, min(20, int(raw)))
        except ValueError:
            pass
    return 6 if s3gen_trt_active else None


def _watermark_enabled() -> bool:
    raw = os.environ.get("NOVA_CHATTERBOX_WATERMARK", "0").strip().lower()
    return raw in {"1", "true", "on", "yes"}


def _token_stream_enabled() -> bool:
    raw = os.environ.get("NOVA_CHATTERBOX_TOKEN_STREAM", "0").strip().lower()
    return raw in {"1", "true", "on", "yes"}


_OPENCC_T2S: Any = None


def _normalize_zh_text(text: str) -> str:
    """Convert Traditional Chinese glyphs to Simplified for V3 Cangjie5 tokenization without altering wording."""
    global _OPENCC_T2S
    raw = str(text or "")
    if not raw:
        return raw
    if _OPENCC_T2S is None:
        try:
            from opencc import OpenCC  # type: ignore

            _OPENCC_T2S = OpenCC("t2s")
        except Exception:
            _OPENCC_T2S = False
    if _OPENCC_T2S:
        return _OPENCC_T2S.convert(raw)
    return raw


def _resolve_device() -> str:
    raw = os.environ.get("NOVA_CHATTERBOX_DEVICE", "auto").strip() or "auto"
    if raw.lower() == "auto":
        try:
            import torch

            return "cuda" if torch.cuda.is_available() else "cpu"
        except Exception:
            return "cpu"
    return raw


def _resolve_trt_config() -> tuple[str, Path]:
    """Return ``(trt_mode, trt_dir)`` from environment with safe defaults."""
    mode = os.environ.get("NOVA_CHATTERBOX_TRT_MODE", "auto").strip().lower() or "auto"
    raw_dir = os.environ.get("NOVA_CHATTERBOX_TRT_DIR", "").strip()
    if raw_dir:
        trt_dir = Path(raw_dir).expanduser()
    else:
        trt_dir = Path(__file__).resolve().parents[2] / ".local" / "jetson" / "chatterbox-trt"
    return mode, trt_dir


MULTILINGUAL_T3_FILENAME = "t3_mtl23ls_v3.safetensors"

_MULTILINGUAL_ALLOW_PATTERNS = [
    "ve.pt",
    MULTILINGUAL_T3_FILENAME,
    "s3gen.pt",
    "grapheme_mtl_merged_expanded_v1.json",
    "conds.pt",
    "Cangjie5_TC.json",
]


def _open_protocol_stdout() -> tuple[Any, bool]:
    """Isolate the worker binary IPC stream from any OS FD-1 stdout writes."""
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


def _build_fast_trt_t3_module() -> Any:
    """Build lightweight T3 module containing only embeddings and conditioning layers."""
    import torch
    from torch import nn
    from chatterbox.models.t3.llama_configs import LLAMA_CONFIGS
    from chatterbox.models.t3.modules.cond_enc import T3Cond, T3CondEnc
    from chatterbox.models.t3.modules.learned_pos_emb import LearnedPositionEmbeddings
    from chatterbox.models.t3.modules.t3_config import T3Config
    from transformers import LlamaConfig

    class _FastTRTT3(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.hp = T3Config.multilingual()
            config_dict = LLAMA_CONFIGS[self.hp.llama_config_name]
            self.cfg = LlamaConfig(**config_dict)
            self.is_gpt = False
            self.dim = self.cfg.hidden_size
            self.cond_enc = T3CondEnc(self.hp)
            self.text_emb = nn.Embedding(self.hp.text_tokens_dict_size, self.dim)
            self.speech_emb = nn.Embedding(self.hp.speech_tokens_dict_size, self.dim)
            self.text_pos_emb = LearnedPositionEmbeddings(self.hp.max_text_tokens + 2, self.dim)
            self.speech_pos_emb = LearnedPositionEmbeddings(self.hp.max_speech_tokens + 4, self.dim)

        @property
        def device(self) -> torch.device:
            return self.speech_emb.weight.device

        def prepare_conditioning(self, t3_cond: T3Cond) -> torch.Tensor:
            if t3_cond.cond_prompt_speech_tokens is not None and t3_cond.cond_prompt_speech_emb is None:
                t3_cond.cond_prompt_speech_emb = self.speech_emb(t3_cond.cond_prompt_speech_tokens)
                t3_cond.cond_prompt_speech_emb += self.speech_pos_emb(t3_cond.cond_prompt_speech_tokens)
            return self.cond_enc(t3_cond)

        def prepare_input_embeds(
            self,
            *,
            t3_cond: T3Cond,
            text_tokens: torch.Tensor,
            speech_tokens: torch.Tensor,
            cfg_weight: float = 0.0,
        ) -> tuple[torch.Tensor, int]:
            cond_emb = self.prepare_conditioning(t3_cond)
            text_emb = self.text_emb(text_tokens)
            if cfg_weight > 0.0:
                text_emb[1].zero_()
            speech_emb = self.speech_emb(speech_tokens)
            if self.hp.input_pos_emb == "learned":
                text_emb = text_emb + self.text_pos_emb(text_tokens)
                speech_emb = speech_emb + self.speech_pos_emb(speech_tokens)
            len_cond = cond_emb.size(1)
            if cond_emb.size(0) != text_emb.size(0):
                cond_emb = cond_emb.expand(text_emb.size(0), -1, -1)
            embeds = torch.stack([torch.cat((ce, te, se)) for ce, te, se in zip(cond_emb, text_emb, speech_emb)])
            return embeds, len_cond

        def inference(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("TRT T3 runner required for fast-loaded model")

    return _FastTRTT3()


def _resolve_multilingual_ckpt_dir(mtl_mod: Any, *, local_files_only: bool) -> Path | None:
    repo_id = getattr(mtl_mod, "REPO_ID", None)
    if not repo_id:
        return None
    from huggingface_hub import snapshot_download

    try:
        ckpt_path = snapshot_download(
            repo_id=repo_id,
            repo_type="model",
            revision="main",
            allow_patterns=_MULTILINGUAL_ALLOW_PATTERNS,
            token=os.getenv("HF_TOKEN"),
            local_files_only=local_files_only,
        )
        return Path(ckpt_path)
    except Exception:
        if local_files_only:
            return None
        raise


def _import_chatterbox_trt():
    mod_name = "chatterbox_trt"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    trt_path = Path(__file__).resolve().parent / "chatterbox_trt.py"
    spec = importlib.util.spec_from_file_location(mod_name, trt_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {trt_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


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


def _trim_trailing_noise_and_fade(
    pcm: np.ndarray,
    sample_rate: int,
    *,
    min_keep_ms: int = 120,
    lead_in_ms: int = 20,
    fade_in_ms: int = 8,
    release_ms: int = 45,
    fade_ms: int = 25,
) -> np.ndarray:
    """Trim excess leading/trailing low-RMS silence and apply clean cosine edge fades."""
    arr = np.asarray(pcm, dtype=np.float32)
    min_keep = max(1, int(sample_rate * min_keep_ms / 1000))
    if arr.size < min_keep or sample_rate <= 0:
        return arr

    frame_len = max(1, int(sample_rate * 0.02))
    n_frames = arr.size // frame_len
    if n_frames <= 0:
        return arr
    frames = arr[: n_frames * frame_len].reshape(n_frames, frame_len)
    frame_rms = np.sqrt(np.mean(frames * frames, axis=1))
    peak_rms = float(np.max(frame_rms))
    if peak_rms <= 1e-4:
        return arr

    speech_thresh = max(0.018, peak_rms * 0.06)
    active = np.flatnonzero(frame_rms >= speech_thresh)
    if active.size == 0:
        return arr

    lead_samples = max(0, int(sample_rate * lead_in_ms / 1000))
    keep_start = max(0, int(active[0]) * frame_len - lead_samples)
    release_samples = max(0, int(sample_rate * release_ms / 1000))
    keep_end = min(arr.size, max(keep_start + min_keep, int(active[-1] + 1) * frame_len + release_samples))
    trimmed = arr[keep_start:keep_end].copy()

    if keep_start > 0:
        fade_in_samples = min(trimmed.size, max(1, int(sample_rate * fade_in_ms / 1000)))
        if fade_in_samples > 1:
            fade_in = (0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, fade_in_samples, dtype=np.float32)))).astype(np.float32)
            trimmed[:fade_in_samples] *= fade_in

    fade_samples = min(trimmed.size, max(1, int(sample_rate * fade_ms / 1000)))
    if fade_samples > 1:
        fade = (0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, fade_samples, dtype=np.float32)))).astype(np.float32)
        trimmed[-fade_samples:] *= fade
    return trimmed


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
    max_len = 120 if is_en else 48
    min_len = 30 if is_en else 18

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
        self._default_conds: Any = None
        self._trt_runner: Any = None
        self._s3gen_trt_runner: Any = None
        self._t3_backend: str = "pytorch"
        self._s3gen_backend: str = "pytorch"

    @property
    def active_variant(self) -> str | None:
        return self._active_variant

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    @property
    def t3_backend(self) -> str:
        return self._t3_backend

    @property
    def s3gen_backend(self) -> str:
        return self._s3gen_backend

    def unload(self) -> bool:
        """Unload the active Chatterbox model and release CUDA cache."""
        trt_runner = self._trt_runner
        s3gen_runner = self._s3gen_trt_runner
        self._trt_runner = None
        self._s3gen_trt_runner = None
        self._t3_backend = "pytorch"
        self._s3gen_backend = "pytorch"
        for runner in (trt_runner, s3gen_runner):
            if runner is not None:
                try:
                    runner.close()
                except Exception:
                    pass
        model = self._model
        self._model = None
        self._active_variant = None
        self._warmed_variant = None
        self._prepared_ref_wav = None
        self._default_conds = None
        if model is None and trt_runner is None and s3gen_runner is None:
            return False
        del model, trt_runner, s3gen_runner
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        return True

    def _maybe_attach_trt_runner(self, model: Any) -> None:
        """Attach TensorRT T3 + S3Gen FP16 runners on CUDA when engines exist and offload PyTorch weights."""
        self._trt_runner = None
        self._s3gen_trt_runner = None
        self._t3_backend = "pytorch"
        self._s3gen_backend = "pytorch"
        if not str(self._device).lower().startswith("cuda"):
            return
        trt_mode, trt_dir = _resolve_trt_config()
        try:
            trt_mod = _import_chatterbox_trt()
        except Exception as exc:
            print(
                f"[chatterbox_worker] TRT import failed, falling back to PyTorch: {exc}",
                file=sys.stderr,
                flush=True,
            )
            return

        t3 = getattr(model, "t3", None)
        tfmr = getattr(t3, "tfmr", None)
        if t3 is not None and hasattr(tfmr, "rotary_emb"):
            try:
                paths = trt_mod.resolve_trt_engine_paths(trt_dir, trt_mode)
                if paths is not None:
                    prefill_path, decode_path = paths
                    import torch

                    dev = torch.device(getattr(model, "device", self._device))
                    cos_tab, sin_tab = trt_mod.extract_rope_tables(t3, dev)
                    runner = trt_mod.TensorRTT3Runner(
                        prefill_path,
                        decode_path,
                        cos_tab,
                        sin_tab,
                        t3,
                        device=str(dev),
                    )
                    if hasattr(t3, "patched_model"):
                        del t3.patched_model
                    if hasattr(t3, "tfmr"):
                        del t3.tfmr
                    if hasattr(t3, "speech_head"):
                        del t3.speech_head
                    prec = "q4" if "_q4." in prefill_path.name else "fp16"
                    self._trt_runner = runner
                    self._t3_backend = f"tensorrt_{prec}"
                    print(
                        f"[chatterbox_worker] T3 backend={self._t3_backend} ({prefill_path.name}, {decode_path.name})",
                        file=sys.stderr,
                        flush=True,
                    )
            except Exception as exc:
                print(
                    f"[chatterbox_worker] TRT T3 init failed, falling back to PyTorch: {exc}",
                    file=sys.stderr,
                    flush=True,
                )

        resolve_s3gen = getattr(trt_mod, "resolve_s3gen_trt_engine_path", None)
        s3gen_cls = getattr(trt_mod, "TensorRTS3GenEstimator", None)
        s3gen = getattr(model, "s3gen", None)
        decoder = getattr(getattr(s3gen, "flow", None), "decoder", None)
        if (
            callable(resolve_s3gen)
            and callable(s3gen_cls)
            and decoder is not None
            and hasattr(decoder, "estimator")
            and not bool(getattr(s3gen, "meanflow", False))
        ):
            try:
                s3gen_path = resolve_s3gen(trt_dir, trt_mode)
                if s3gen_path is not None:
                    dev_str = str(getattr(model, "device", self._device))
                    s3gen_runner = s3gen_cls(s3gen_path, device=dev_str)
                    old_est = decoder.estimator
                    decoder.estimator = s3gen_runner
                    del old_est
                    self._s3gen_trt_runner = s3gen_runner
                    self._s3gen_backend = "tensorrt_fp16"
                    print(
                        f"[chatterbox_worker] S3Gen backend={self._s3gen_backend} ({s3gen_path.name})",
                        file=sys.stderr,
                        flush=True,
                    )
            except Exception as exc:
                print(
                    f"[chatterbox_worker] TRT S3Gen init failed, falling back to PyTorch: {exc}",
                    file=sys.stderr,
                    flush=True,
                )

        if self._trt_runner is not None or self._s3gen_trt_runner is not None:
            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass

    def _try_load_multilingual_trt_fast(self, mtl_mod: Any) -> Any | None:
        """Load minimal T3/S3Gen weights + TRT FP16 engines on CUDA, skipping unused PyTorch backbones."""
        if not str(self._device).lower().startswith("cuda"):
            return None
        cls = getattr(mtl_mod, "ChatterboxMultilingualTTS", None)
        if cls is None or not callable(getattr(cls, "from_local", None)) or not hasattr(mtl_mod, "REPO_ID"):
            return None

        trt_mode, trt_dir = _resolve_trt_config()
        try:
            trt_mod = _import_chatterbox_trt()
        except Exception:
            return None
        if not callable(getattr(trt_mod, "compute_rope_tables_from_config", None)):
            return None

        t3_paths = trt_mod.resolve_trt_engine_paths(trt_dir, trt_mode)
        if t3_paths is None:
            return None
        resolve_s3gen = getattr(trt_mod, "resolve_s3gen_trt_engine_path", None)
        s3gen_cls = getattr(trt_mod, "TensorRTS3GenEstimator", None)
        s3gen_path = resolve_s3gen(trt_dir, trt_mode) if callable(resolve_s3gen) else None

        ckpt_dir = _resolve_multilingual_ckpt_dir(mtl_mod, local_files_only=True)
        if ckpt_dir is None:
            ckpt_dir = _resolve_multilingual_ckpt_dir(mtl_mod, local_files_only=False)
        if ckpt_dir is None:
            return None

        t3_runner: Any = None
        s3gen_runner: Any = None
        from time import perf_counter

        t_start = perf_counter()
        try:
            import safetensors.torch as st
            import torch
            from torch import nn
            from chatterbox.models.s3gen import S3Gen
            from chatterbox.models.s3gen import s3gen as s3gen_pkg
            from chatterbox.models.tokenizers import MTLTokenizer
            from chatterbox.models.voice_encoder import VoiceEncoder

            dev = torch.device(self._device)

            ve = VoiceEncoder()
            ve.load_state_dict(torch.load(ckpt_dir / "ve.pt", map_location="cpu", weights_only=True))
            ve.to(dev).eval()

            t3_weights_path = ckpt_dir / MULTILINGUAL_T3_FILENAME
            if not t3_weights_path.is_file():
                t3_weights_path = ckpt_dir / "t3_mtl23ls_v2.safetensors"
            t3 = _build_fast_trt_t3_module()
            with st.safe_open(str(t3_weights_path), framework="pt", device=str(dev)) as sf:
                partial_t3 = {
                    key: sf.get_tensor(key)
                    for key in sf.keys()
                    if not key.startswith("tfmr.")
                    and not key.startswith("speech_head.")
                    and not key.startswith("text_head.")
                }
            t3.load_state_dict(partial_t3, strict=True)
            t3.to(dev).eval()
            del partial_t3

            prefill_path, decode_path = t3_paths
            cos_tab, sin_tab = trt_mod.compute_rope_tables_from_config(t3.hp, dev)
            t3_runner = trt_mod.TensorRTT3Runner(
                prefill_path,
                decode_path,
                cos_tab,
                sin_tab,
                t3,
                device=str(dev),
            )

            use_s3gen_trt = bool(s3gen_path is not None and callable(s3gen_cls))
            if use_s3gen_trt:
                class _StubEstimator(nn.Module):
                    dtype = torch.float16

                orig_est_cls = s3gen_pkg.ConditionalDecoder
                s3gen_pkg.ConditionalDecoder = lambda *a, **kw: _StubEstimator()
                try:
                    s3gen = S3Gen()
                finally:
                    s3gen_pkg.ConditionalDecoder = orig_est_cls

                try:
                    s3_sd = torch.load(ckpt_dir / "s3gen.pt", map_location="cpu", weights_only=True, mmap=True)
                except TypeError:
                    s3_sd = torch.load(ckpt_dir / "s3gen.pt", map_location="cpu", weights_only=True)
                filtered_s3 = {k: v for k, v in s3_sd.items() if not k.startswith("flow.decoder.estimator.")}
                del s3_sd
                s3gen.load_state_dict(filtered_s3, strict=False)
                del filtered_s3
                s3gen.to(dev).eval()
                s3gen_runner = s3gen_cls(s3gen_path, device=str(dev))
                s3gen.flow.decoder.estimator = s3gen_runner
            else:
                s3gen = S3Gen()
                s3gen.load_state_dict(torch.load(ckpt_dir / "s3gen.pt", weights_only=True))
                s3gen.to(dev).eval()

            tokenizer = MTLTokenizer(str(ckpt_dir / "grapheme_mtl_merged_expanded_v1.json"))
            conds = None
            builtin_voice = ckpt_dir / "conds.pt"
            if builtin_voice.exists():
                conds = mtl_mod.Conditionals.load(builtin_voice, map_location=dev).to(dev)

            model = cls.__new__(cls)
            model.sr = getattr(mtl_mod, "S3GEN_SR", DEFAULT_SAMPLE_RATE)
            model.t3 = t3
            model.s3gen = s3gen
            model.ve = ve
            model.tokenizer = tokenizer
            model.device = str(dev)
            model.conds = conds
            if _watermark_enabled():
                import perth

                model.watermarker = perth.PerthImplicitWatermarker()
            else:
                model.watermarker = None

            self._ensure_flow_mask_guard(model)
            prec = "q4" if "_q4." in prefill_path.name else "fp16"
            self._trt_runner = t3_runner
            self._t3_backend = f"tensorrt_{prec}"
            if s3gen_runner is not None:
                self._s3gen_trt_runner = s3gen_runner
                self._s3gen_backend = "tensorrt_fp16"
            else:
                self._s3gen_trt_runner = None
                self._s3gen_backend = "pytorch"
            print(
                f"[chatterbox_worker] Fast TRT load completed in {perf_counter() - t_start:.2f}s "
                f"(T3={self._t3_backend}, S3Gen={self._s3gen_backend})",
                file=sys.stderr,
                flush=True,
            )
            return model
        except Exception as exc:
            for runner in (t3_runner, s3gen_runner):
                if runner is not None:
                    try:
                        runner.close()
                    except Exception:
                        pass
            self._trt_runner = None
            self._s3gen_trt_runner = None
            self._t3_backend = "pytorch"
            self._s3gen_backend = "pytorch"
            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
            print(
                f"[chatterbox_worker] Fast TRT load failed, falling back to full PyTorch: {exc}",
                file=sys.stderr,
                flush=True,
            )
            return None

    def _get_model(self, variant: str) -> Any:
        if self._model is not None and self._active_variant == variant:
            return self._model
        if self._model is not None and self._active_variant != variant:
            self.unload()

        used_fast_trt = False
        with contextlib.redirect_stdout(sys.stderr):
            if variant == "multilingual":
                from chatterbox import mtl_tts as mtl_mod

                model = self._try_load_multilingual_trt_fast(mtl_mod)
                if model is not None:
                    used_fast_trt = True
                else:
                    cls = mtl_mod.ChatterboxMultilingualTTS
                    ckpt_dir = (
                        _resolve_multilingual_ckpt_dir(mtl_mod, local_files_only=True)
                        if callable(getattr(cls, "from_local", None)) and hasattr(mtl_mod, "REPO_ID")
                        else None
                    )
                    if ckpt_dir is not None:
                        try:
                            sig = inspect.signature(cls.from_local)
                            supports_t3_arg = "t3_model" in sig.parameters
                        except (TypeError, ValueError):
                            supports_t3_arg = False
                        if supports_t3_arg:
                            model = cls.from_local(ckpt_dir, self._device, t3_model=MULTILINGUAL_T3_FILENAME)
                        else:
                            model = cls.from_local(ckpt_dir, self._device)
                            v3_path = Path(ckpt_dir) / MULTILINGUAL_T3_FILENAME
                            if v3_path.is_file() and hasattr(model, "t3") and callable(getattr(model.t3, "load_state_dict", None)):
                                from safetensors.torch import load_file as _load_st

                                v3_sd = _load_st(str(v3_path), device=str(self._device))
                                if "model" in v3_sd:
                                    v3_sd = v3_sd["model"][0]
                                model.t3.load_state_dict(v3_sd)
                                model.t3.to(self._device).eval()
                    else:
                        model = cls.from_pretrained(device=self._device)
            else:
                from chatterbox.tts_turbo import ChatterboxTurboTTS

                model = ChatterboxTurboTTS.from_pretrained(device=self._device)

        self._model = model
        self._active_variant = variant
        self._sample_rate = int(getattr(model, "sr", DEFAULT_SAMPLE_RATE) or DEFAULT_SAMPLE_RATE)
        self._prepared_ref_wav = None
        self._default_conds = getattr(model, "conds", None)
        if variant == "multilingual" and not used_fast_trt:
            self._ensure_flow_mask_guard(model)
            self._maybe_attach_trt_runner(model)
        return model

    @staticmethod
    def _ensure_flow_mask_guard(model: Any) -> None:
        """Trim upstream S3Gen flow mask to ``mu`` length when ``finalize=False``."""
        decoder = getattr(getattr(getattr(model, "s3gen", None), "flow", None), "decoder", None)
        if decoder is None or not callable(getattr(decoder, "forward", None)):
            return
        if getattr(decoder, "_nova_mask_guarded", False):
            return
        orig_forward = decoder.forward

        def _guarded_forward(*args: Any, **kwargs: Any):
            mu = kwargs.get("mu") if "mu" in kwargs else (args[0] if len(args) > 0 else None)
            mask = kwargs.get("mask") if "mask" in kwargs else (args[1] if len(args) > 1 else None)
            if (
                mask is not None
                and mu is not None
                and hasattr(mask, "shape")
                and hasattr(mu, "shape")
                and int(mask.shape[-1]) != int(mu.shape[-1])
            ):
                trimmed = mask[..., : int(mu.shape[-1])]
                if "mask" in kwargs:
                    kwargs = dict(kwargs)
                    kwargs["mask"] = trimmed
                else:
                    args = (args[0], trimmed, *args[2:])
            return orig_forward(*args, **kwargs)

        decoder.forward = _guarded_forward
        decoder._nova_mask_guarded = True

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

    def _prepare_text_tokens(self, model: Any, text: str, language_id: str):
        import torch
        import torch.nn.functional as F
        from chatterbox.mtl_tts import punc_norm

        norm_src = _normalize_zh_text(text) if str(language_id or "").lower() == "zh" else text
        norm_text = punc_norm(norm_src)
        text_tokens = model.tokenizer.text_to_tokens(
            norm_text,
            language_id=language_id.lower(),
        ).to(model.device)
        text_tokens = torch.cat([text_tokens, text_tokens], dim=0)
        text_tokens = F.pad(text_tokens, (1, 0), value=model.t3.hp.start_text_token)
        text_tokens = F.pad(text_tokens, (0, 1), value=model.t3.hp.stop_text_token)
        return text_tokens

    def _run_s3gen_flow(
        self,
        model: Any,
        valid_tokens: Any,
        *,
        finalize: bool,
        cfm_steps: int | None,
        noised_mels: Any = None,
    ):
        if noised_mels is not None and hasattr(model.s3gen, "forward"):
            return model.s3gen.forward(
                valid_tokens,
                ref_wav=None,
                ref_sr=None,
                ref_dict=model.conds.gen,
                finalize=finalize,
                skip_vocoder=True,
                n_cfm_timesteps=cfm_steps,
                noised_mels=noised_mels,
            )
        if not finalize or cfm_steps is not None:
            sig = inspect.signature(model.s3gen.flow_inference)
            extra: dict[str, Any] = {}
            if "finalize" in sig.parameters:
                extra["finalize"] = finalize
            if cfm_steps is not None and "n_cfm_timesteps" in sig.parameters:
                extra["n_cfm_timesteps"] = cfm_steps
            if extra:
                return model.s3gen.flow_inference(
                    speech_tokens=valid_tokens,
                    ref_dict=model.conds.gen,
                    **extra,
                )
        return model.s3gen.inference(
            speech_tokens=valid_tokens,
            ref_dict=model.conds.gen,
        )[0]

    def _generate_multilingual_capped(
        self,
        model: Any,
        text: str,
        *,
        language_id: str,
        max_new_tokens: int,
    ) -> Any:
        import torch
        from chatterbox.mtl_tts import drop_invalid_tokens

        text_tokens = self._prepare_text_tokens(model, text, language_id)
        cfm_steps = _resolve_cfm_steps(self._s3gen_trt_runner is not None)
        apply_wm = _watermark_enabled()

        with torch.inference_mode():
            if self._trt_runner is not None:
                speech_tokens, _ = self._trt_runner.inference(
                    t3_cond=model.conds.t3,
                    text_tokens=text_tokens,
                    max_new_tokens=int(max_new_tokens),
                    temperature=0.7,
                    cfg_weight=0.5,
                    repetition_penalty=2.0,
                    min_p=0.05,
                    top_p=1.0,
                )
            else:
                speech_tokens = model.t3.inference(
                    t3_cond=model.conds.t3,
                    text_tokens=text_tokens,
                    max_new_tokens=int(max_new_tokens),
                    temperature=0.7,
                    cfg_weight=0.5,
                    repetition_penalty=2.0,
                    min_p=0.05,
                    top_p=1.0,
                )
            speech_tokens = drop_invalid_tokens(speech_tokens[0]).to(model.device)
            if cfm_steps is not None and hasattr(model.s3gen, "flow_inference") and hasattr(model.s3gen, "hift_inference"):
                mels = self._run_s3gen_flow(model, speech_tokens, finalize=True, cfm_steps=cfm_steps)
                wav, _ = model.s3gen.hift_inference(mels.to(dtype=model.s3gen.dtype), None)
                wav[:, : len(model.s3gen.trim_fade)] *= model.s3gen.trim_fade
            else:
                wav, _ = model.s3gen.inference(
                    speech_tokens=speech_tokens,
                    ref_dict=model.conds.gen,
                )
            wav_np = wav.squeeze(0).detach().cpu().numpy()
            if apply_wm and model.watermarker is not None:
                return model.watermarker.apply_watermark(wav_np, sample_rate=self._sample_rate)
            return wav_np

    def iter_synthesize_chunks(
        self,
        text: str,
        *,
        variant: str = "multilingual",
        locale: str | None = None,
        reference_wav_path: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> Iterator[tuple[np.ndarray, int]]:
        """Yield incremental PCM chunks per clause using overlapped T3->S3Gen token-chunk streaming."""
        resolved_variant, canonical_locale, lang_id = resolve_variant_and_language(variant, locale)
        clauses = split_clauses(canonical_locale, text)
        if not clauses:
            return

        model = self._get_model(resolved_variant)
        ref_wav = str(reference_wav_path or "").strip() or None

        with contextlib.redirect_stdout(sys.stderr):
            has_prepare = hasattr(model, "prepare_conditionals")
            if ref_wav is not None and has_prepare:
                if self._prepared_ref_wav != ref_wav:
                    model.prepare_conditionals(ref_wav)
                    self._prepared_ref_wav = ref_wav
            elif ref_wav is None and self._prepared_ref_wav is not None:
                if self._default_conds is not None:
                    model.conds = self._default_conds
                self._prepared_ref_wav = None

        can_token_stream = (
            _token_stream_enabled()
            and self._trt_runner is not None
            and hasattr(self._trt_runner, "inference_stream")
            and self._supports_capped_multilingual_inference(model, lang_id)
            and hasattr(model.s3gen, "flow_inference")
            and hasattr(model.s3gen, "hift_inference")
        )

        if not can_token_stream:
            for clause in clauses:
                if cancel_check is not None and cancel_check():
                    return
                pcm, sr = self.synthesize(
                    clause,
                    variant=resolved_variant,
                    locale=canonical_locale,
                    reference_wav_path=ref_wav,
                )
                if cancel_check is not None and cancel_check():
                    return
                if pcm.size > 0:
                    yield pcm, sr
            return

        import torch
        from chatterbox.mtl_tts import drop_invalid_tokens

        assert lang_id is not None
        cfm_steps = _resolve_cfm_steps(self._s3gen_trt_runner is not None)
        apply_wm = _watermark_enabled()
        context_mels = 10
        samples_per_mel = max(1, int(self._sample_rate // 50))
        fade_samples = samples_per_mel

        for clause in clauses:
            if cancel_check is not None and cancel_check():
                return
            capped_tokens = estimate_max_new_tokens(clause, canonical_locale)
            text_tokens = self._prepare_text_tokens(model, clause, lang_id)
            max_mel_len = (capped_tokens + 16) * 2
            clause_noise = torch.randn((1, 80, max_mel_len), device=model.device, dtype=model.s3gen.dtype)
            emitted_mels = 0
            prev_tail: np.ndarray | None = None

            with contextlib.redirect_stdout(sys.stderr), torch.inference_mode():
                for sp_toks, is_final, stats in self._trt_runner.inference_stream(
                    t3_cond=model.conds.t3,
                    text_tokens=text_tokens,
                    max_new_tokens=capped_tokens,
                    temperature=0.7,
                    cfg_weight=0.5,
                    repetition_penalty=2.0,
                    min_p=0.05,
                    top_p=1.0,
                    first_chunk_tokens=28,
                    chunk_tokens=40,
                    cancel_check=cancel_check,
                ):
                    if stats.get("cancelled") or (cancel_check is not None and cancel_check()):
                        return
                    if sp_toks.numel() == 0:
                        if is_final:
                            break
                        continue
                    valid_toks = drop_invalid_tokens(sp_toks[0]).to(model.device)
                    n_valid = int(valid_toks.numel())
                    if n_valid == 0:
                        if is_final:
                            break
                        continue
                    if not is_final and n_valid <= 3:
                        continue

                    expected_mels = (n_valid - (0 if is_final else 3)) * 2
                    if expected_mels <= emitted_mels and not is_final:
                        continue
                    if expected_mels > int(clause_noise.shape[-1]):
                        extra = torch.randn(
                            (1, 80, expected_mels - int(clause_noise.shape[-1])),
                            device=model.device,
                            dtype=model.s3gen.dtype,
                        )
                        clause_noise = torch.cat((clause_noise, extra), dim=-1)

                    mels = self._run_s3gen_flow(
                        model,
                        valid_toks,
                        finalize=is_final,
                        cfm_steps=cfm_steps,
                        noised_mels=clause_noise[:, :, :expected_mels],
                    )
                    total_mels = int(mels.shape[-1])
                    if total_mels <= emitted_mels:
                        if is_final:
                            break
                        continue

                    ctx_start = max(0, emitted_mels - context_mels)
                    skip_mels = emitted_mels - ctx_start
                    mels_slice = mels[:, :, ctx_start:].to(dtype=model.s3gen.dtype)
                    wav, _ = model.s3gen.hift_inference(mels_slice, None)
                    if emitted_mels == 0:
                        wav[:, : len(model.s3gen.trim_fade)] *= model.s3gen.trim_fade
                    wav_np = wav.squeeze(0).detach().cpu().numpy()
                    skip_samples = skip_mels * samples_per_mel
                    new_wav = _to_mono_float32(wav_np[skip_samples:] if skip_samples < wav_np.shape[-1] else wav_np[:0])
                    if apply_wm and model.watermarker is not None and new_wav.size > 0:
                        new_wav = _to_mono_float32(model.watermarker.apply_watermark(new_wav, sample_rate=self._sample_rate))

                    emitted_mels = total_mels
                    if new_wav.size == 0:
                        if is_final:
                            break
                        continue

                    if prev_tail is not None and prev_tail.size > 0:
                        n_ov = min(prev_tail.size, new_wav.size, fade_samples)
                        fade_out = (0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, n_ov, dtype=np.float32)))).astype(np.float32)
                        fade_in = 1.0 - fade_out
                        blended_head = prev_tail[-n_ov:] * fade_out + new_wav[:n_ov] * fade_in
                        parts = []
                        if prev_tail.size > n_ov:
                            parts.append(prev_tail[:-n_ov])
                        parts.append(blended_head)
                        if new_wav.size > n_ov:
                            parts.append(new_wav[n_ov:])
                        merged = np.concatenate(parts)
                    else:
                        merged = new_wav

                    if not is_final and merged.size > fade_samples:
                        emit_pcm = merged[:-fade_samples]
                        prev_tail = merged[-fade_samples:].copy()
                    else:
                        emit_pcm = _trim_trailing_noise_and_fade(merged, self._sample_rate) if is_final else merged
                        prev_tail = None

                    if emit_pcm.size > 0:
                        if self._active_variant == resolved_variant:
                            self._warmed_variant = resolved_variant
                        yield emit_pcm, self._sample_rate

                if prev_tail is not None and prev_tail.size > 0 and not (cancel_check is not None and cancel_check()):
                    yield _trim_trailing_noise_and_fade(prev_tail, self._sample_rate), self._sample_rate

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
            elif ref_wav is None and self._prepared_ref_wav is not None:
                if self._default_conds is not None:
                    model.conds = self._default_conds
                self._prepared_ref_wav = None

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
                    gen_text = _normalize_zh_text(text) if lang_id == "zh" else text
                    wav = model.generate(gen_text, language_id=lang_id, **kwargs)
                else:
                    wav = model.generate(text, **kwargs)

        pcm = _trim_trailing_noise_and_fade(_to_mono_float32(wav), self._sample_rate)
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
    out_buf, owns_protocol_fd = _open_protocol_stdout()
    device = _resolve_device()
    pool = _ChatterboxEnginePool(device=device)
    print(f"[chatterbox_worker] device={device}", file=sys.stderr, flush=True)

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
                    was_cancelled = False
                    for pcm, sr in pool.iter_synthesize_chunks(
                        text,
                        variant=variant,
                        locale=locale,
                        reference_wav_path=ref_wav_path,
                        cancel_check=lambda: _is_cancelled(req_id),
                    ):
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
                    if _is_cancelled(req_id):
                        was_cancelled = True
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
    finally:
        if owns_protocol_fd:
            try:
                out_buf.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
