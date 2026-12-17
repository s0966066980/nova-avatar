# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Offline MuseTalk rendering on the 25 Hz FeatherTalk video clock."""

import math
import subprocess
import time
import wave
from itertools import chain
from pathlib import Path

import cv2
import numpy as np

from nova_core.utils.avatar_ids import is_safe_avatar_id
from nova_render.catalog import avatars_root, detect_avatar_type

FPS = 25


def source_indices(count: int, fps: float, length: int | None = None) -> list[int]:
    """One forward pass for deployment, or an exact length mirrored sequence."""
    if count < 2 or not math.isfinite(fps) or fps <= 0:
        raise ValueError("人物原片的影格數或幀率無效")
    size = max(2, round(count * FPS / fps))
    forward = [round(i * (count - 1) / (size - 1)) for i in range(size)]
    if length is None:
        return forward
    cycle = forward + forward[::-1]
    return [cycle[i % len(cycle)] for i in range(length)]


def _source_fps(root: Path) -> float:
    source = next(root.glob("source.*"), None)
    if source is None:
        return FPS  # Legacy avatars only retained the extracted frames.
    capture = cv2.VideoCapture(str(source))
    try:
        return capture.get(cv2.CAP_PROP_FPS)
    finally:
        capture.release()


def encode_video(output: Path, frames, shape, audio: Path | None = None, control=lambda: ""):
    height, width = shape[:2]
    tmp = output.with_suffix(".partial.mp4")
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(FPS),
        "-i",
        "-",
    ]
    if audio:
        cmd.extend(["-i", str(audio), "-c:a", "aac", "-b:a", "96k"])
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "16",
            "-preset",
            "veryfast",
            "-movflags",
            "+faststart",
            str(tmp),
        ]
    )
    try:
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
            with process.stdin as pipe:
                for frame in frames:
                    if control():
                        raise InterruptedError
                    if frame.shape != shape:
                        raise ValueError("人物素材影格大小不一致")
                    pipe.write(np.ascontiguousarray(frame))
            if process.wait():
                raise RuntimeError("影片編碼失敗，請檢查 ffmpeg 和剩餘磁碟空間")
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)


def _predictions(renderer, samples, indices):
    import torch

    model = renderer.unet.model
    device = renderer.unet.device
    batch_size = renderer.batch_size
    # Keep overlapping context on both sides, below Whisper's 30 second limit.
    window = 28 * FPS
    for start in range(0, len(indices), window):
        left = max(0, start - FPS)
        right = start + window + FPS
        features = renderer.audio_processor.audio2feat(
            samples[left * 640 : right * 640]
        )
        for pos in range(start, min(start + window, len(indices)), batch_size):
            batch = indices[pos : min(start + window, pos + batch_size)]
            chunks = renderer.audio_processor.feature2chunks(
                features, FPS, len(batch), start=pos - left
            )
            audio = torch.as_tensor(np.stack(chunks), device=device, dtype=model.dtype)
            latent = torch.cat([renderer.input_latent_list_cycle[i] for i in batch])
            result = model(
                latent.to(device=device, dtype=model.dtype),
                renderer.timesteps,
                encoder_hidden_states=renderer.pe(audio),
            )
            for i, face in zip(
                batch, renderer.vae.decode_latents(result.sample), strict=True
            ):
                yield renderer.paste_back_frame(face, i)


def render_video(config, folder: Path, options: dict, control=lambda: "") -> dict:
    avatar_id = options["avatar_id"]
    if not is_safe_avatar_id(avatar_id):
        raise ValueError("MuseTalk 人物素材 ID 無效")
    root = avatars_root() / avatar_id
    if (
        root.is_symlink()
        or detect_avatar_type(root) != "musetalk"
        or any(p.is_symlink() for p in root.rglob("*"))
    ):
        raise ValueError("找不到有效的 MuseTalk 人物素材")
    audio = folder / "audio.wav"
    length = int(options["seconds"] * FPS)
    with wave.open(str(audio), "rb") as wav:
        if (
            wav.getframerate(),
            wav.getnchannels(),
            wav.getsampwidth(),
            wav.getnframes(),
        ) != (16000, 1, 2, length * 640):
            raise ValueError("需要符合指定秒數的 16 kHz 單聲道 PCM16 語音")
        samples = (
            np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(
                np.float32
            )
            / 32768
        )

    import torch
    from nova_render.musetalk.avatar import MuseTalkAvatar, load_avatar, load_model

    fps = _source_fps(root)
    with torch.inference_mode():
        assets = load_avatar(avatar_id)
        frames = assets[0]
        if any(len(asset) != len(frames) for asset in assets) or any(
            f is None for f in frames
        ):
            raise ValueError("MuseTalk 人物素材影格不完整")
        idle = (frames[i] for i in source_indices(len(frames), fps))
        encode_video(folder / "idle.mp4", idle, frames[0].shape, control=control)
        indices = source_indices(len(frames), fps, length)
        renderer = MuseTalkAvatar(config, load_model(), assets)
        started = time.monotonic()
        predictions = _predictions(renderer, samples, indices)
        first = next(predictions)
        first_ms = (time.monotonic() - started) * 1000
        encode_video(
            folder / "train.mp4", chain([first], predictions), first.shape, audio, control
        )
        return {
            "fps": length / (time.monotonic() - started),
            "first_frame_ms": first_ms,
            "vram_mb": torch.cuda.max_memory_allocated() / 2**20,
        }
