#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Export fine-tuned Matcha-TTS checkpoint to sherpa-onnx ONNX bundle."""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path
from typing import Any

import onnx
import torch

from lexicon_utils import build_merged_lexicon
from matcha_arch import ensure_matcha_import_path, load_sherpa_checkpoint

_REPO_ROOT = Path(__file__).resolve().parents[2]


class _MatchaOnnxWrapper(torch.nn.Module):
    def __init__(
        self,
        model: torch.nn.Module,
        num_ode_steps: int = 3,
        noise_scale_factor: float = 1.0,
    ) -> None:
        super().__init__()
        self.model = model
        self.num_ode_steps = int(num_ode_steps)
        self.noise_scale_factor = float(noise_scale_factor)

    def forward(
        self,
        x: torch.Tensor,
        x_length: torch.Tensor,
        noise_scale: torch.Tensor,
        length_scale: torch.Tensor,
    ) -> torch.Tensor:
        out = self.model.synthesise(
            x=x,
            x_lengths=x_length,
            n_timesteps=self.num_ode_steps,
            temperature=noise_scale.squeeze(0) * self.noise_scale_factor,
            length_scale=length_scale.squeeze(0),
        )
        return out["mel"]


def _attach_sherpa_metadata(onnx_path: Path, num_ode_steps: int) -> None:
    model = onnx.load(str(onnx_path))
    meta = {
        "model_type": "matcha-tts",
        "language": "chinese English",
        "voice": "zh en-us",
        "n_speakers": "1",
        "sample_rate": "16000",
        "version": "1",
        "pad_id": "0",
        "use_eos_bos": "1",
        "num_ode_steps": str(num_ode_steps),
        "model_author": "nova-avatar-distilled",
    }
    existing = {p.key: p for p in model.metadata_props}
    for k, v in meta.items():
        if k in existing:
            existing[k].value = v
        else:
            prop = model.metadata_props.add()
            prop.key = k
            prop.value = v
    onnx.save(model, str(onnx_path))


def _verify_sherpa_onnx_bundle(out_dir: Path) -> None:
    try:
        import sherpa_onnx
    except ImportError:
        print("[warn] sherpa_onnx not installed in current Python; verify with .venv/bin/python")
        return

    fsts = [str(out_dir / n) for n in ("phone-zh.fst", "date-zh.fst", "number-zh.fst") if (out_dir / n).is_file()]
    tts = sherpa_onnx.OfflineTts(
        sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                matcha=sherpa_onnx.OfflineTtsMatchaModelConfig(
                    acoustic_model=str(out_dir / "model.onnx"),
                    vocoder=str(out_dir / "vocos-16khz-univ.onnx"),
                    lexicon=str(out_dir / "lexicon.txt"),
                    tokens=str(out_dir / "tokens.txt"),
                ),
                num_threads=4,
                provider="cpu",
                debug=False,
            ),
            rule_fsts=",".join(fsts),
            max_num_sentences=0,
        )
    )
    for text in (
        "你好，歡迎使用 Nova Avatar 語音合成系統。",
        "今天台北氣溫二十六度，感謝您的收看。",
        "Welcome to Nova Avatar.",
    ):
        audio = tts.generate(text, sid=0, speed=1.0)
        assert len(audio.samples) > 0 and audio.sample_rate == 16000, f"Verification failed on {text}"
        print(f"[verify OK] {text!r} -> {len(audio.samples)/audio.sample_rate:.2f}s @ {audio.sample_rate}Hz")


def _extract_state_dict(raw: Any) -> dict[str, torch.Tensor]:
    if isinstance(raw, dict) and "model_state_dict" in raw:
        state = raw["model_state_dict"]
    elif isinstance(raw, dict) and "state_dict" in raw:
        state = raw["state_dict"]
    elif isinstance(raw, dict):
        state = raw
    else:
        raise ValueError("Unsupported checkpoint format for WiSE-FT interpolation")
    return {str(k).removeprefix("model."): v for k, v in state.items()}


def interpolate_state_dict(
    ft_state: dict[str, torch.Tensor],
    base_state: dict[str, torch.Tensor],
    alpha: float,
) -> tuple[dict[str, torch.Tensor], int]:
    """Uniform WiSE-FT linear interpolation: alpha * ft + (1 - alpha) * base on matching float tensors."""
    alpha_f = float(alpha)
    if not (0.0 < alpha_f <= 1.0):
        raise ValueError(f"base_soup_alpha must be in (0, 1], got {alpha_f}")
    if alpha_f >= 1.0:
        return dict(ft_state), 0

    merged: dict[str, torch.Tensor] = {}
    blended = 0
    for key, ft_val in ft_state.items():
        base_val = base_state.get(key)
        if (
            torch.is_tensor(ft_val)
            and torch.is_tensor(base_val)
            and ft_val.is_floating_point()
            and base_val.is_floating_point()
            and ft_val.shape == base_val.shape
        ):
            mixed = alpha_f * ft_val.detach().float() + (1.0 - alpha_f) * base_val.detach().to(
                device=ft_val.device, dtype=torch.float32
            )
            merged[key] = mixed.to(dtype=ft_val.dtype)
            blended += 1
        else:
            merged[key] = ft_val
    return merged, blended


def apply_base_weight_soup(
    model: torch.nn.Module,
    base_ckpt: Path | None,
    alpha: float,
) -> int:
    """Apply uniform WiSE-FT interpolation with `base_ckpt` in place on `model`."""
    alpha_f = float(alpha)
    if not (0.0 < alpha_f <= 1.0):
        raise ValueError(f"base_soup_alpha must be in (0, 1], got {alpha_f}")
    if alpha_f >= 1.0 or base_ckpt is None:
        return 0
    base_path = Path(base_ckpt)
    if not base_path.is_file():
        return 0

    raw_base = torch.load(str(base_path), map_location="cpu")
    base_state = _extract_state_dict(raw_base)
    merged, blended = interpolate_state_dict(model.state_dict(), base_state, alpha_f)
    if blended > 0:
        model.load_state_dict(merged, strict=True)
    return blended


def write_bundle_metadata(
    output_dir: Path,
    *,
    ckpt: Path,
    num_ode_steps: int,
    teacher: str = "",
    voice: str = "",
    license_tag: str = "",
    non_commercial: bool = False,
    base_soup_alpha: float = 1.0,
    noise_scale_factor: float = 1.0,
) -> dict[str, Any]:
    """Write training_metadata.json and optional NOTICE-NON-COMMERCIAL.txt into an exported bundle."""
    output_dir.mkdir(parents=True, exist_ok=True)
    teacher_norm = str(teacher or "").strip().lower()
    is_non_commercial = bool(non_commercial or teacher_norm == "edgetts")
    if teacher_norm == "edgetts":
        resolved_license = "Research / Non-commercial"
    elif is_non_commercial:
        resolved_license = str(license_tag or "").strip() or "Research / Non-commercial"
    else:
        resolved_license = str(license_tag or "").strip() or "Apache-2.0 Pipeline · Check Model Terms"

    metadata: dict[str, Any] = {
        "slug": output_dir.name,
        "teacher": teacher_norm,
        "voice": str(voice or "").strip(),
        "license_tag": resolved_license,
        "non_commercial": is_non_commercial,
        "num_ode_steps": int(num_ode_steps),
        "base_soup_alpha": float(base_soup_alpha),
        "noise_scale_factor": float(noise_scale_factor),
        "ckpt": str(ckpt),
        "created_at": time.time(),
    }
    (output_dir / "training_metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    notice_path = output_dir / "NOTICE-NON-COMMERCIAL.txt"
    if is_non_commercial:
        source_desc = (
            f"Microsoft Edge-TTS ({metadata['voice'] or 'unspecified'})"
            if teacher_norm == "edgetts"
            else (metadata["voice"] or teacher_norm or "non-commercial teacher")
        )
        notice_path.write_text(
            (
                "Classification: Research / Non-commercial\n"
                f"Teacher source: {source_desc}\n\n"
                "This distilled Matcha-TTS checkpoint and ONNX bundle were trained using\n"
                "non-commercial teacher audio and are restricted to Research / Non-commercial\n"
                "use only. Commercial redistribution or production commercial deployment is prohibited.\n"
            ),
            encoding="utf-8",
        )

    return metadata


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ckpt",
        type=Path,
        default=Path(".local/matcha-train/best.pt"),
        help="Trained checkpoint or base pytorch_model_sherpa.bin",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("models/tts/zh-tw-custom"),
    )
    parser.add_argument(
        "--base-ckpt",
        type=Path,
        default=None,
        help="Optional base Matcha checkpoint for uniform WiSE-FT interpolation before export",
    )
    parser.add_argument(
        "--base-soup-alpha",
        type=float,
        default=1.0,
        help="WiSE-FT weight on fine-tuned model in (0, 1]; 1.0 disables base blending",
    )
    parser.add_argument("--num-ode-steps", type=int, default=3)
    parser.add_argument(
        "--noise-scale-factor",
        type=float,
        default=1.0,
        help="Multiplier baked into ONNX noise_scale input before CFM sampling in (0, 2.0]",
    )
    parser.add_argument("--skip-verify", action="store_true")
    parser.add_argument(
        "--write-metadata",
        action="store_true",
        help="Write training_metadata.json (and NOTICE-NON-COMMERCIAL.txt when non-commercial)",
    )
    parser.add_argument("--teacher", default="", help="Optional teacher tag (e.g. edgetts, cosyvoice)")
    parser.add_argument("--voice", default="", help="Optional teacher voice or prompt identifier")
    parser.add_argument("--license-tag", default="", help="Optional license classification tag")
    parser.add_argument(
        "--non-commercial",
        action="store_true",
        help="Mark bundle as Research / Non-commercial and write NOTICE-NON-COMMERCIAL.txt",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if not (0.0 < float(args.base_soup_alpha) <= 1.0):
        raise ValueError(f"--base-soup-alpha must be in (0, 1], got {args.base_soup_alpha}")
    if not (0.0 < float(args.noise_scale_factor) <= 2.0):
        raise ValueError(f"--noise-scale-factor must be in (0, 2.0], got {args.noise_scale_factor}")

    ensure_matcha_import_path()
    model = load_sherpa_checkpoint(args.ckpt).eval().cpu()
    effective_soup_alpha = 1.0
    if float(args.base_soup_alpha) < 1.0:
        if args.base_ckpt is not None and args.base_ckpt.is_file():
            blended = apply_base_weight_soup(model, args.base_ckpt, args.base_soup_alpha)
            if blended > 0:
                effective_soup_alpha = float(args.base_soup_alpha)
                print(
                    f"[soup] Applied WiSE-FT interpolation (alpha={effective_soup_alpha:.2f}, "
                    f"base={args.base_ckpt}, blended={blended} tensors)"
                )
        else:
            print(
                f"[warn] --base-soup-alpha={args.base_soup_alpha} requested without an existing --base-ckpt; "
                "exporting unblended checkpoint"
            )
    wrapper = _MatchaOnnxWrapper(
        model,
        num_ode_steps=args.num_ode_steps,
        noise_scale_factor=args.noise_scale_factor,
    ).eval()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = args.output_dir / "model.onnx"

    x = torch.tensor([[0, 120, 0, 250, 0, 310, 0]], dtype=torch.long)
    x_len = torch.tensor([x.shape[1]], dtype=torch.long)
    noise_scale = torch.tensor([0.667], dtype=torch.float32)
    length_scale = torch.tensor([1.0], dtype=torch.float32)

    with torch.no_grad():
        torch.onnx.export(
            wrapper,
            (x, x_len, noise_scale, length_scale),
            str(onnx_path),
            dynamo=False,
            opset_version=17,
            input_names=["x", "x_length", "noise_scale", "length_scale"],
            output_names=["mel"],
            dynamic_axes={
                "x": {0: "N", 1: "L"},
                "x_length": {0: "N"},
                "mel": {0: "N", 2: "T"},
            },
        )
    _attach_sherpa_metadata(onnx_path, args.num_ode_steps)

    base_assets = _REPO_ROOT / "models/tts/matcha-icefall-zh-en"
    for name in ("vocos-16khz-univ.onnx", "tokens.txt", "phone-zh.fst", "date-zh.fst", "number-zh.fst"):
        src = base_assets / name
        if src.is_file():
            shutil.copy2(src, args.output_dir / name)

    build_merged_lexicon(
        base_assets / "lexicon.txt",
        args.output_dir / "tokens.txt",
        out_path=args.output_dir / "lexicon.txt",
    )

    if args.write_metadata:
        write_bundle_metadata(
            args.output_dir,
            ckpt=args.ckpt,
            num_ode_steps=args.num_ode_steps,
            teacher=args.teacher,
            voice=args.voice,
            license_tag=args.license_tag,
            non_commercial=args.non_commercial,
            base_soup_alpha=effective_soup_alpha,
            noise_scale_factor=float(args.noise_scale_factor),
        )

    print(f"Exported Matcha ONNX bundle -> {args.output_dir}")
    if not args.skip_verify:
        _verify_sherpa_onnx_bundle(args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
