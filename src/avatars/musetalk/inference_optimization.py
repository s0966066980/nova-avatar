# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Opt-in MuseTalk predictor and approximate decoder adapters."""
import gc
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

import numpy as np
import torch

from src.utils.logging import logger


def _release_cuda_cache() -> None:
    gc.collect()
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _rgb01_to_bgr_uint8(image: torch.Tensor) -> np.ndarray:
    """Convert [N, 3, H, W] RGB in [0, 1] to [N, H, W, 3] uint8 BGR on device."""
    pixels = (
        image.detach()
        .float()
        .clamp(0.0, 1.0)
        .mul_(255.0)
        .round_()
        .to(torch.uint8)
        .permute(0, 2, 3, 1)
        .flip(-1)
        .contiguous()
    )
    return pixels.cpu().numpy()


def _import_tensorrt():
    # Bindings may be installed separately to use Jetson's system runtime.
    try:
        import tensorrt as trt
    except ImportError:
        import tensorrt_bindings as trt
    return trt


class TinyVAEDecoder:
    """Use an explicitly selected local TAESD decoder with optional lazy fallback.

    TAESD accepts the already-scaled SD latents produced by MuseTalk's UNet.
    Dividing by the original VAE's scaling factor would change its contract.
    This is an approximate decoder, not numerically equivalent to the VAE.
    """
    def __init__(self, original, model_path, *, device=None, dtype=None, fallback_loader=None):
        from diffusers import AutoencoderTiny

        self.original = original
        self._fallback_loader = fallback_loader
        if device is None:
            device = (
                original.vae.device
                if original is not None
                else torch.device("cuda" if torch.cuda.is_available() else "cpu")
            )
        device = torch.device(device)
        if dtype is None:
            dtype = (
                original.vae.dtype
                if original is not None
                else (torch.float16 if device.type == "cuda" else torch.float32)
            )
        self.tiny = AutoencoderTiny.from_pretrained(
            str(Path(model_path).expanduser()),
            local_files_only=True,
            torch_dtype=dtype,
        ).to(device).eval()
        self.tiny.requires_grad_(False)
        if self.tiny.config.scaling_factor != 1.0:
            raise ValueError("Tiny decoder must accept scaled SD latents")
        self._lock = Lock()
        self._failed = False

    def __getattr__(self, name):
        original = self.__dict__.get("original")
        if original is not None:
            return getattr(original, name)
        raise AttributeError(name)

    @property
    def has_live_sd_vae_encoder(self) -> bool:
        return self.original is not None and getattr(self.original, "vae", None) is not None

    def _resolve_fallback(self):
        if self.original is None and self._fallback_loader is not None:
            self.original = self._fallback_loader()
        if self.original is None:
            raise RuntimeError("Tiny VAE failed and no fallback decoder is available")
        return self.original

    @torch.no_grad()
    def decode_latents(self, latents):
        with self._lock:
            if not self._failed:
                try:
                    image = self.tiny.decode(latents).sample
                    if tuple(image.shape) != (latents.shape[0], 3, 256, 256):
                        raise ValueError("Tiny decoder must output 256px RGB faces")
                    return _rgb01_to_bgr_uint8(image.float() * 0.5 + 0.5)
                except Exception as exc:
                    self._failed = True
                    self.tiny = None
                    _release_cuda_cache()
                    logger.warning("Tiny VAE disabled; using fallback decoder: %s", exc)
            return self._resolve_fallback().decode_latents(latents)


class TensorRTTinyVAEDecoder:
    """FP16 TensorRT TAESD decoder with GPU-side uint8 BGR post-processing.

    Engine contract:
      - input  ``latents``: FP16 [N, 4, 32, 32] (already scaled SD latents)
      - output ``rgb``:     FP16 [N, 3, 256, 256] in [0, 1]
    """
    def __init__(self, engine_path, *, original=None, fallback_loader=None):
        trt = _import_tensorrt()

        self.original = original
        self._fallback_loader = fallback_loader
        self._logger = trt.Logger(trt.Logger.WARNING)
        self._runtime = trt.Runtime(self._logger)
        self._engine = self._runtime.deserialize_cuda_engine(Path(engine_path).read_bytes())
        if self._engine is None or self._engine.num_io_tensors != 2:
            raise ValueError("TAESD engine must have exactly latents and rgb tensors")
        for name, mode in (
            ("latents", trt.TensorIOMode.INPUT),
            ("rgb", trt.TensorIOMode.OUTPUT),
        ):
            if self._engine.get_tensor_dtype(name) != trt.float16:
                raise ValueError(f"TAESD engine tensor {name} must use FP16")
            if self._engine.get_tensor_mode(name) != mode:
                raise ValueError(f"Unexpected TAESD tensor mode: {name}")
        self._context = self._engine.create_execution_context()
        if self._context is None:
            raise ValueError("Unable to create TAESD execution context")
        self._lock = Lock()
        self._stream = None
        self._failed = False
        self._verified_zero_timestep = None

    def __getattr__(self, name):
        original = self.__dict__.get("original")
        if original is not None:
            return getattr(original, name)
        raise AttributeError(name)

    @property
    def has_live_sd_vae_encoder(self) -> bool:
        original = self.__dict__.get("original")
        if original is None:
            return False
        if hasattr(original, "has_live_sd_vae_encoder"):
            return bool(original.has_live_sd_vae_encoder)
        return getattr(original, "vae", None) is not None

    def _release_engine(self) -> None:
        had_engine = any(
            getattr(self, attr, None) is not None
            for attr in ("_context", "_engine", "_runtime")
        )
        self._context = None
        self._engine = None
        self._runtime = None
        if had_engine:
            _release_cuda_cache()

    def _resolve_fallback(self):
        if self.original is None:
            loader = getattr(self, "_fallback_loader", None)
            if loader is not None:
                self.original = loader()
        if self.original is None:
            raise RuntimeError("TensorRT TAESD failed and no fallback decoder is available")
        return self.original

    @torch.no_grad()
    def decode_latents(self, latents):
        with self._lock:
            if not self._failed:
                try:
                    if latents.device.type != "cuda" or latents.dtype != torch.float16:
                        raise ValueError("TAESD engine requires CUDA FP16 latents")
                    if latents.ndim != 4 or tuple(latents.shape[1:]) != (4, 32, 32):
                        raise ValueError(f"Unexpected TAESD input shape: {tuple(latents.shape)}")
                    inputs = latents.contiguous()
                    if not self._context.set_input_shape("latents", tuple(inputs.shape)):
                        raise ValueError("TAESD batch is outside the engine profile")
                    expected = (inputs.shape[0], 3, 256, 256)
                    if tuple(self._context.get_tensor_shape("rgb")) != expected:
                        raise ValueError(f"Unexpected TAESD output shape: {expected}")
                    output = torch.empty(expected, device=inputs.device, dtype=torch.float16)
                    self._context.set_tensor_address("latents", inputs.data_ptr())
                    self._context.set_tensor_address("rgb", output.data_ptr())
                    if self._stream is None:
                        self._stream = torch.cuda.Stream(device=inputs.device)
                    self._stream.wait_stream(torch.cuda.current_stream(inputs.device))
                    with torch.cuda.stream(self._stream):
                        if not self._context.execute_async_v3(self._stream.cuda_stream):
                            raise RuntimeError("TAESD engine execution failed")
                        # Convert to uint8 BGR on GPU before D2H (4x smaller transfer);
                        # .cpu().numpy() synchronizes the private stream before returning.
                        return _rgb01_to_bgr_uint8(output)
                except Exception as exc:
                    if self._stream is not None:
                        self._stream.synchronize()
                    self._failed = True
                    self._release_engine()
                    logger.warning("TensorRT TAESD disabled; using fallback decoder: %s", exc)
            return self._resolve_fallback().decode_latents(latents)


class TensorRTUNet(torch.nn.Module):
    """Single-step MuseTalk predictor with optional lazy original-model fallback.

    Engine inputs: FP16 sample [N,8,32,32], encoder_hidden_states [N,50,384].
    Output: FP16 latent [N,4,32,32]. The zero diffusion step is baked in.
    """
    def __init__(self, original, engine_path, *, dtype=torch.float16, fallback_loader=None):
        super().__init__()
        trt = _import_tensorrt()

        self.original = original
        self._dtype = original.dtype if original is not None else dtype
        self._fallback_loader = fallback_loader
        self._logger = trt.Logger(trt.Logger.WARNING)
        self._runtime = trt.Runtime(self._logger)
        self._engine = self._runtime.deserialize_cuda_engine(Path(engine_path).read_bytes())
        if self._engine is None or self._engine.num_io_tensors != 3:
            raise ValueError("UNet engine must have sample, encoder_hidden_states and latent")
        for name, mode in (
            ("sample", trt.TensorIOMode.INPUT),
            ("encoder_hidden_states", trt.TensorIOMode.INPUT),
            ("latent", trt.TensorIOMode.OUTPUT),
        ):
            if self._engine.get_tensor_dtype(name) != trt.float16:
                raise ValueError(f"UNet engine tensor {name} must use FP16")
            if self._engine.get_tensor_mode(name) != mode:
                raise ValueError(f"Unexpected UNet tensor mode: {name}")
        self._context = self._engine.create_execution_context()
        if self._context is None:
            raise ValueError("Unable to create UNet execution context")
        self._lock = Lock()
        self._stream = None
        self._failed = False
        self._verified_zero_timestep = None

    @property
    def dtype(self):
        return self.original.dtype if self.original is not None else getattr(self, "_dtype", torch.float16)

    def _release_engine(self) -> None:
        had_engine = any(
            getattr(self, attr, None) is not None
            for attr in ("_context", "_engine", "_runtime")
        )
        if hasattr(self, "_context"):
            self._context = None
        if hasattr(self, "_engine"):
            self._engine = None
        if hasattr(self, "_runtime"):
            self._runtime = None
        if had_engine:
            _release_cuda_cache()

    @torch.no_grad()
    def forward(self, sample, timestep, encoder_hidden_states, **kwargs):
        with self._lock:
            if not self._failed:
                try:
                    if kwargs.keys() - {"return_dict"}:
                        raise ValueError("UNet engine does not implement optional conditioning")
                    if isinstance(timestep, torch.Tensor):
                        ts_key = (id(timestep), timestep._version, timestep.data_ptr(), tuple(timestep.shape))
                        if self._verified_zero_timestep != ts_key:
                            if float(timestep) != 0:
                                raise ValueError("UNet engine only implements diffusion step zero")
                            self._verified_zero_timestep = ts_key
                    elif float(timestep) != 0:
                        raise ValueError("UNet engine only implements diffusion step zero")
                    if sample.device.type != "cuda" or sample.dtype != torch.float16:
                        raise ValueError("UNet engine requires CUDA FP16 samples")
                    if encoder_hidden_states.device != sample.device or encoder_hidden_states.dtype != sample.dtype:
                        raise ValueError("UNet feature device/dtype must match samples")
                    n = sample.shape[0]
                    if tuple(sample.shape) != (n, 8, 32, 32) or tuple(encoder_hidden_states.shape) != (n, 50, 384):
                        raise ValueError("Unexpected MuseTalk UNet input shape")
                    inputs = {
                        "sample": sample.contiguous(),
                        "encoder_hidden_states": encoder_hidden_states.contiguous(),
                    }
                    for name, tensor in inputs.items():
                        if not self._context.set_input_shape(name, tuple(tensor.shape)):
                            raise ValueError("UNet batch is outside the engine profile")
                    if tuple(self._context.get_tensor_shape("latent")) != (n, 4, 32, 32):
                        raise ValueError("Unexpected UNet output shape")
                    output = torch.empty((n, 4, 32, 32), device=sample.device, dtype=sample.dtype)
                    for name, tensor in {**inputs, "latent": output}.items():
                        self._context.set_tensor_address(name, tensor.data_ptr())
                    if self._stream is None:
                        self._stream = torch.cuda.Stream(device=sample.device)
                    caller_stream = torch.cuda.current_stream(sample.device)
                    self._stream.wait_stream(caller_stream)
                    if not self._context.execute_async_v3(self._stream.cuda_stream):
                        raise RuntimeError("UNet engine execution failed")
                    # Chain caller stream to private stream without stalling CPU;
                    # record_stream keeps inputs/output alive until TRT completes.
                    for tensor in inputs.values():
                        tensor.record_stream(self._stream)
                    output.record_stream(self._stream)
                    caller_stream.wait_stream(self._stream)
                    return (output,) if kwargs.get("return_dict") is False else SimpleNamespace(sample=output)
                except Exception as exc:
                    if self._stream is not None:
                        self._stream.synchronize()
                    self._failed = True
                    self._release_engine()
                    logger.warning("TensorRT UNet disabled; using original predictor: %s", exc)
                    if self.original is None:
                        loader = getattr(self, "_fallback_loader", None)
                        if loader is None:
                            raise
                        self.original = loader()
            if self.original is None:
                loader = getattr(self, "_fallback_loader", None)
                if loader is None:
                    raise RuntimeError("TensorRT UNet failed and no fallback predictor is available")
                self.original = loader()
            return self.original(sample, timestep, encoder_hidden_states=encoder_hidden_states, **kwargs)
