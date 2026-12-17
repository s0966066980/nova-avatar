# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""FeatherTalk's windowed audio and face inference on Nova's live media tracks."""
from __future__ import annotations

import logging
from collections import deque
from copy import copy
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from queue import Queue
from threading import Condition, Event, RLock, Thread
from time import monotonic
from typing import Any

import cv2
import numpy as np
import torch

from nova_core.utils.avatar_ids import is_safe_avatar_id
from nova_core.utils.paths import get_models_dir
from nova_render.base import BaseAvatar, put_until_quit
from nova_render.catalog import _read_avatar_info, avatars_root, stays_inside

logger = logging.getLogger(__name__)

FPS = 25
PCM_PER_PICTURE = 2
PCM_CHUNK = 320
FUTURE_PICTURES = 10
HISTORY_PICTURES = 20
START_BUFFER_SECONDS = FUTURE_PICTURES / FPS
MAX_PENDING_PCM = 100


@dataclass
class FeatherModel:
    api: Any
    audio_api: Any
    encoder: Any
    device: torch.device


def load_model() -> FeatherModel:
    api = import_module("feathertalk.inference")
    audio_api = import_module("feathertalk.data_utils.feather_hubert.feather_hubert")
    device = audio_api.get_best_device()
    weights = get_models_dir() / "feathertalk" / "feather_hubert.pth"
    return FeatherModel(api, audio_api, audio_api.load_feather_hubert(weights, device), device)


@dataclass
class FrameFiles:
    root: Path
    count: int

    def __len__(self) -> int:
        return self.count

    def __getitem__(self, index: int) -> np.ndarray:
        path = self.root / "full_body_img" / f"{index}.jpg"
        image = cv2.imread(str(path))
        if image is None:
            raise ValueError(f"無法讀取 FeatherTalk 角色影格：{path}")
        return image


@dataclass
class FeatherAssets:
    frames: FrameFiles
    visual: Any
    idle_motion: bool = False

    def __post_init__(self):
        # Precompute geometry during asset loading, outside live handoffs.
        self.transition = idle_transition(self.frames) if self.idle_motion else None


def idle_transition(frames: FrameFiles):
    """Build a moving mouth mask from FeatherTalk's 110-point landmarks."""
    from nova_render.musetalk.mouth_continuity import MouthContinuityController

    # The controller uses source frames only for their shape. Share one
    # reference instead of keeping the entire decoded idle movie in RAM.
    reference = frames[0]
    height, width = reference.shape[:2]
    boxes = []
    for idx in range(len(frames)):
        path = frames.root / "landmarks" / f"{idx}.lms"
        points = np.loadtxt(path, dtype=np.float32)
        if points.shape != (110, 2) or not np.isfinite(points).all():
            raise ValueError("待機素材需提供 FeatherTalk 的 110 點臉部關鍵點")
        x, y, w, h = cv2.boundingRect(points[90:])
        cx, cy = x + w // 2, y + h // 2
        boxes.append((max(0, cx - w), max(0, cy - w // 2),
                      min(width, cx + w), min(height, cy + w // 2)))
    mask = np.zeros((64, 128), np.uint8)
    cv2.ellipse(mask, (64, 32), (60, 30), 0, 0, 360, 255, -1)
    return MouthContinuityController(
        [reference] * len(frames), [mask] * len(frames), boxes,
        gap_grace_frames=0, opening_frames=2, settling_frames=4,
    )


def load_avatar(avatar_id: str, model: FeatherModel | None = None) -> FeatherAssets:
    if not is_safe_avatar_id(avatar_id):
        raise ValueError("FeatherTalk 角色 ID 無效")
    root = avatars_root() / avatar_id
    if root.is_symlink():
        raise ValueError("FeatherTalk 角色目錄必須位於 Nova Avatar 的角色資料夾內")
    files = [
        root / "avator_info.json",
        root / "last.pth",
        root / "full_body_img",
        root / "landmarks",
        *(root / "full_body_img").glob("*.jpg"),
        *(root / "landmarks").glob("*.lms"),
    ]
    if not stays_inside(root, *files):
        raise ValueError("FeatherTalk 角色檔案必須位於該角色資料夾內")
    images = {path.stem for path in (root / "full_body_img").glob("*.jpg")}
    landmarks = {path.stem for path in (root / "landmarks").glob("*.lms")}
    if len(images) < 2 or images != {str(index) for index in range(len(images))} or images != landmarks:
        raise ValueError("FeatherTalk 角色需要成對且連續編號的影格與關鍵點")
    if model is None:
        api = import_module("feathertalk.inference")
        device = import_module("feathertalk.data_utils.feather_hubert.feather_hubert").get_best_device()
    else:
        api, device = model.api, model.device
    visual = api.load_model(str(root / "last.pth"), device)
    idle_motion = _read_avatar_info(root).get("idle_motion") is True
    return FeatherAssets(FrameFiles(root, len(images)), visual, idle_motion)


def turn_key(eventpoint: dict | None) -> tuple:
    return ((eventpoint or {}).get("turn_id"), (eventpoint or {}).get("generation"))


class StreamingPCM:
    """Bounded 20 ms PCM input with a rolling, turn-scoped lookahead window."""

    def __init__(self, parent: FeatherTalkRenderer) -> None:
        self.parent = parent
        self.lock = Condition()
        self.pending: deque = deque()
        self.history: deque = deque(maxlen=HISTORY_PICTURES * PCM_PER_PICTURE)
        self.first_pending_at: float | None = None
        self.playing = False
        self.closed = False
        self.key: tuple | None = None
        self.silence = np.zeros(PCM_CHUNK, np.float32)

    def put_audio_frame(self, samples: np.ndarray, eventpoint: dict) -> bool:
        with self.lock:
            while not self.closed and self.parent.accepts_media(eventpoint, "avatar_audio_enqueue"):
                if len(self.pending) < MAX_PENDING_PCM:
                    if not self.pending:
                        self.first_pending_at = monotonic()
                    self.pending.append((samples, eventpoint))
                    return True
                self.lock.wait(0.02)
        return False

    def flush_talk(self) -> None:
        with self.lock:
            self.pending.clear()
            self.history.clear()
            self.first_pending_at = None
            self.playing = False
            self.key = None
            self.lock.notify_all()

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self.lock.notify_all()

    def take(self) -> tuple[list, np.ndarray | None, int]:
        with self.lock:
            while self.pending and not self.parent.accepts_media(
                self.pending[0][1], "avatar_audio_consume"
            ):
                self.pending.popleft()
                self.lock.notify_all()
            idle = (self.silence, 1, None)
            if not self.pending:
                self.playing = False
                self.history.clear()
                self.key = None
                return [idle, idle], None, 0

            key = turn_key(self.pending[0][1])
            if key != self.key:
                self.key = key
                self.history.clear()
                self.playing = False

            context = []
            for samples, eventpoint in self.pending:
                if (
                    turn_key(eventpoint) != key
                    or not self.parent.accepts_media(eventpoint, "avatar_audio_consume")
                ):
                    break
                context.append(samples)
                if len(context) >= (FUTURE_PICTURES + 1) * PCM_PER_PICTURE:
                    break
            if not context:
                return [idle, idle], None, 0
            if (
                not self.playing
                and len(context) < (FUTURE_PICTURES + 1) * PCM_PER_PICTURE
                and len(context) == len(self.pending)
                and monotonic() - (self.first_pending_at or 0.0) < START_BUFFER_SECONDS
            ):
                return [idle, idle], None, 0

            index = len(self.history) // PCM_PER_PICTURE
            batch = []
            for _ in range(min(PCM_PER_PICTURE, len(context))):
                samples, eventpoint = self.pending.popleft()
                batch.append((samples, 0, eventpoint))
            batch.extend([idle] * (PCM_PER_PICTURE - len(batch)))
            if len(context) % PCM_PER_PICTURE:
                context.append(self.silence)
            waveform = np.concatenate([*self.history, *context])
            self.history.extend(item[0] for item in batch)
            self.playing = True
            self.lock.notify_all()
            return batch, waveform, index


@torch.inference_mode()
def predict_frame(api, device, assets: FeatherAssets, idx: int, features: np.ndarray, index: int) -> np.ndarray:
    """Render one pose from live or precomputed FeatherHuBERT features."""
    image = assets.frames[idx]
    landmark = assets.frames.root / "landmarks" / f"{idx}.lms"
    visual, face, bbox, size = api.prepare_model_input(image, str(landmark), device)
    context = api.face_utils.gather_audio_window(
        features, index, half_window=assets.visual.audio_half_window
    )
    audio = api.face_utils.reshape_audio_feat(
        context, raw_hubert=assets.visual.raw_hubert_audio
    ).unsqueeze(0).to(device)
    prediction = (assets.visual(visual, audio)[0].permute(1, 2, 0) * 255).clamp(0, 255)
    api.paste_prediction(image, prediction.byte().cpu().numpy(), face, bbox, size)
    return image


class FeatherTalkRenderer(BaseAvatar):
    """Couple each predicted 25 FPS picture to its two Nova PCM frames."""

    result_poll_seconds = 0.05

    def __init__(self, config: Any, model: FeatherModel, assets: FeatherAssets) -> None:
        super().__init__(config)
        if self.chunk != PCM_CHUNK:
            raise ValueError("FeatherTalk 需要 16 kHz、每幀 20 ms 的 PCM")
        self.model = model
        self._assets_lock = RLock()
        self._asset_epoch = 0
        self.res_frame_queue: Queue = Queue(maxsize=2)
        self.audio_stream = StreamingPCM(self)
        self._install_assets(assets)

    def _install_assets(self, assets: FeatherAssets) -> None:
        # The mask cache is shared, but each session advances its own state.
        self._mouth_continuity = copy(assets.transition)
        self.assets = assets
        self.frame_list_cycle = assets.frames
        self.picker = self.model.api.FramePicker(len(assets.frames))
        self._cursor = 0

    def bind_profile(self, config: Any, assets: FeatherAssets) -> None:
        from nova_render.catalog import avatar_uses_green_screen

        with self._assets_lock:
            self.flush_talk()
            config.sessionid = self.sessionid
            self.config = config
            self._green_screen = avatar_uses_green_screen(config.model.avatar_id)
            # A fresh picker restarts the frame cycle for the new avatar.
            self._install_assets(assets)

    def flush_talk(self) -> None:
        with self._assets_lock:
            self._asset_epoch += 1
            super().flush_talk()

    def configure_audio_output(self, audio_track: Any, loop: Any) -> None:
        # Lookahead applies to both tracks so PCM stays aligned with its picture.
        return None

    def paste_back_frame(self, prediction: np.ndarray, idx: int) -> np.ndarray:
        return prediction

    @torch.inference_mode()
    def _predict(self, assets: FeatherAssets, idx: int, waveform: np.ndarray, index: int) -> np.ndarray:
        model = self.model
        encoder = model.audio_api
        pad = encoder.HUBERT_KERNEL - encoder.HUBERT_STRIDE
        features = encoder.get_feather_hubert_from_16k_speech(
            np.pad(waveform, (0, pad)), model.encoder, model.device
        ).numpy().reshape(-1, 2, 1024)
        return predict_frame(model.api, model.device, assets, idx, features, index)

    def _safe_predict(self, assets: FeatherAssets, idx: int, waveform: np.ndarray | None,
                      index: int) -> np.ndarray | None:
        """Predict one picture; on failure show the idle frame and keep the loop alive."""
        if waveform is None:
            return None
        try:
            return self._predict(assets, idx, waveform, index)
        except Exception:
            logger.exception("FeatherTalk prediction failed; showing the idle frame")
        try:
            return assets.frames[idx]
        except Exception:
            logger.exception("FeatherTalk idle frame is unreadable; using the first frame")
            return assets.frames[0]

    def render(self, quit_event: Any, loop: Any = None, audio_track: Any = None,
               video_track: Any = None) -> None:
        self.init_customindex()
        process_quit = Event()
        consumer = Thread(target=self.process_frames, args=(process_quit, loop, audio_track, video_track))
        consumer.start()
        due = monotonic()
        try:
            while not quit_event.is_set():
                with self._assets_lock:
                    epoch = self._asset_epoch
                    assets = self.assets
                    batch, waveform, index = self.audio_stream.take()
                    if assets.idle_motion:
                        # Training and playback share a single mirrored pose cycle.
                        idx = self.mirror_index(len(assets.frames), self._cursor)
                        self._cursor += 1
                    else:
                        # Legacy assets contain the original speaker's open mouth.
                        idx = self.picker.next() if waveform is not None else 0
                prediction = self._safe_predict(assets, idx, waveform, index)
                if epoch != self._asset_epoch:
                    continue
                if not put_until_quit(self.res_frame_queue, (prediction, idx, batch, epoch), quit_event):
                    return
                due = max(due + 1 / FPS, monotonic())
                quit_event.wait(max(0.0, due - monotonic()))
        finally:
            quit_event.set()
            self.audio_stream.close()
            process_quit.set()
            consumer.join()
