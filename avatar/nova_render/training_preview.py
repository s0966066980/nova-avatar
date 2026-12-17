# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Compare a training checkpoint against its original 25 Hz MuseTalk clip."""

import time
import wave
from importlib import import_module
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import torch

from nova_render.feathertalk import FeatherAssets, FrameFiles, predict_frame
from nova_render.training_render import FPS, encode_video, source_indices


def predict_frames(folder, frames, features, indices):
    api = import_module("feathertalk.inference")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = api.load_model(str(folder / "checkpoints" / "last.pth"), device)

    assets = FeatherAssets(frames, model)
    return (
        predict_frame(api, device, assets, idx, features, pos)
        for pos, idx in enumerate(indices)
    )


def _movie(folder: Path, seconds: int, filename: str, control=lambda: "") -> dict:
    root = folder / "idle"
    frames = FrameFiles(root, sum(1 for _ in (root / "full_body_img").glob("*.jpg")))
    indices = source_indices(len(frames), FPS, seconds * FPS)
    features = np.load(folder / "dataset" / "aud_hu.npy", mmap_mode="c")
    if len(features) < len(indices) - 2:
        raise ValueError("音訊特徵長度不足，請重新執行前處理")
    with TemporaryDirectory(dir=folder) as temp:
        audio = Path(temp) / "sample.wav"
        with (
            wave.open(str(folder / "audio.wav"), "rb") as src,
            wave.open(str(audio), "wb") as dst,
        ):
            dst.setparams(src.getparams())
            dst.writeframes(src.readframes(seconds * 16000))

        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        predictions = predict_frames(folder, frames, features, indices)
        started = time.monotonic()
        first = next(predictions)
        first_ms = (time.monotonic() - started) * 1000
        encode_video(folder / filename, chain([first], predictions), first.shape, audio, control)
        return {
            "feather_fps": len(indices) / (time.monotonic() - started),
            "feather_first_frame_ms": first_ms,
            "feather_vram_mb": torch.cuda.max_memory_allocated() / 2**20,
        }


def preview(folder: Path, options: dict, epoch: int) -> None:
    _movie(folder, min(options["seconds"], 5), f"preview-{epoch}.mp4")


def compare(folder: Path, options: dict, control=lambda: "") -> dict:
    return _movie(folder, options["seconds"], "feather.mp4", control)
