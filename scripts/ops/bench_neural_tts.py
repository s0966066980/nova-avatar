#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Phase 1 Neural TTS benchmark for Chatterbox and BlueMagpie-TTS variants."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import gc
import json
import math
import os
from pathlib import Path
import platform
import resource
import sys
import time
from typing import Any, Callable, Iterable, Mapping, Protocol
import wave

import numpy as np


SUPPORTED_MODELS: tuple[str, ...] = (
    "chatterbox-multilingual",
    "chatterbox-turbo",
    "bluemagpie-v1",
    "bluemagpie-v2",
)

DEFAULT_ZH_SHORT = "您好，歡迎來到桃園機場智慧服務台，請問需要什麼協助？"  # ~26 chars
DEFAULT_ZH_LONG = (
    "今天桃園地區天氣晴朗穩定，預計下午會有短暫微風，"
    "提醒旅客留意航班登機時間與最新閘門公告資訊。"
)  # ~46-60 chars
DEFAULT_EN_SHORT = "Hello! How can I help you today?"
DEFAULT_EN_LONG = (
    "Welcome to our smart service desk. Please let me know your flight number "
    "or destination so I can check the latest gate update for you."
)

MODEL_SPECS: dict[str, dict[str, Any]] = {
    "chatterbox-multilingual": {
        "hf_repo": "ResembleAI/chatterbox",
        "gated": False,
        "language_id": "zh",
        "default_short": "你好，歡迎來到智慧語音導覽服務中心。",
        "default_long": (
            "今天天氣晴朗微風，提醒旅客提前辦理登機手續，並確認登機門號碼與最新航班資訊。"
            "祝您旅途平安愉快！"
        ),
    },
    "chatterbox-turbo": {
        "hf_repo": "ResembleAI/chatterbox-turbo",
        "gated": False,
        "language_id": "en",
        "default_short": "Hello, welcome to Nova!",
        "default_long": (
            "Good morning! Please have your boarding pass ready as we prepare "
            "for boarding at gate twelve in ten minutes."
        ),
    },
    "bluemagpie-v1": {
        "hf_repo": "OpenFormosa/BlueMagpie-TTS",
        "gated": False,
        "language_id": "zh",
        "default_short": "你好，這個 feature 今天就會上線。",
        "default_long": (
            "請確認您的 gate 資訊與登機時間，今天台北與桃園天氣穩定，"
            "如果有任何 check-in 問題歡迎隨時告訴我們。"
        ),
    },
    "bluemagpie-v2": {
        "hf_repo": "OpenFormosa/BlueMagpie-TTS-v2",
        "gated": True,
        "language_id": "zh",
        "default_short": "你好，這個 feature 今天就會上線。",
        "default_long": (
            "請確認您的 gate 資訊與登機時間，今天台北與桃園天氣穩定，"
            "如果有任何 check-in 問題歡迎隨時告訴我們。"
        ),
    },
}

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


@dataclass
class SynthesisOutput:
    """Normalized output returned by a benchmark TTS adapter."""

    audio: np.ndarray
    sample_rate: int
    ttfa_s: float


class ModelAdapter(Protocol):
    """Minimal seam implemented by real and test TTS model adapters."""

    sample_rate: int

    def synthesize(self, text: str) -> SynthesisOutput: ...

    def unload(self) -> None: ...


MemoryProbe = Callable[[str], tuple[float, float]]
AdapterFactory = Callable[[str, str, Path | None], ModelAdapter]


def has_hf_token(env: Mapping[str, str] | None = None) -> bool:
    """Return True when a Hugging Face token is available in env or local cache."""
    source = os.environ if env is None else env
    if source.get("HF_TOKEN") or source.get("HUGGING_FACE_HUB_TOKEN"):
        return True
    if env is not None:
        return False
    token_path = Path.home() / ".cache" / "huggingface" / "token"
    if token_path.is_file() and token_path.read_text(encoding="utf-8").strip():
        return True
    try:
        from huggingface_hub import get_token

        return bool(get_token())
    except Exception:
        return False


def is_gated_auth_error(exc: BaseException) -> bool:
    """Return True if an exception indicates gated Hugging Face auth failure."""
    cls_name = type(exc).__name__.lower()
    if "gated" in cls_name:
        return True
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    if status_code in (401, 403):
        return True
    msg = str(exc).lower()
    return any(marker in msg for marker in _AUTH_ERROR_MARKERS)


def _read_rss_mb() -> float:
    status_file = Path("/proc/self/status")
    if status_file.is_file():
        for line in status_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    return float(parts[1]) / 1024.0
    rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return float(rss_kb) / 1024.0


def _default_memory_probe(device: str) -> tuple[float, float]:
    rss_mb = _read_rss_mb()
    vram_mb = 0.0
    if device == "cuda":
        try:
            import torch

            if torch.cuda.is_available():
                vram_mb = float(torch.cuda.max_memory_allocated()) / (1024.0 * 1024.0)
        except Exception:
            vram_mb = 0.0
    return (round(rss_mb, 2), round(vram_mb, 2))


def _resolve_device(device: str) -> str:
    if device != "auto":
        return device
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def _to_mono_float32(audio: Any) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = np.squeeze(arr)
        if arr.ndim > 1:
            arr = arr.mean(axis=0)
    return np.ascontiguousarray(arr, dtype=np.float32)


def resample_to_16k(audio: np.ndarray, orig_sr: int, target_sr: int = 16000) -> np.ndarray:
    """Resample mono float32 audio to target_sr (default 16 kHz)."""
    mono = _to_mono_float32(audio)
    if mono.size == 0 or orig_sr == target_sr:
        return mono
    try:
        from scipy.signal import resample_poly

        gcd = math.gcd(int(orig_sr), int(target_sr))
        return np.asarray(
            resample_poly(mono, int(target_sr) // gcd, int(orig_sr) // gcd),
            dtype=np.float32,
        )
    except Exception:
        duration = mono.shape[0] / float(orig_sr)
        out_len = max(1, int(round(duration * target_sr)))
        x_old = np.linspace(0.0, 1.0, num=mono.shape[0], endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
        return np.interp(x_new, x_old, mono).astype(np.float32)


def write_wav_16k(path: Path, audio: np.ndarray, orig_sr: int) -> Path:
    """Resample audio to 16 kHz mono PCM-16 WAV and write it to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    resampled = resample_to_16k(audio, orig_sr, target_sr=16000)
    clipped = np.clip(resampled, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm16.tobytes())
    return path


def _release_torch_cache() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
    except Exception:
        pass


class _ChatterboxAdapter:
    def __init__(self, variant: str, device: str, ref_wav: Path | None) -> None:
        self.variant = variant
        self.device = device
        self.ref_wav = ref_wav
        if variant == "chatterbox-multilingual":
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS

            self._model = ChatterboxMultilingualTTS.from_pretrained(device=device)
            self._language_id = "zh"
        else:
            from chatterbox.tts_turbo import ChatterboxTurboTTS

            self._model = ChatterboxTurboTTS.from_pretrained(device=device)
            self._language_id = None
        self.sample_rate = int(getattr(self._model, "sr", 24000))
        if ref_wav is not None and hasattr(self._model, "prepare_conditionals"):
            self._model.prepare_conditionals(str(ref_wav))

    def synthesize(self, text: str) -> SynthesisOutput:
        t0 = time.perf_counter()
        kwargs: dict[str, Any] = {}
        if self.ref_wav is not None:
            kwargs["audio_prompt_path"] = str(self.ref_wav)
        if self._language_id is not None:
            wav = self._model.generate(text, language_id=self._language_id, **kwargs)
        else:
            wav = self._model.generate(text, **kwargs)
        elapsed = time.perf_counter() - t0
        if hasattr(wav, "detach"):
            wav = wav.detach().cpu().numpy()
        return SynthesisOutput(
            audio=_to_mono_float32(wav),
            sample_rate=self.sample_rate,
            ttfa_s=elapsed,
        )

    def unload(self) -> None:
        self._model = None
        _release_torch_cache()


class _BlueMagpieAdapter:
    def __init__(self, variant: str, device: str, ref_wav: Path | None) -> None:
        from huggingface_hub import snapshot_download
        from transformers import PreTrainedTokenizerFast
        from bluemagpie import BlueMagpieModel, speaker_embedding_from_wav

        repo_id = MODEL_SPECS[variant]["hf_repo"]
        model_dir = snapshot_download(repo_id)
        tokenizer = PreTrainedTokenizerFast(tokenizer_file=os.path.join(model_dir, "tokenizer.json"))
        self._model = BlueMagpieModel.from_local(
            model_dir,
            tokenizer=tokenizer,
            training=False,
            device=device,
        )
        self.sample_rate = int(getattr(self._model, "sample_rate", 48000))
        self._centroid = None
        if ref_wav is not None:
            self._centroid = speaker_embedding_from_wav(str(ref_wav), device="cpu")
        else:
            ckpt_table = Path(model_dir) / "checkpoints" / "speaker_centroids.pt"
            if ckpt_table.is_file():
                import torch

                table = torch.load(str(ckpt_table), map_location="cpu", weights_only=True)
                ids = table.get("speaker_ids") or []
                if ids:
                    self._centroid = table["centroids"][0]

    def synthesize(self, text: str) -> SynthesisOutput:
        kwargs: dict[str, Any] = {"target_text": text, "cfg_value": 2.0}
        if self._centroid is not None:
            kwargs["speaker_centroid"] = self._centroid
        t0 = time.perf_counter()
        ttfa: float | None = None
        chunks: list[np.ndarray] = []
        for piece in self._model.generate_streaming(**kwargs):
            if ttfa is None:
                ttfa = time.perf_counter() - t0
            if hasattr(piece, "detach"):
                piece = piece.detach().cpu().numpy()
            chunks.append(_to_mono_float32(piece))
        elapsed = time.perf_counter() - t0
        audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
        return SynthesisOutput(
            audio=audio,
            sample_rate=self.sample_rate,
            ttfa_s=elapsed if ttfa is None else ttfa,
        )

    def unload(self) -> None:
        self._model = None
        self._centroid = None
        _release_torch_cache()


def default_adapter_factory(model_id: str, device: str, ref_wav: Path | None) -> ModelAdapter:
    """Instantiate the real adapter for a supported Neural TTS variant."""
    if model_id in ("chatterbox-multilingual", "chatterbox-turbo"):
        return _ChatterboxAdapter(model_id, device, ref_wav)
    if model_id in ("bluemagpie-v1", "bluemagpie-v2"):
        return _BlueMagpieAdapter(model_id, device, ref_wav)
    raise ValueError(f"Unsupported model: {model_id}")


def _run_case(
    adapter: ModelAdapter,
    *,
    model_id: str,
    case_name: str,
    text: str,
    output_dir: Path | None,
    save_wav: bool,
    device: str,
    memory_probe: MemoryProbe,
) -> tuple[dict[str, Any], float, float]:
    t0 = time.perf_counter()
    out = adapter.synthesize(text)
    synth_time_s = time.perf_counter() - t0
    rss_mb, vram_mb = memory_probe(device)
    duration_s = float(out.audio.size) / float(out.sample_rate) if out.sample_rate > 0 else 0.0
    rtf = (synth_time_s / duration_s) if duration_s > 0.0 else 0.0
    wav_path: str | None = None
    if save_wav and output_dir is not None:
        dest = output_dir / f"{model_id}_{case_name}_16k.wav"
        write_wav_16k(dest, out.audio, out.sample_rate)
        wav_path = str(dest)
    payload = {
        "chars": len(text),
        "audio_duration_s": round(duration_s, 4),
        "synth_time_s": round(synth_time_s, 4),
        "rtf": round(rtf, 4),
        "ttfa_s": round(float(out.ttfa_s), 4),
        "wav_path": wav_path,
    }
    return payload, rss_mb, vram_mb


def _host_metadata() -> dict[str, Any]:
    torch_version: str | None = None
    cuda_available = False
    try:
        import torch

        torch_version = str(torch.__version__)
        cuda_available = bool(torch.cuda.is_available())
    except Exception:
        pass
    return {
        "machine": platform.machine(),
        "python": platform.python_version(),
        "torch_version": torch_version,
        "cuda_available": cuda_available,
    }


def benchmark_models(
    *,
    models: Iterable[str] | None = None,
    device: str = "auto",
    ref_wav: Path | None = None,
    output_dir: Path | None = None,
    save_wav: bool = False,
    short_text: str | None = None,
    long_text: str | None = None,
    adapter_factory: AdapterFactory | None = None,
    env: Mapping[str, str] | None = None,
    memory_probe: MemoryProbe | None = None,
) -> dict[str, Any]:
    """Run Phase 1 benchmarks across requested model variants and return JSON report."""
    selected = list(models) if models is not None else list(SUPPORTED_MODELS)
    for model_id in selected:
        if model_id not in MODEL_SPECS:
            raise ValueError(
                f"Unknown model '{model_id}'. Expected one of {', '.join(SUPPORTED_MODELS)}"
            )

    resolved_device = _resolve_device(device)
    factory = adapter_factory or default_adapter_factory
    probe = memory_probe or _default_memory_probe
    results: list[dict[str, Any]] = []

    for model_id in selected:
        spec = MODEL_SPECS[model_id]
        if spec["gated"] and not has_hf_token(env):
            results.append(
                {
                    "model": model_id,
                    "hf_repo": spec["hf_repo"],
                    "status": "skipped_auth",
                    "reason": (
                        f"Missing HF_TOKEN for gated repo {spec['hf_repo']}; "
                        "accept the model license on Hugging Face and set HF_TOKEN."
                    ),
                    "device": resolved_device,
                    "load_time_s": None,
                    "peak_rss_mb": None,
                    "peak_vram_mb": None,
                    "post_unload_rss_mb": None,
                    "post_unload_vram_mb": None,
                    "short_20": None,
                    "long_60": None,
                }
            )
            continue

        adapter: ModelAdapter | None = None
        try:
            _release_torch_cache()
            t_load = time.perf_counter()
            adapter = factory(model_id, resolved_device, ref_wav)
            load_time_s = time.perf_counter() - t_load
            load_rss, load_vram = probe(resolved_device)

            short_payload, short_rss, short_vram = _run_case(
                adapter,
                model_id=model_id,
                case_name="short",
                text=short_text or spec["default_short"],
                output_dir=output_dir,
                save_wav=save_wav,
                device=resolved_device,
                memory_probe=probe,
            )
            long_payload, long_rss, long_vram = _run_case(
                adapter,
                model_id=model_id,
                case_name="long",
                text=long_text or spec["default_long"],
                output_dir=output_dir,
                save_wav=save_wav,
                device=resolved_device,
                memory_probe=probe,
            )

            peak_rss = max(load_rss, short_rss, long_rss)
            peak_vram = max(load_vram, short_vram, long_vram)

            adapter.unload()
            adapter = None
            post_rss, post_vram = probe(resolved_device)

            results.append(
                {
                    "model": model_id,
                    "hf_repo": spec["hf_repo"],
                    "status": "ok",
                    "reason": None,
                    "device": resolved_device,
                    "load_time_s": round(load_time_s, 4),
                    "peak_rss_mb": round(peak_rss, 2),
                    "peak_vram_mb": round(peak_vram, 2),
                    "post_unload_rss_mb": round(post_rss, 2),
                    "post_unload_vram_mb": round(post_vram, 2),
                    "short_20": short_payload,
                    "long_60": long_payload,
                }
            )
        except Exception as exc:
            if adapter is not None:
                try:
                    adapter.unload()
                except Exception:
                    pass
            if spec["gated"] or is_gated_auth_error(exc):
                status = "skipped_auth" if is_gated_auth_error(exc) else "error"
            else:
                status = "error"
            results.append(
                {
                    "model": model_id,
                    "hf_repo": spec["hf_repo"],
                    "status": status,
                    "reason": f"{type(exc).__name__}: {exc}",
                    "device": resolved_device,
                    "load_time_s": None,
                    "peak_rss_mb": None,
                    "peak_vram_mb": None,
                    "post_unload_rss_mb": None,
                    "post_unload_vram_mb": None,
                    "short_20": None,
                    "long_60": None,
                }
            )

    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "host": _host_metadata(),
        "results": results,
    }


def _fmt_num(val: float | None, suffix: str = "") -> str:
    return "-" if val is None else f"{val:.2f}{suffix}"


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render a human-readable Markdown summary table from a benchmark report."""
    host = report.get("host", {})
    lines = [
        "# Phase 1 Neural TTS Benchmark Report",
        "",
        f"- Generated at: `{report.get('generated_at', '')}`",
        (
            f"- Host: `{host.get('machine', 'unknown')}` | "
            f"Python `{host.get('python', 'unknown')}` | "
            f"PyTorch `{host.get('torch_version') or 'unavailable'}` | "
            f"CUDA `{host.get('cuda_available', False)}`"
        ),
        "",
        (
            "| Model | Status | Load (s) | Peak RSS (MB) | Peak VRAM (MB) | "
            "Post-Unload RSS/VRAM (MB) | 20-char RTF | 60-char RTF | TTFA (s) | Notes |"
        ),
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in report.get("results", []):
        short_case = row.get("short_20") or {}
        long_case = row.get("long_60") or {}
        post_rss = row.get("post_unload_rss_mb")
        post_vram = row.get("post_unload_vram_mb")
        post_str = (
            "-"
            if post_rss is None and post_vram is None
            else f"{_fmt_num(post_rss)} / {_fmt_num(post_vram)}"
        )
        notes = (row.get("reason") or "").replace("|", "\\|")
        lines.append(
            f"| `{row['model']}` | `{row['status']}` | {_fmt_num(row.get('load_time_s'))} | "
            f"{_fmt_num(row.get('peak_rss_mb'))} | {_fmt_num(row.get('peak_vram_mb'))} | "
            f"{post_str} | {_fmt_num(short_case.get('rtf'))} | "
            f"{_fmt_num(long_case.get('rtf'))} | {_fmt_num(short_case.get('ttfa_s'))} | "
            f"{notes or '-'} |"
        )
    lines.append("")
    return "\n".join(lines)


def _parse_models(raw: str) -> list[str]:
    if raw.strip().lower() == "all":
        return list(SUPPORTED_MODELS)
    return [part.strip() for part in raw.split(",") if part.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Benchmark Chatterbox and BlueMagpie-TTS model variants."
    )
    parser.add_argument(
        "--models",
        default="all",
        help="Comma-separated model IDs or 'all' (default: all).",
    )
    parser.add_argument(
        "--device",
        default="auto",
        choices=("auto", "cuda", "cpu"),
        help="Target inference device (default: auto).",
    )
    parser.add_argument(
        "--ref-wav",
        type=Path,
        default=None,
        help="Optional 3-10s reference WAV path for voice cloning.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("outputs/neural-tts-bench"),
        help="Directory for benchmark reports and optional 16 kHz WAV outputs.",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional explicit path for JSON report.",
    )
    parser.add_argument(
        "--md-out",
        type=Path,
        default=None,
        help="Optional explicit path for Markdown report.",
    )
    parser.add_argument(
        "--save-wav",
        action="store_true",
        help="Write resampled 16 kHz mono WAV outputs into --output-dir.",
    )
    parser.add_argument("--short-text", default=None, help="Override short benchmark text.")
    parser.add_argument("--long-text", default=None, help="Override long benchmark text.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any non-auth model benchmark fails with status=error.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    models = _parse_models(args.models)

    output_dir: Path = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    json_out = args.json_out or (output_dir / "bench-report.json")
    md_out = args.md_out or (output_dir / "bench-report.md")

    report = benchmark_models(
        models=models,
        device=args.device,
        ref_wav=args.ref_wav,
        output_dir=output_dir,
        save_wav=args.save_wav,
        short_text=args.short_text,
        long_text=args.long_text,
    )
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_text = render_markdown_report(report)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.write_text(md_text, encoding="utf-8")
    print(md_text)

    if args.strict and any(item["status"] == "error" for item in report["results"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
