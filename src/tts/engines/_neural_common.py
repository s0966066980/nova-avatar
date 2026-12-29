# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Shared PCM resampling and worker app-error helpers for neural TTS engines."""
from __future__ import annotations

import math

import numpy as np
from scipy.signal import resample_poly

DEFAULT_TARGET_SAMPLE_RATE = 16000


class WorkerAppError(RuntimeError):
    """Application-level error returned by a healthy worker subprocess."""


def resample_pcm(
    samples: np.ndarray,
    src_sr: int,
    target_sr: int = DEFAULT_TARGET_SAMPLE_RATE,
) -> np.ndarray:
    """Resample mono float32 PCM from ``src_sr`` to ``target_sr``."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return np.zeros(0, dtype=np.float32)
    src = int(src_sr)
    dst = int(target_sr)
    if src <= 0 or dst <= 0:
        raise ValueError(f"Invalid sample rate conversion: {src_sr} -> {target_sr}")
    if src == dst:
        return np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32)
    divisor = math.gcd(src, dst)
    up = dst // divisor
    down = src // divisor
    if max(up, down) <= 512:
        out = resample_poly(arr, up, down, padtype="line").astype(np.float32, copy=False)
    else:
        duration = arr.size / float(src)
        out_len = max(1, int(round(duration * dst)))
        x_old = np.linspace(0.0, 1.0, num=arr.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
        out = np.interp(x_new, x_old, arr).astype(np.float32)
    return np.ascontiguousarray(np.clip(out, -1.0, 1.0), dtype=np.float32)


def read_exact(stream, expected_bytes: int, *, label: str = "Worker") -> bytes:
    """Read an exact byte count from a subprocess stdout stream."""
    if expected_bytes <= 0:
        return b""
    buf = bytearray()
    while len(buf) < expected_bytes:
        chunk = stream.read(expected_bytes - len(buf))
        if not chunk:
            raise RuntimeError(f"{label} closed pipe mid-frame")
        buf.extend(chunk)
    return bytes(buf)
