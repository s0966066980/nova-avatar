# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Export MuseTalk v1.5 UNet to ONNX, build Jetson FP16/INT8 TensorRT engines, and benchmark.

Example:
  uv run python scripts/ops/build_musetalk_tensorrt.py --all --avatar musetalk_avatar
"""
from __future__ import annotations

import argparse
import gc
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter
from typing import Iterable

import cv2
import numpy as np
import soundfile as sf
import torch
import torch.nn as nn
import torch.nn.functional as F

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.avatars.asset_io import load_avatar_tensors  # noqa: E402
from src.avatars.musetalk.inference_optimization import (  # noqa: E402
    TensorRTTinyVAEDecoder,
    TensorRTUNet,
    TinyVAEDecoder,
)
from src.avatars.musetalk.models.unet import PositionalEncoding  # noqa: E402
from src.avatars.musetalk.models.vae import VAE  # noqa: E402
from src.avatars.musetalk.whisper.audio2feature import Audio2Feature  # noqa: E402


DEFAULT_UNET_CONFIG = REPO_ROOT / "models" / "musetalk" / "musetalkV15" / "musetalk.json"
DEFAULT_UNET_WEIGHTS = REPO_ROOT / "models" / "musetalk" / "musetalkV15" / "unet.pth"
DEFAULT_VAE_DIR = REPO_ROOT / "models" / "sd-vae"
DEFAULT_WHISPER_DIR = REPO_ROOT / "models" / "musetalk" / "whisper"
DEFAULT_JETSON_DIR = REPO_ROOT / ".local" / "jetson"
DEFAULT_TAESD_DIR = DEFAULT_JETSON_DIR / "taesd"
DEFAULT_ONNX_DIR = DEFAULT_JETSON_DIR / "onnx-unet"
DEFAULT_ONNX_PATH = DEFAULT_ONNX_DIR / "musetalk-unet-fp16.onnx"
DEFAULT_ONNX_INT8_DIR = DEFAULT_JETSON_DIR / "onnx-unet-int8"
DEFAULT_ONNX_INT8_PATH = DEFAULT_ONNX_INT8_DIR / "musetalk-unet-int8-qdq.onnx"
DEFAULT_FP16_ENGINE = DEFAULT_JETSON_DIR / "musetalk-unet-fp16.engine"
DEFAULT_INT8_ENGINE = DEFAULT_JETSON_DIR / "musetalk-unet-int8.engine"
DEFAULT_TAESD_ONNX_DIR = DEFAULT_JETSON_DIR / "onnx-taesd"
DEFAULT_TAESD_ONNX_PATH = DEFAULT_TAESD_ONNX_DIR / "musetalk-taesd-fp16.onnx"
DEFAULT_TAESD_ONNX_INT8_DIR = DEFAULT_JETSON_DIR / "onnx-taesd-int8"
DEFAULT_TAESD_ONNX_INT8_PATH = DEFAULT_TAESD_ONNX_INT8_DIR / "musetalk-taesd-int8-qdq.onnx"
DEFAULT_TAESD_FP16_ENGINE = DEFAULT_JETSON_DIR / "musetalk-taesd-fp16.engine"
DEFAULT_TAESD_INT8_ENGINE = DEFAULT_JETSON_DIR / "musetalk-taesd-int8.engine"
DEFAULT_PLOT_PATH = REPO_ROOT / "docs" / "reports" / "musetalk-trt-taesd-comparison-2026-12-22.png"


class _BakedZeroStepUNet(nn.Module):
    """Wrap diffusers UNet2DConditionModel with diffusion step 0 baked for static signature."""

    def __init__(self, unet_model: nn.Module) -> None:
        super().__init__()
        self.unet = unet_model

    def forward(self, sample: torch.Tensor, encoder_hidden_states: torch.Tensor) -> torch.Tensor:
        timestep = torch.zeros((1,), dtype=torch.long, device=sample.device)
        return self.unet(sample, timestep, encoder_hidden_states=encoder_hidden_states).sample


def _load_pytorch_unet(
    device: torch.device,
    *,
    unet_config: Path = DEFAULT_UNET_CONFIG,
    unet_weights: Path = DEFAULT_UNET_WEIGHTS,
) -> tuple[nn.Module, PositionalEncoding]:
    from diffusers import UNet2DConditionModel

    config = json.loads(Path(unet_config).read_text(encoding="utf-8"))
    unet = UNet2DConditionModel(**config)
    weights = torch.load(unet_weights, map_location="cpu", weights_only=True)
    unet.load_state_dict(weights)
    unet = unet.half().to(device).eval()
    unet.requires_grad_(False)
    pe = PositionalEncoding(d_model=384).half().to(device).eval()
    pe.requires_grad_(False)
    return unet, pe


def export_unet_onnx(
    onnx_path: Path = DEFAULT_ONNX_PATH,
    max_batch: int = 8,
    *,
    unet_config: Path = DEFAULT_UNET_CONFIG,
    unet_weights: Path = DEFAULT_UNET_WEIGHTS,
) -> Path:
    from diffusers.models.attention_processor import AttnProcessor

    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in onnx_path.parent.iterdir():
        if stale.is_file():
            stale.unlink()

    device = torch.device("cuda")
    unet, _ = _load_pytorch_unet(device, unet_config=unet_config, unet_weights=unet_weights)
    unet.set_attn_processor(AttnProcessor())
    wrapped = _BakedZeroStepUNet(unet).eval()

    dummy_sample = torch.randn((min(2, max_batch), 8, 32, 32), device=device, dtype=torch.float16)
    dummy_audio = torch.randn((min(2, max_batch), 50, 384), device=device, dtype=torch.float16)

    print(f"[ONNX] Exporting MuseTalk v1.5 UNet (FP16) -> {onnx_path} ...")
    t0 = perf_counter()
    with torch.no_grad():
        torch.onnx.export(
            wrapped,
            (dummy_sample, dummy_audio),
            str(onnx_path),
            dynamo=False,
            export_params=True,
            opset_version=17,
            do_constant_folding=True,
            input_names=["sample", "encoder_hidden_states"],
            output_names=["latent"],
            dynamic_axes={
                "sample": {0: "batch"},
                "encoder_hidden_states": {0: "batch"},
                "latent": {0: "batch"},
            },
        )
    print(f"[ONNX] Done in {perf_counter() - t0:.1f}s ({onnx_path.stat().st_size / 1024**2:.1f} MB)")

    del wrapped, unet, dummy_sample, dummy_audio
    gc.collect()
    torch.cuda.empty_cache()
    return onnx_path


def _extract_audio_16k(video_path: Path) -> np.ndarray | None:
    if not video_path.is_file():
        return None
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav_path = Path(tmp.name)
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(video_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(wav_path),
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size < 1600:
            return None
        samples, sr = sf.read(str(wav_path), dtype="float32")
        if samples.ndim > 1:
            samples = samples.mean(axis=1)
        if sr != 16000 or len(samples) < 3200:
            return None
        return samples
    finally:
        wav_path.unlink(missing_ok=True)


def build_calibration_samples(
    avatar_id: str,
    batch_size: int = 8,
    num_batches: int = 16,
) -> list[tuple[torch.Tensor, torch.Tensor]]:
    """Build real (latent, PE(whisper_chunk)) FP16 GPU batches for INT8 calibration and eval."""
    device = torch.device("cuda")
    avatar_dir = REPO_ROOT / "data" / "avatars" / avatar_id
    latents = load_avatar_tensors(str(avatar_dir / "latents.pt"))
    if not latents:
        raise RuntimeError(f"Avatar {avatar_id} has empty latents.pt")

    pe = PositionalEncoding(d_model=384).half().to(device).eval()
    audio_proc = Audio2Feature(model_path=str(DEFAULT_WHISPER_DIR))

    candidate_media = [
        REPO_ROOT / "result.mp4",
        avatar_dir / "source.mp4",
    ]
    wav: np.ndarray | None = None
    used_source = None
    for media in candidate_media:
        wav = _extract_audio_16k(media)
        if wav is not None and float(np.max(np.abs(wav))) > 0.005:
            used_source = media
            break

    if wav is None:
        print("[Calib] No audible speech track found; generating varied speech-band waveforms")
        rng = np.random.default_rng(2026)
        t = np.linspace(0.0, 8.0, 8 * 16000, dtype=np.float32)
        wav = (
            0.18 * np.sin(2 * np.pi * 190.0 * t)
            + 0.10 * np.sin(2 * np.pi * 430.0 * t)
            + 0.06 * rng.standard_normal(len(t), dtype=np.float32)
        ).astype(np.float32)
    else:
        print(f"[Calib] Extracting real Whisper audio features from {used_source} ({len(wav)/16000:.2f}s)")

    # Encode 1-second slices (enough for 25 video frames each) and stitch features
    feat_parts: list[np.ndarray] = []
    chunk_samples = 30 * 16000
    for off in range(0, min(len(wav), 30 * 16000), chunk_samples):
        seg = wav[off : off + chunk_samples]
        feats = audio_proc.audio2feat(seg)
        n_audio_frames = int((len(seg) / 16000.0) * 50)
        feat_parts.append(feats[: max(1, n_audio_frames)])
    feat_array = np.concatenate(feat_parts, axis=0)

    total_video_frames = max(batch_size * num_batches, len(latents))
    max_vid = max(1, int(len(feat_array) * 25 / 50))
    samples: list[tuple[torch.Tensor, torch.Tensor]] = []
    with torch.no_grad():
        for b in range(num_batches):
            lat_list = [
                latents[(b * batch_size + k) % len(latents)].to(device=device, dtype=torch.float16)
                for k in range(batch_size)
            ]
            lat_b = torch.cat(lat_list, dim=0).contiguous()
            chunks = audio_proc.feature2chunks(
                feature_array=feat_array,
                fps=25,
                batch_size=batch_size,
                start=(b * batch_size) % max_vid,
            )
            aud_t = torch.from_numpy(np.stack(chunks)).to(device=device, dtype=torch.float16)
            aud_pe = pe(aud_t).contiguous()
            samples.append((lat_b, aud_pe))

    del pe, audio_proc
    gc.collect()
    torch.cuda.empty_cache()
    print(f"[Calib] Built {len(samples)} real calibration batches (batch={batch_size}, frames={len(samples)*batch_size})")
    return samples


class _QDQPerTensor(torch.autograd.Function):
    """Identity in PyTorch; emits opset-19 symmetric per-tensor INT8 Q/DQ in ONNX."""

    @staticmethod
    def forward(ctx, x: torch.Tensor, scale: torch.Tensor) -> torch.Tensor:
        return x

    @staticmethod
    def symbolic(g, x, scale):
        zp = g.op("Constant", value_t=torch.tensor(0, dtype=torch.int8))
        q = g.op("QuantizeLinear", x, scale, zp)
        return g.op("DequantizeLinear", q, scale, zp)


class _QDQPerChannel0(torch.autograd.Function):
    """Identity in PyTorch; emits opset-19 symmetric per-output-channel INT8 Q/DQ in ONNX."""

    @staticmethod
    def forward(ctx, x: torch.Tensor, scale: torch.Tensor) -> torch.Tensor:
        return x

    @staticmethod
    def symbolic(g, x, scale):
        n = scale.type().sizes()[0]
        zp = g.op("Constant", value_t=torch.zeros(n, dtype=torch.int8))
        q = g.op("QuantizeLinear", x, scale, zp, axis_i=0)
        return g.op("DequantizeLinear", q, scale, zp, axis_i=0)


class _QDQConv2d(nn.Module):
    def __init__(self, conv: nn.Conv2d, act_scale: torch.Tensor, w_scale: torch.Tensor) -> None:
        super().__init__()
        self.conv = conv
        self.register_buffer("act_scale", act_scale)
        self.register_buffer("w_scale", w_scale)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        xq = _QDQPerTensor.apply(x, self.act_scale)
        wq = _QDQPerChannel0.apply(self.conv.weight, self.w_scale)
        return F.conv2d(
            xq,
            wq,
            self.conv.bias,
            self.conv.stride,
            self.conv.padding,
            self.conv.dilation,
            self.conv.groups,
        )


class _QDQLinear(nn.Module):
    def __init__(self, linear: nn.Linear, act_scale: torch.Tensor, w_scale: torch.Tensor) -> None:
        super().__init__()
        self.linear = linear
        self.register_buffer("act_scale", act_scale)
        self.register_buffer("w_scale", w_scale)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        xq = _QDQPerTensor.apply(x, self.act_scale)
        wq = _QDQPerChannel0.apply(self.linear.weight, self.w_scale)
        return F.linear(xq, wq, self.linear.bias)


def _should_quantize(name: str, mod: nn.Module) -> bool:
    if isinstance(mod, nn.Conv2d):
        if name in {"conv_in", "conv_out"} or mod.out_channels < 16:
            return False
        return True
    if isinstance(mod, nn.Linear):
        if name.startswith("time_embedding") or name.endswith("time_emb_proj"):
            return False
        return mod.out_features >= 16
    return False


def _set_submodule(root: nn.Module, dotted_name: str, new_module: nn.Module) -> None:
    if "." not in dotted_name:
        setattr(root, dotted_name, new_module)
        return
    parent_path, child_name = dotted_name.rsplit(".", 1)
    parent = root.get_submodule(parent_path)
    setattr(parent, child_name, new_module)


def export_unet_int8_qdq_onnx(
    calib_batches: list[tuple[torch.Tensor, torch.Tensor]],
    onnx_path: Path = DEFAULT_ONNX_INT8_PATH,
    max_batch: int = 8,
    *,
    unet_config: Path = DEFAULT_UNET_CONFIG,
    unet_weights: Path = DEFAULT_UNET_WEIGHTS,
) -> Path:
    """Calibrate activations on real frames and export an opset-19 Q/DQ ONNX graph."""
    from diffusers.models.attention_processor import AttnProcessor

    if not calib_batches:
        raise ValueError("INT8 Q/DQ export requires real calibration batches")

    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in onnx_path.parent.iterdir():
        if stale.is_file():
            stale.unlink()

    device = torch.device("cuda")
    unet, _ = _load_pytorch_unet(device, unet_config=unet_config, unet_weights=unet_weights)
    unet.set_attn_processor(AttnProcessor())

    targets = [(name, mod) for name, mod in unet.named_modules() if _should_quantize(name, mod)]
    act_amax: dict[str, float] = {}
    hooks = []

    def _make_hook(mod_name: str):
        def _hook(_mod, inputs):
            x = inputs[0].detach()
            flat = x.abs().reshape(-1)
            step = max(1, flat.numel() // 262144)
            sub = flat[::step].float()
            val = float(torch.quantile(sub, 0.9995).item())
            prev = act_amax.get(mod_name, 0.0)
            if val > prev:
                act_amax[mod_name] = val
        return _hook

    for name, mod in targets:
        hooks.append(mod.register_forward_pre_hook(_make_hook(name)))

    t_zero = torch.zeros((1,), dtype=torch.long, device=device)
    print(f"[Calib] Running PTQ percentile calibration across {len(calib_batches)} batches ({len(targets)} layers)...")
    with torch.no_grad():
        for b_lat, b_aud in calib_batches:
            _ = unet(b_lat, t_zero, encoder_hidden_states=b_aud)
        torch.cuda.synchronize()

    for h in hooks:
        h.remove()

    n_conv, n_lin = 0, 0
    for name, mod in targets:
        amax = max(act_amax.get(name, 1.0), 1e-4)
        act_scale = torch.tensor(amax / 127.0, dtype=torch.float32, device=device).clamp(min=1e-4).half()
        w_abs = mod.weight.detach().abs().float()
        if isinstance(mod, nn.Conv2d):
            w_amax = w_abs.amax(dim=(1, 2, 3)).clamp(min=1e-4)
            w_scale = (w_amax / 127.0).clamp(min=1e-4).half()
            _set_submodule(unet, name, _QDQConv2d(mod, act_scale, w_scale))
            n_conv += 1
        else:
            w_amax = w_abs.amax(dim=1).clamp(min=1e-4)
            w_scale = (w_amax / 127.0).clamp(min=1e-4).half()
            _set_submodule(unet, name, _QDQLinear(mod, act_scale, w_scale))
            n_lin += 1

    print(f"[INT8 Q/DQ] Inserted Q/DQ nodes on {n_conv} Conv2d + {n_lin} Linear layers")
    wrapped = _BakedZeroStepUNet(unet).eval()
    dummy_sample = torch.randn((min(2, max_batch), 8, 32, 32), device=device, dtype=torch.float16)
    dummy_audio = torch.randn((min(2, max_batch), 50, 384), device=device, dtype=torch.float16)

    print(f"[ONNX] Exporting MuseTalk v1.5 INT8 Q/DQ ONNX (opset 19) -> {onnx_path} ...")
    t0 = perf_counter()
    with torch.no_grad():
        torch.onnx.export(
            wrapped,
            (dummy_sample, dummy_audio),
            str(onnx_path),
            dynamo=False,
            export_params=True,
            opset_version=19,
            do_constant_folding=True,
            input_names=["sample", "encoder_hidden_states"],
            output_names=["latent"],
            dynamic_axes={
                "sample": {0: "batch"},
                "encoder_hidden_states": {0: "batch"},
                "latent": {0: "batch"},
            },
        )
    print(f"[ONNX] INT8 Q/DQ export done in {perf_counter() - t0:.1f}s ({onnx_path.stat().st_size / 1024**2:.1f} MB)")

    del wrapped, unet, dummy_sample, dummy_audio
    gc.collect()
    torch.cuda.empty_cache()
    return onnx_path


def build_engine(
    onnx_path: Path,
    engine_path: Path,
    *,
    label: str,
    max_batch: int = 8,
) -> Path:
    import tensorrt as trt

    logger = trt.Logger(trt.Logger.WARNING)
    builder = trt.Builder(logger)
    network = builder.create_network(1 << int(trt.NetworkDefinitionCreationFlag.STRONGLY_TYPED))
    parser = trt.OnnxParser(network, logger)

    if not parser.parse_from_file(str(onnx_path)):
        errors = "\n".join(str(parser.get_error(i)) for i in range(parser.num_errors))
        raise RuntimeError(f"ONNX parse failed for {onnx_path}:\n{errors}")

    config = builder.create_builder_config()
    config.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, 4 * 1024**3)
    config.profiling_verbosity = trt.ProfilingVerbosity.DETAILED

    profile = builder.create_optimization_profile()
    profile.set_shape("sample", (1, 8, 32, 32), (max_batch, 8, 32, 32), (max_batch, 8, 32, 32))
    profile.set_shape("encoder_hidden_states", (1, 50, 384), (max_batch, 50, 384), (max_batch, 50, 384))
    config.add_optimization_profile(profile)

    print(f"[TensorRT] Building {label} engine from {onnx_path.name} -> {engine_path} ...")
    t0 = perf_counter()
    serialized = builder.build_serialized_network(network, config)
    if serialized is None:
        raise RuntimeError(f"TensorRT failed to build {label} engine")
    engine_bytes = bytes(serialized)
    engine_path.parent.mkdir(parents=True, exist_ok=True)
    engine_path.write_bytes(engine_bytes)
    elapsed = perf_counter() - t0

    runtime = trt.Runtime(logger)
    engine = runtime.deserialize_cuda_engine(engine_bytes)
    io_summary = [
        f"{engine.get_tensor_name(i)}:{engine.get_tensor_dtype(engine.get_tensor_name(i))}"
        for i in range(engine.num_io_tensors)
    ]
    info = engine.create_engine_inspector().get_engine_information(trt.LayerInformationFormat.ONELINE)
    int8_layers = sum(1 for line in info.splitlines() if '"Int8"' in line or "Datatype: Int8" in line)
    print(
        f"[TensorRT] Built {engine_path.name} in {elapsed:.1f}s "
        f"({engine_path.stat().st_size / 1024**2:.1f} MB | IO={io_summary} | Int8-refs={int8_layers})"
    )
    del engine, runtime, serialized
    return engine_path


class _TAESDDecoder01(nn.Module):
    """Wrap diffusers DecoderTiny to emit [0, 1] FP16 RGB directly.

    Skips diffusers' trailing ``x.mul(2).sub(1)`` so runtime post-processing
    clamps and quantizes straight to uint8 BGR on GPU without rescaling back.
    """

    def __init__(self, decoder: nn.Module) -> None:
        super().__init__()
        self.layers = decoder.layers

    def forward(self, latents: torch.Tensor) -> torch.Tensor:
        x = torch.tanh(latents / 3.0) * 3.0
        return self.layers(x)


def _load_taesd_decoder(device: torch.device, taesd_dir: Path = DEFAULT_TAESD_DIR) -> nn.Module:
    from diffusers import AutoencoderTiny

    tiny = AutoencoderTiny.from_pretrained(
        str(taesd_dir),
        local_files_only=True,
        torch_dtype=torch.float16,
    ).to(device).eval()
    tiny.requires_grad_(False)
    if tiny.config.scaling_factor != 1.0:
        raise ValueError(f"Expected TAESD scaling_factor=1.0, got {tiny.config.scaling_factor}")
    return _TAESDDecoder01(tiny.decoder).eval()


def export_taesd_onnx(
    onnx_path: Path = DEFAULT_TAESD_ONNX_PATH,
    taesd_dir: Path = DEFAULT_TAESD_DIR,
    max_batch: int = 8,
) -> Path:
    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in onnx_path.parent.iterdir():
        if stale.is_file():
            stale.unlink()

    device = torch.device("cuda")
    decoder = _load_taesd_decoder(device, taesd_dir)
    dummy_latents = torch.randn((min(2, max_batch), 4, 32, 32), device=device, dtype=torch.float16)

    print(f"[ONNX] Exporting TAESD decoder (FP16, [0,1] RGB) -> {onnx_path} ...")
    t0 = perf_counter()
    with torch.no_grad():
        torch.onnx.export(
            decoder,
            (dummy_latents,),
            str(onnx_path),
            dynamo=False,
            export_params=True,
            opset_version=17,
            do_constant_folding=True,
            input_names=["latents"],
            output_names=["rgb"],
            dynamic_axes={
                "latents": {0: "batch"},
                "rgb": {0: "batch"},
            },
        )
    print(f"[ONNX] Done in {perf_counter() - t0:.1f}s ({onnx_path.stat().st_size / 1024**2:.2f} MB)")

    del decoder, dummy_latents
    gc.collect()
    torch.cuda.empty_cache()
    return onnx_path


def _build_predicted_latent_batches(
    avatar_id: str,
    *,
    fp16_engine: Path = DEFAULT_FP16_ENGINE,
    batch_size: int = 8,
    num_batches: int = 16,
) -> list[torch.Tensor]:
    samples = build_calibration_samples(avatar_id, batch_size=batch_size, num_batches=num_batches)
    device = torch.device("cuda")
    t_zero = torch.tensor([0], device=device)
    predictor = TensorRTUNet(None, str(fp16_engine), dtype=torch.float16)
    pred_batches: list[torch.Tensor] = []
    with torch.no_grad():
        for b_lat, b_aud in samples:
            out = predictor(b_lat, t_zero, encoder_hidden_states=b_aud).sample
            pred_batches.append(out.detach().clone())
    del predictor, samples
    gc.collect()
    torch.cuda.empty_cache()
    return pred_batches


def export_taesd_int8_qdq_onnx(
    pred_latent_batches: list[torch.Tensor],
    onnx_path: Path = DEFAULT_TAESD_ONNX_INT8_PATH,
    taesd_dir: Path = DEFAULT_TAESD_DIR,
    max_batch: int = 8,
) -> Path:
    """Calibrate TAESD decoder activations on real UNet latents and export opset-19 Q/DQ ONNX."""
    if not pred_latent_batches:
        raise ValueError("TAESD INT8 Q/DQ export requires real predicted latent batches")

    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in onnx_path.parent.iterdir():
        if stale.is_file():
            stale.unlink()

    device = torch.device("cuda")
    decoder = _load_taesd_decoder(device, taesd_dir)
    convs = [(name, mod) for name, mod in decoder.named_modules() if isinstance(mod, nn.Conv2d)]
    # Exclude first and last Conv2d to protect dynamic range and output color fidelity.
    targets = [(name, mod) for name, mod in convs[1:-1] if mod.out_channels >= 16]

    act_amax: dict[str, float] = {}
    hooks = []

    def _make_hook(mod_name: str):
        def _hook(_mod, inputs):
            x = inputs[0].detach()
            flat = x.abs().reshape(-1)
            step = max(1, flat.numel() // 262144)
            val = float(torch.quantile(flat[::step].float(), 0.9995).item())
            if val > act_amax.get(mod_name, 0.0):
                act_amax[mod_name] = val
        return _hook

    for name, mod in targets:
        hooks.append(mod.register_forward_pre_hook(_make_hook(name)))

    print(f"[Calib] Running TAESD PTQ calibration across {len(pred_latent_batches)} batches ({len(targets)} Conv2d)...")
    with torch.no_grad():
        for b_pred in pred_latent_batches:
            _ = decoder(b_pred)
        torch.cuda.synchronize()
    for h in hooks:
        h.remove()

    for name, mod in targets:
        amax = max(act_amax.get(name, 1.0), 1e-4)
        act_scale = torch.tensor(amax / 127.0, dtype=torch.float32, device=device).clamp(min=1e-4).half()
        w_amax = mod.weight.detach().abs().float().amax(dim=(1, 2, 3)).clamp(min=1e-4)
        w_scale = (w_amax / 127.0).clamp(min=1e-4).half()
        _set_submodule(decoder, name, _QDQConv2d(mod, act_scale, w_scale))

    dummy_latents = torch.randn((min(2, max_batch), 4, 32, 32), device=device, dtype=torch.float16)
    print(f"[ONNX] Exporting TAESD INT8 Q/DQ ONNX (opset 19) -> {onnx_path} ...")
    t0 = perf_counter()
    with torch.no_grad():
        torch.onnx.export(
            decoder,
            (dummy_latents,),
            str(onnx_path),
            dynamo=False,
            export_params=True,
            opset_version=19,
            do_constant_folding=True,
            input_names=["latents"],
            output_names=["rgb"],
            dynamic_axes={
                "latents": {0: "batch"},
                "rgb": {0: "batch"},
            },
        )
    print(f"[ONNX] Done in {perf_counter() - t0:.1f}s ({onnx_path.stat().st_size / 1024**2:.2f} MB)")

    del decoder, dummy_latents
    gc.collect()
    torch.cuda.empty_cache()
    return onnx_path


def build_taesd_engine(
    onnx_path: Path,
    engine_path: Path,
    *,
    label: str,
    max_batch: int = 8,
) -> Path:
    import tensorrt as trt

    logger = trt.Logger(trt.Logger.WARNING)
    builder = trt.Builder(logger)
    network = builder.create_network(1 << int(trt.NetworkDefinitionCreationFlag.STRONGLY_TYPED))
    parser = trt.OnnxParser(network, logger)

    if not parser.parse_from_file(str(onnx_path)):
        errors = "\n".join(str(parser.get_error(i)) for i in range(parser.num_errors))
        raise RuntimeError(f"ONNX parse failed for {onnx_path}:\n{errors}")

    config = builder.create_builder_config()
    config.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, 1 * 1024**3)
    config.profiling_verbosity = trt.ProfilingVerbosity.DETAILED

    profile = builder.create_optimization_profile()
    profile.set_shape("latents", (1, 4, 32, 32), (max_batch, 4, 32, 32), (max_batch, 4, 32, 32))
    config.add_optimization_profile(profile)

    print(f"[TensorRT] Building TAESD {label} engine from {onnx_path.name} -> {engine_path} ...")
    t0 = perf_counter()
    serialized = builder.build_serialized_network(network, config)
    if serialized is None:
        raise RuntimeError(f"TensorRT failed to build TAESD {label} engine")
    engine_bytes = bytes(serialized)
    engine_path.parent.mkdir(parents=True, exist_ok=True)
    engine_path.write_bytes(engine_bytes)
    elapsed = perf_counter() - t0

    runtime = trt.Runtime(logger)
    engine = runtime.deserialize_cuda_engine(engine_bytes)
    io_summary = [
        f"{engine.get_tensor_name(i)}:{engine.get_tensor_dtype(engine.get_tensor_name(i))}"
        for i in range(engine.num_io_tensors)
    ]
    info = engine.create_engine_inspector().get_engine_information(trt.LayerInformationFormat.ONELINE)
    int8_layers = sum(1 for line in info.splitlines() if '"Int8"' in line or "Datatype: Int8" in line)
    print(
        f"[TensorRT] Built {engine_path.name} in {elapsed:.1f}s "
        f"({engine_path.stat().st_size / 1024**2:.2f} MB | IO={io_summary} | Int8-refs={int8_layers})"
    )
    del engine, runtime, serialized
    return engine_path


def _psnr_ssim(img_a: np.ndarray, img_b: np.ndarray) -> tuple[float, float]:
    a = img_a.astype(np.float64)
    b = img_b.astype(np.float64)
    mse = float(np.mean((a - b) ** 2))
    psnr = 99.9 if mse < 1e-10 else 10.0 * np.log10((255.0**2) / mse)

    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    mu_a = cv2.GaussianBlur(a, (11, 11), 1.5)
    mu_b = cv2.GaussianBlur(b, (11, 11), 1.5)
    sigma_a2 = cv2.GaussianBlur(a * a, (11, 11), 1.5) - mu_a * mu_a
    sigma_b2 = cv2.GaussianBlur(b * b, (11, 11), 1.5) - mu_b * mu_b
    sigma_ab = cv2.GaussianBlur(a * b, (11, 11), 1.5) - mu_a * mu_b
    num = (2.0 * mu_a * mu_b + c1) * (2.0 * sigma_ab + c2)
    den = (mu_a * mu_a + mu_b * mu_b + c1) * (sigma_a2 + sigma_b2 + c2)
    ssim = float(np.mean(num / np.maximum(den, 1e-12)))
    return psnr, ssim


def _render_comparison_grid(
    frame_sets: list[tuple[str, list[np.ndarray]]],
    ref_taesd: list[np.ndarray],
    int8_imgs: list[np.ndarray] | None,
    out_path: Path,
) -> None:
    """Create a clean 256px mouth comparison grid (3 frames x N modes + 5x INT8 diff)."""
    n_rows = len(ref_taesd)
    cols = list(frame_sets)
    if int8_imgs is not None:
        diffs = []
        for idx in range(n_rows):
            d = np.clip(np.abs(int8_imgs[idx].astype(np.int16) - ref_taesd[idx].astype(np.int16)) * 5, 0, 255).astype(np.uint8)
            diffs.append(d)
        cols.append(("5x Diff |INT8-FP16|", diffs))

    cell = 256
    pad = 12
    hdr = 38
    w = pad + len(cols) * (cell + pad)
    h = hdr + n_rows * (cell + pad) + pad
    canvas = np.full((h, w, 3), 248, dtype=np.uint8)

    for c_idx, (title, imgs) in enumerate(cols):
        x0 = pad + c_idx * (cell + pad)
        cv2.putText(canvas, title, (x0 + 4, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (15, 23, 42), 2, cv2.LINE_AA)
        for r_idx, img in enumerate(imgs):
            y0 = hdr + r_idx * (cell + pad)
            canvas[y0 : y0 + cell, x0 : x0 + cell] = img
            cv2.rectangle(canvas, (x0, y0), (x0 + cell - 1, y0 + cell - 1), (203, 213, 225), 1)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), canvas)
    print(f"[Plot] Saved side-by-side comparison grid -> {out_path}")


def _measure_resident_vram(
    fp16_engine: Path,
    taesd_fp16_engine: Path,
    taesd_dir: Path,
) -> None:
    """Measure isolated resident GPU memory: legacy PyTorch vs zero-idle TRT vs encoder unload."""
    from src.avatars.musetalk.avatar import load_model
    from src.avatars.musetalk.utils.utils import load_sd_vae_model

    print("\n=== RESIDENT GPU MEMORY COMPARISON (Jetson AGX Orin Unified Memory) ===")
    for label, kwargs in (
        ("Legacy PyTorch (UNet + SD-VAE + Whisper)", {}),
        (
            "TRT-only (TRT UNet + TRT TAESD + Whisper)",
            {
                "unet_engine_path": str(fp16_engine),
                "tiny_vae_engine_path": str(taesd_fp16_engine),
                "tiny_vae_path": str(taesd_dir),
            },
        ),
    ):
        gc.collect()
        torch.cuda.empty_cache()
        free_before, total = torch.cuda.mem_get_info()
        alloc_before = torch.cuda.memory_allocated()
        model = load_model(**kwargs)
        torch.cuda.synchronize()
        free_after, _ = torch.cuda.mem_get_info()
        alloc_after = torch.cuda.memory_allocated()
        delta_alloc_mb = (alloc_after - alloc_before) / 1024**2
        delta_sys_mb = (free_before - free_after) / 1024**2
        print(
            f"  {label:44s} | torch_alloc={delta_alloc_mb:7.1f} MB | "
            f"mem_get_info_used={delta_sys_mb:7.1f} MB (total={total/1024**2:.0f} MB)"
        )
        del model
        gc.collect()
        torch.cuda.empty_cache()

    # Check SD-VAE encoder-only lifecycle (character build latent cache)
    alloc_base = torch.cuda.memory_allocated()
    free_base, _ = torch.cuda.mem_get_info()
    enc_vae = load_sd_vae_model(device=torch.device("cuda"), use_float16=True, encoder_only=True)
    torch.cuda.synchronize()
    enc_alloc_mb = (torch.cuda.memory_allocated() - alloc_base) / 1024**2
    enc_sys_mb = (free_base - torch.cuda.mem_get_info()[0]) / 1024**2
    enc_vae.release()
    del enc_vae
    gc.collect()
    torch.cuda.empty_cache()
    after_rel_mb = (torch.cuda.memory_allocated() - alloc_base) / 1024**2
    print(
        f"  {'SD-VAE Encoder-only (loaded -> released)':44s} | "
        f"loaded={enc_alloc_mb:7.1f} MB (sys {enc_sys_mb:6.1f} MB) -> after_release={after_rel_mb:5.2f} MB"
    )


def benchmark_all(
    avatar_id: str = "musetalk_avatar",
    *,
    fp16_engine: Path = DEFAULT_FP16_ENGINE,
    unet_config: Path = DEFAULT_UNET_CONFIG,
    unet_weights: Path = DEFAULT_UNET_WEIGHTS,
    taesd_dir: Path = DEFAULT_TAESD_DIR,
    taesd_fp16_engine: Path = DEFAULT_TAESD_FP16_ENGINE,
    taesd_int8_engine: Path = DEFAULT_TAESD_INT8_ENGINE,
    plot_path: Path = DEFAULT_PLOT_PATH,
) -> None:
    device = torch.device("cuda")
    eval_batches = build_calibration_samples(avatar_id, batch_size=8, num_batches=4)
    sample_lat, sample_aud = eval_batches[0]
    t_zero = torch.tensor([0], device=device)

    pt_unet, _ = _load_pytorch_unet(device, unet_config=unet_config, unet_weights=unet_weights)
    sd_vae = VAE(model_path=str(DEFAULT_VAE_DIR), use_float16=True)
    tiny_vae = TinyVAEDecoder(sd_vae, str(taesd_dir))

    # Build reference outputs on 3 batches (24 real frames) for exact fidelity checks
    ref_latents: list[torch.Tensor] = []
    ref_sdvae_imgs: list[np.ndarray] = []
    ref_taesd_imgs: list[np.ndarray] = []
    with torch.no_grad():
        for b_lat, b_aud in eval_batches[:3]:
            out_l = pt_unet(b_lat, t_zero, encoder_hidden_states=b_aud).sample
            ref_latents.append(out_l.detach().clone())
            ref_sdvae_imgs.extend(list(sd_vae.decode_latents(out_l)))
            ref_taesd_imgs.extend(list(tiny_vae.decode_latents(out_l)))

    def _run_case(label: str, predictor, decoder, is_ref_pt: bool = False):
        torch.cuda.reset_peak_memory_stats()
        with torch.no_grad():
            for _ in range(3):
                p = predictor(sample_lat, t_zero, encoder_hidden_states=sample_aud).sample
                _ = decoder.decode_latents(p)
            torch.cuda.synchronize()

            t_u8, t_d8, t_tot8 = [], [], []
            for idx in range(15):
                bl, ba = eval_batches[idx % len(eval_batches)]
                torch.cuda.synchronize()
                t0 = perf_counter()
                p = predictor(bl, t_zero, encoder_hidden_states=ba).sample
                torch.cuda.synchronize()
                t1 = perf_counter()
                _ = decoder.decode_latents(p)
                torch.cuda.synchronize()
                t2 = perf_counter()
                t_u8.append((t1 - t0) * 1000.0)
                t_d8.append((t2 - t1) * 1000.0)
                t_tot8.append((t2 - t0) * 1000.0)

            l1, a1 = sample_lat[:1].contiguous(), sample_aud[:1].contiguous()
            t_u1, t_d1 = [], []
            for _ in range(15):
                torch.cuda.synchronize()
                t0 = perf_counter()
                p1 = predictor(l1, t_zero, encoder_hidden_states=a1).sample
                torch.cuda.synchronize()
                t1 = perf_counter()
                _ = decoder.decode_latents(p1)
                torch.cuda.synchronize()
                t2 = perf_counter()
                t_u1.append((t1 - t0) * 1000.0)
                t_d1.append((t2 - t1) * 1000.0)

            maes, rmses = [], []
            decoded_imgs: list[np.ndarray] = []
            for b_idx in range(3):
                bl, ba = eval_batches[b_idx]
                pl = predictor(bl, t_zero, encoder_hidden_states=ba).sample
                diff = (pl - ref_latents[b_idx]).float()
                maes.append(float(diff.abs().mean().item()))
                rmses.append(float(torch.sqrt((diff * diff).mean()).item()))
                decoded_imgs.extend(list(decoder.decode_latents(pl)))

        psnr_sd, ssim_sd = zip(*(_psnr_ssim(d, r) for d, r in zip(decoded_imgs, ref_sdvae_imgs)))
        psnr_td, ssim_td = zip(*(_psnr_ssim(d, r) for d, r in zip(decoded_imgs, ref_taesd_imgs)))
        return {
            "label": label,
            "unet8_ms": float(np.mean(t_u8)),
            "unet8_p95": float(np.percentile(t_u8, 95)),
            "dec8_ms": float(np.mean(t_d8)),
            "dec1_ms": float(np.mean(t_d1)),
            "tot8_ms": float(np.mean(t_tot8)),
            "tot8_p95": float(np.percentile(t_tot8, 95)),
            "per_frame_ms": float(np.mean(t_tot8) / 8.0),
            "fps": float(1000.0 / (np.mean(t_tot8) / 8.0)),
            "unet1_ms": float(np.mean(t_u1)),
            "tot1_ms": float(np.mean(t_u1) + np.mean(t_d1)),
            "vram_alloc_mb": float(torch.cuda.max_memory_allocated() / 1024**2),
            "vram_res_mb": float(torch.cuda.max_memory_reserved() / 1024**2),
            "latent_mae": 0.0 if is_ref_pt else float(np.mean(maes)),
            "latent_rmse": 0.0 if is_ref_pt else float(np.mean(rmses)),
            "psnr_vs_sdvae": float(np.mean(psnr_sd)),
            "ssim_vs_sdvae": float(np.mean(ssim_sd)),
            "psnr_vs_taesd": float(np.mean(psnr_td)),
            "ssim_vs_taesd": float(np.mean(ssim_td)),
            "samples": [decoded_imgs[0], decoded_imgs[9], decoded_imgs[18]],
        }

    results = []
    results.append(_run_case("1. PyTorch FP16 + SD-VAE", pt_unet, sd_vae, is_ref_pt=True))
    results.append(_run_case("2. PyTorch FP16 + TAESD", pt_unet, tiny_vae, is_ref_pt=True))

    trt_fp16 = TensorRTUNet(None, str(fp16_engine), dtype=torch.float16)
    assert not trt_fp16._failed
    results.append(_run_case("3. TRT UNet FP16 + PT TAESD", trt_fp16, tiny_vae))

    trt_taesd_samples = None
    if taesd_fp16_engine.is_file():
        trt_taesd_fp16 = TensorRTTinyVAEDecoder(str(taesd_fp16_engine))
        assert not trt_taesd_fp16._failed
        res_td_fp16 = _run_case("4. TRT UNet+TAESD FP16 (預設)", trt_fp16, trt_taesd_fp16)
        results.append(res_td_fp16)
        trt_taesd_samples = res_td_fp16["samples"]
        del trt_taesd_fp16
        gc.collect()
        torch.cuda.empty_cache()

    taesd_int8_samples = None
    if taesd_int8_engine.is_file():
        trt_taesd_int8 = TensorRTTinyVAEDecoder(str(taesd_int8_engine))
        assert not trt_taesd_int8._failed
        res_td_int8 = _run_case("5. TRT UNet FP16+TAESD INT8", trt_fp16, trt_taesd_int8)
        results.append(res_td_int8)
        taesd_int8_samples = res_td_int8["samples"]
        del trt_taesd_int8
        gc.collect()
        torch.cuda.empty_cache()

    del trt_fp16, pt_unet, sd_vae, tiny_vae, ref_latents, eval_batches
    gc.collect()
    torch.cuda.empty_cache()

    print("\n=== MUSETALK TENSORRT vs PYTORCH COMPARISON (Orin MAXN, batch=8, 25 FPS=40.0ms/f) ===")
    header = (
        f"{'Mode':30s} | {'UNet8':>7s} | {'Dec8':>7s} | {'Dec1':>6s} | {'ms/f':>6s} | {'p95/f':>6s} | "
        f"{'FPS':>5s} | {'b=1':>6s} | {'PSNR(SD)':>8s} | {'SSIM(SD)':>8s} | {'PSNR(TD)':>8s} | {'SSIM(TD)':>8s}"
    )
    print(header)
    print("-" * len(header))
    for r in results:
        print(
            f"{r['label']:30s} | {r['unet8_ms']:7.2f} | {r['dec8_ms']:7.2f} | {r['dec1_ms']:6.2f} | "
            f"{r['per_frame_ms']:6.2f} | {r['tot8_p95']/8.0:6.2f} | {r['fps']:5.1f} | {r['tot1_ms']:6.2f} | "
            f"{r['psnr_vs_sdvae']:8.2f} | {r['ssim_vs_sdvae']:8.4f} | {r['psnr_vs_taesd']:8.2f} | {r['ssim_vs_taesd']:8.4f}"
        )

    # Explicit acceptance gates for TRT TAESD FP16
    td_fp16 = next((r for r in results if r["label"].startswith("4.")), None)
    if td_fp16 is not None:
        psnr_ok = td_fp16["psnr_vs_taesd"] >= 40.0
        ssim_ok = td_fp16["ssim_vs_taesd"] >= 0.995
        print(
            f"\n[Acceptance] TRT TAESD FP16 vs PT TAESD: "
            f"PSNR={td_fp16['psnr_vs_taesd']:.2f} dB (>=40.0: {'PASS' if psnr_ok else 'FAIL'}), "
            f"SSIM={td_fp16['ssim_vs_taesd']:.5f} (>=0.995: {'PASS' if ssim_ok else 'FAIL'})"
        )

    grid_cols = [
        ("PyTorch + SD-VAE", results[0]["samples"]),
        ("PyTorch + TAESD", results[1]["samples"]),
        ("TRT UNet + PT TAESD", results[2]["samples"]),
    ]
    if trt_taesd_samples is not None:
        grid_cols.append(("TRT UNet + TAESD FP16", trt_taesd_samples))
    if taesd_int8_samples is not None:
        grid_cols.append(("TRT UNet + TAESD INT8", taesd_int8_samples))
    _render_comparison_grid(
        grid_cols,
        [ref_taesd_imgs[0], ref_taesd_imgs[9], ref_taesd_imgs[18]],
        taesd_int8_samples,
        plot_path,
    )

    if fp16_engine.is_file() and taesd_fp16_engine.is_file():
        _measure_resident_vram(fp16_engine, taesd_fp16_engine, taesd_dir)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build & benchmark MuseTalk TensorRT engines on Jetson")
    parser.add_argument("--avatar", default="musetalk_avatar")
    parser.add_argument("--weights", default="", help="Custom MuseTalk weights ID under models/musetalk/weights/<id>/")
    parser.add_argument("--max-batch", type=int, default=8)
    parser.add_argument("--export-onnx", action="store_true")
    parser.add_argument("--build-fp16", action="store_true")
    parser.add_argument("--build-int8", action="store_true")
    parser.add_argument("--export-taesd-onnx", action="store_true")
    parser.add_argument("--build-taesd-fp16", action="store_true")
    parser.add_argument("--build-taesd-int8", action="store_true")
    parser.add_argument("--taesd-all", action="store_true")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()

    unet_config = DEFAULT_UNET_CONFIG
    unet_weights = DEFAULT_UNET_WEIGHTS
    unet_onnx_path = DEFAULT_ONNX_PATH
    unet_fp16_engine = DEFAULT_FP16_ENGINE
    unet_int8_onnx_path = DEFAULT_ONNX_INT8_PATH
    unet_int8_engine = DEFAULT_INT8_ENGINE

    if args.weights:
        from src.avatars.weights import weights_files, weights_trt_dir, weights_trt_engine_path

        unet_weights, unet_config = weights_files(args.weights)
        trt_dir = weights_trt_dir(args.weights)
        unet_onnx_path = trt_dir / "onnx-unet" / "musetalk-unet-fp16.onnx"
        unet_fp16_engine = weights_trt_engine_path(args.weights)
        unet_int8_onnx_path = trt_dir / "onnx-unet-int8" / "musetalk-unet-int8-qdq.onnx"
        unet_int8_engine = trt_dir / "musetalk-unet-int8.engine"
        if not any(
            (
                args.export_onnx,
                args.build_fp16,
                args.build_int8,
                args.export_taesd_onnx,
                args.build_taesd_fp16,
                args.build_taesd_int8,
                args.taesd_all,
                args.benchmark,
                args.all,
            )
        ):
            args.export_onnx = args.build_fp16 = True

    if args.all:
        args.export_onnx = args.build_fp16 = args.build_int8 = True
        args.export_taesd_onnx = args.build_taesd_fp16 = True
        args.benchmark = True
    if args.taesd_all:
        args.export_taesd_onnx = args.build_taesd_fp16 = args.benchmark = True

    if args.export_onnx:
        export_unet_onnx(
            unet_onnx_path,
            max_batch=args.max_batch,
            unet_config=unet_config,
            unet_weights=unet_weights,
        )

    if args.build_fp16:
        if not args.export_onnx and not unet_onnx_path.is_file():
            export_unet_onnx(
                unet_onnx_path,
                max_batch=args.max_batch,
                unet_config=unet_config,
                unet_weights=unet_weights,
            )
        build_engine(unet_onnx_path, unet_fp16_engine, label="FP16", max_batch=args.max_batch)

    if args.build_int8:
        calib = build_calibration_samples(args.avatar, batch_size=args.max_batch, num_batches=16)
        export_unet_int8_qdq_onnx(
            calib,
            unet_int8_onnx_path,
            max_batch=args.max_batch,
            unet_config=unet_config,
            unet_weights=unet_weights,
        )
        del calib
        gc.collect()
        torch.cuda.empty_cache()
        build_engine(unet_int8_onnx_path, unet_int8_engine, label="INT8+FP16 Q/DQ", max_batch=args.max_batch)

    if args.export_taesd_onnx:
        export_taesd_onnx(DEFAULT_TAESD_ONNX_PATH, DEFAULT_TAESD_DIR, max_batch=args.max_batch)

    if args.build_taesd_fp16:
        if not DEFAULT_TAESD_ONNX_PATH.is_file():
            export_taesd_onnx(DEFAULT_TAESD_ONNX_PATH, DEFAULT_TAESD_DIR, max_batch=args.max_batch)
        build_taesd_engine(DEFAULT_TAESD_ONNX_PATH, DEFAULT_TAESD_FP16_ENGINE, label="FP16", max_batch=args.max_batch)

    if args.build_taesd_int8:
        if not unet_fp16_engine.is_file():
            raise FileNotFoundError(f"UNet FP16 engine required for TAESD INT8 calibration: {unet_fp16_engine}")
        pred_batches = _build_predicted_latent_batches(
            args.avatar,
            fp16_engine=unet_fp16_engine,
            batch_size=args.max_batch,
            num_batches=16,
        )
        export_taesd_int8_qdq_onnx(pred_batches, DEFAULT_TAESD_ONNX_INT8_PATH, DEFAULT_TAESD_DIR, max_batch=args.max_batch)
        del pred_batches
        gc.collect()
        torch.cuda.empty_cache()
        build_taesd_engine(
            DEFAULT_TAESD_ONNX_INT8_PATH,
            DEFAULT_TAESD_INT8_ENGINE,
            label="INT8+FP16 Q/DQ",
            max_batch=args.max_batch,
        )

    if args.benchmark:
        benchmark_all(
            args.avatar,
            fp16_engine=unet_fp16_engine,
            unet_config=unet_config,
            unet_weights=unet_weights,
        )


if __name__ == "__main__":
    main()
