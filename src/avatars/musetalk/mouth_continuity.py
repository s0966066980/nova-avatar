# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Low-cost temporal compositing for MuseTalk mouth transitions.

The controller owns only visual state.  It never waits for audio, touches a
media queue, or runs inference, so it cannot add latency to the audio master.
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Sequence

import cv2
import numpy as np


class _LazyFrameCache:
    """Compute and LRU-cache per-frame masks/descriptors on demand."""

    def __init__(self, count: int, builder: Callable[[int], object], max_items: int = 16) -> None:
        self._count = int(count)
        self._builder = builder
        self._max_items = max(1, int(max_items))
        self._cache: OrderedDict[int, object] = OrderedDict()

    def __len__(self) -> int:
        return self._count

    def __getitem__(self, index: int):
        idx = index % self._count if self._count else index
        cached = self._cache.get(idx)
        if cached is not None:
            self._cache.move_to_end(idx)
            return cached
        value = self._builder(idx)
        self._cache[idx] = value
        if len(self._cache) > self._max_items:
            self._cache.popitem(last=False)
        return value


class MouthContinuityController:
    """Blend only the mouth ROI when MuseTalk and idle frames meet."""

    def __init__(
        self,
        source_frames: Sequence[np.ndarray],
        masks: Sequence[np.ndarray],
        mask_coords: Sequence[Sequence[int]] | None = None,
        *,
        neutral_frames: Sequence[np.ndarray] | None = None,
        gap_grace_frames: int = 2,
        opening_frames: int = 2,
        closing_frames: int = 4,
        settling_frames: int | None = None,
        align_idle_return: bool = True,
    ) -> None:
        if len(source_frames) != len(masks):
            raise ValueError("source_frames and masks must have the same length")
        if mask_coords is not None and len(mask_coords) != len(masks):
            raise ValueError("mask_coords and masks must have the same length")
        if neutral_frames is not None and len(neutral_frames) != len(source_frames):
            raise ValueError("neutral_frames and source_frames must have the same length")
        self._source_frames = tuple(np.asarray(frame) for frame in source_frames)
        self._masks = tuple(np.asarray(mask) for mask in masks)
        self._mask_coords = tuple(mask_coords) if mask_coords is not None else None
        self._neutral_frames = (
            tuple(np.asarray(frame) for frame in neutral_frames)
            if neutral_frames is not None
            else None
        )
        self._gap_grace_frames = max(0, int(gap_grace_frames))
        self._opening_frames = max(1, int(opening_frames))
        self._settling_enabled = settling_frames is not None
        self._closing_frames = max(
            1,
            int(closing_frames if settling_frames is None else settling_frames),
        )
        self._align_idle_return = bool(align_idle_return)
        cache_size = max(16, len(masks))
        self._mask_rois = _LazyFrameCache(
            len(masks), self._build_mask_roi, max_items=cache_size
        )
        self.reset()

    def reset(self) -> None:
        self._previous_patch: np.ndarray | None = None
        self._previous_shape: tuple[int, ...] | None = None
        self._previous_box: tuple[int, int, int, int] | None = None
        self._previous_is_speech = False
        self._generation = None
        self._gap_remaining = 0
        self._transition_origin_patch: np.ndarray | None = None
        self._transition_origin_shape: tuple[int, ...] | None = None
        self._transition_origin_box: tuple[int, int, int, int] | None = None
        self._transition_target_patch: np.ndarray | None = None
        self._transition_step = 0
        self._transition_total = 0
        self._transition_follows_target = False
        self._transition_easing = "linear"

    def compose(
        self,
        target_frame: np.ndarray,
        *,
        index: int,
        is_speech: bool,
        eventpoint: dict | None,
        transition_frames: int | None = None,
    ) -> np.ndarray:
        """Return a frame with a bounded, mask-only temporal transition."""
        target = np.asarray(target_frame)
        if target.ndim != 3 or target.shape[2] != 3 or not self._source_frames:
            return target.copy()
        index %= len(self._source_frames)

        generation = (
            eventpoint.get("generation")
            if isinstance(eventpoint, dict)
            else None
        )
        if (
            generation is not None
            and self._generation is not None
            and generation != self._generation
        ):
            self.reset()
        if generation is not None:
            self._generation = generation

        roi_entry = self._mask_rois[index]
        if roi_entry is None:
            return target.copy()
        mask_shape, box, roi_weights = roi_entry
        if mask_shape != target.shape[:2] or box is None:
            return target.copy()

        if self._previous_patch is None or self._previous_shape != target.shape:
            self._remember(target, is_speech, box)
            return target.copy()

        if is_speech:
            if not self._previous_is_speech:
                self._start_transition(target, box, self._opening_frames)
            output = self._transition_or_target(target, roi_weights, box)
            self._gap_remaining = 0
            self._remember(output, True, box)
            return output

        if self._previous_is_speech:
            self._gap_remaining = self._gap_grace_frames
            if transition_frames is None:
                # Legacy callers define only the interpolation duration; keep
                # their existing grace + closing behavior unchanged.
                total_frames = self._closing_frames
            else:
                # AvatarTransition defines the complete speech-to-idle window,
                # including any grace frames that have already been planned.
                total_frames = max(
                    1,
                    int(transition_frames) - self._gap_grace_frames,
                )
            self._start_transition(
                self._neutral_target(index, target),
                box,
                total_frames,
                follows_target=self._settling_enabled,
                easing="smoothstep" if self._settling_enabled else "linear",
            )

        if self._gap_remaining > 0:
            self._gap_remaining -= 1
            x0, y0, x1, y1 = box
            aligned_patch = self._align_previous_patch(
                self._previous_patch,
                self._previous_shape,
                self._previous_box,
                target,
                box,
            )
            output = self._blend_mouth_roi(
                aligned_patch,
                target[y0:y1, x0:x1],
                roi_weights,
                0.0,
                base_frame=target,
                box=box,
            )
        else:
            output = self._transition_or_target(target, roi_weights, box)
        self._remember(output, False, box)
        return output

    def _remember(
        self,
        frame: np.ndarray,
        is_speech: bool,
        box: tuple[int, int, int, int],
    ) -> None:
        x0, y0, x1, y1 = box
        self._previous_patch = frame[y0:y1, x0:x1].copy()
        self._previous_shape = frame.shape
        self._previous_box = box
        self._previous_is_speech = bool(is_speech)

    def _start_transition(
        self,
        target: np.ndarray,
        target_box: tuple[int, int, int, int],
        total: int,
        *,
        follows_target: bool = False,
        easing: str = "linear",
    ) -> None:
        x0, y0, x1, y1 = target_box
        if self._previous_patch is not None:
            self._transition_origin_patch = self._previous_patch.copy()
            self._transition_origin_shape = self._previous_shape
            self._transition_origin_box = self._previous_box
        else:
            self._transition_origin_patch = target[y0:y1, x0:x1].copy()
            self._transition_origin_shape = target.shape
            self._transition_origin_box = target_box
        self._transition_target_patch = target[y0:y1, x0:x1].copy()
        self._transition_step = 0
        self._transition_total = max(1, int(total))
        self._transition_follows_target = bool(follows_target)
        self._transition_easing = easing

    def _transition_or_target(
        self,
        target: np.ndarray,
        roi_weights: np.ndarray,
        box: tuple[int, int, int, int],
    ) -> np.ndarray:
        if self._transition_origin_patch is None or self._transition_target_patch is None:
            return target.copy()
        if self._transition_step >= self._transition_total:
            self._transition_origin_patch = None
            self._transition_origin_shape = None
            self._transition_origin_box = None
            self._transition_target_patch = None
            return target.copy()
        self._transition_step += 1
        progress = self._transition_step / self._transition_total
        alpha = (
            progress * progress * (3.0 - 2.0 * progress)
            if self._transition_easing == "smoothstep"
            else progress
        )
        x0, y0, x1, y1 = box
        target_patch = target[y0:y1, x0:x1]
        transition_target_patch = (
            target_patch
            if self._transition_follows_target
            else self._transition_target_patch
        )
        if transition_target_patch.shape[:2] != (y1 - y0, x1 - x0):
            transition_target_patch = cv2.resize(
                transition_target_patch, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR
            )
        prev_patch = self._align_previous_patch(
            self._transition_origin_patch,
            self._transition_origin_shape,
            self._transition_origin_box,
            target,
            box,
        )
        output = self._blend_mouth_roi(
            prev_patch,
            transition_target_patch,
            roi_weights,
            alpha,
            base_frame=target,
            box=box,
        )
        if self._transition_step >= self._transition_total:
            self._transition_origin_patch = None
            self._transition_origin_shape = None
            self._transition_origin_box = None
            self._transition_target_patch = None
        return output

    @staticmethod
    def _mouth_box(mask: np.ndarray) -> tuple[int, int, int, int] | None:
        x, y, width, height = cv2.boundingRect((np.asarray(mask) > 0).astype(np.uint8))
        return (x, y, x + width, y + height) if width and height else None

    def _align_previous_patch(
        self,
        previous_patch: np.ndarray,
        previous_shape: tuple[int, ...] | None,
        previous_box: tuple[int, int, int, int] | None,
        target: np.ndarray,
        current_box: tuple[int, int, int, int],
    ) -> np.ndarray:
        """Align a cached mouth patch into ``current_box`` without full-frame copies."""
        cx0, cy0, cx1, cy1 = current_box
        current_width, current_height = cx1 - cx0, cy1 - cy0
        if not self._align_idle_return:
            if previous_box == current_box:
                return previous_patch
            if (
                previous_box is not None
                and previous_shape == target.shape
                and previous_patch.shape[:2] == (previous_box[3] - previous_box[1], previous_box[2] - previous_box[0])
            ):
                # Preserve exact legacy unaligned behavior when align_idle_return=False.
                px0, py0, px1, py1 = previous_box
                ix0, iy0 = max(px0, cx0), max(py0, cy0)
                ix1, iy1 = min(px1, cx1), min(py1, cy1)
                if ix1 > ix0 and iy1 > iy0:
                    aligned = target[cy0:cy1, cx0:cx1].copy()
                    aligned[iy0 - cy0 : iy1 - cy0, ix0 - cx0 : ix1 - cx0] = previous_patch[
                        iy0 - py0 : iy1 - py0, ix0 - px0 : ix1 - px0
                    ]
                    return aligned
            return target[cy0:cy1, cx0:cx1]
        if previous_box is None or previous_shape != target.shape:
            return target[cy0:cy1, cx0:cx1]
        px0, py0, px1, py1 = previous_box
        previous_width, previous_height = px1 - px0, py1 - py0
        if min(previous_width, previous_height, current_width, current_height) <= 0:
            return target[cy0:cy1, cx0:cx1]
        if previous_box == current_box and previous_patch.shape[:2] == (current_height, current_width):
            return previous_patch
        previous_center_x = (px0 + px1) / 2.0
        previous_center_y = (py0 + py1) / 2.0
        current_center_x = (cx0 + cx1) / 2.0
        current_center_y = (cy0 + cy1) / 2.0
        shift_ratio = np.hypot(
            current_center_x - previous_center_x,
            current_center_y - previous_center_y,
        ) / previous_width
        scale = np.sqrt(
            (current_width / previous_width) * (current_height / previous_height)
        )
        if not np.isfinite(shift_ratio) or not np.isfinite(scale):
            return target[cy0:cy1, cx0:cx1]
        if shift_ratio > 0.25 or not 0.85 <= scale <= 1.15:
            return target[cy0:cy1, cx0:cx1]
        if previous_patch.shape[:2] != (previous_height, previous_width):
            return target[cy0:cy1, cx0:cx1]
        try:
            return cv2.resize(
                previous_patch,
                (current_width, current_height),
                interpolation=cv2.INTER_LINEAR,
            )
        except cv2.error:
            return target[cy0:cy1, cx0:cx1]

    @staticmethod
    def _blend_mouth_roi(
        previous_roi: np.ndarray,
        target_roi: np.ndarray,
        roi_weights: np.ndarray,
        alpha: float,
        *,
        base_frame: np.ndarray,
        box: tuple[int, int, int, int],
    ) -> np.ndarray:
        output = base_frame.copy()
        x0, y0, x1, y1 = box
        active = roi_weights > 0
        if not np.any(active):
            return output
        if alpha <= 0.0:
            # Pure hold (gap grace): skip float math when mask is binary/weighted.
            weights = roi_weights
            if np.all(weights[active] >= 1.0):
                output_roi = output[y0:y1, x0:x1]
                output_roi[active] = previous_roi[active]
                return output
            weights = np.clip(weights, 0.0, 1.0)
        else:
            weights = np.clip(roi_weights * float(alpha), 0.0, 1.0)
        old = previous_roi.astype(np.float32, copy=False)
        new = target_roi.astype(np.float32, copy=False)
        mixed = old * (1.0 - weights[..., None]) + new * weights[..., None]
        output_roi = output[y0:y1, x0:x1]
        output_roi[active] = np.clip(mixed[active], 0, 255).astype(output.dtype)
        return output

    @staticmethod
    def _blend_mouth(
        previous: np.ndarray,
        target: np.ndarray,
        mask: np.ndarray,
        alpha: float,
        *,
        base_frame: np.ndarray | None = None,
        box: tuple[int, int, int, int] | None = None,
    ) -> np.ndarray:
        base = base_frame if base_frame is not None else target
        if box is None:
            ys, xs = np.nonzero(np.asarray(mask) > 0)
            if not len(xs) or not len(ys):
                return base.copy()
            box = (
                int(xs.min()),
                int(ys.min()),
                int(xs.max()) + 1,
                int(ys.max()) + 1,
            )
        x0, y0, x1, y1 = box
        weights = np.asarray(mask[y0:y1, x0:x1], dtype=np.float32)
        if weights.max(initial=0.0) > 1.0:
            weights /= 255.0
        return MouthContinuityController._blend_mouth_roi(
            previous[y0:y1, x0:x1],
            target[y0:y1, x0:x1],
            weights,
            alpha,
            base_frame=base,
            box=box,
        )

    def _neutral_target(self, index: int, target: np.ndarray) -> np.ndarray:
        if self._neutral_frames is None:
            return target
        neutral = self._neutral_frames[index]
        if neutral.shape != target.shape:
            return target
        return neutral

    def _build_mask_roi(
        self, index: int
    ) -> tuple[tuple[int, int], tuple[int, int, int, int] | None, np.ndarray]:
        mask = self._masks[index]
        source = self._source_frames[index]
        frame_shape = source.shape[:2]
        if mask.shape[:2] == frame_shape:
            weights = self._feather(mask)
            box = self._mouth_box(weights)
            if box is None:
                return frame_shape, None, np.empty((0, 0), dtype=np.float32)
            x0, y0, x1, y1 = box
            return frame_shape, box, np.ascontiguousarray(weights[y0:y1, x0:x1])
        if self._mask_coords is None:
            return frame_shape, None, np.empty((0, 0), dtype=np.float32)
        coords = tuple(int(value) for value in self._mask_coords[index])
        if len(coords) != 4:
            return frame_shape, None, np.empty((0, 0), dtype=np.float32)
        x0, y0, x1, y1 = coords
        x0 = max(0, min(frame_shape[1], x0))
        x1 = max(x0, min(frame_shape[1], x1))
        y0 = max(0, min(frame_shape[0], y0))
        y1 = max(y0, min(frame_shape[0], y1))
        if x1 <= x0 or y1 <= y0:
            return frame_shape, None, np.empty((0, 0), dtype=np.float32)
        resized = cv2.resize(mask, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)
        if resized.ndim == 3:
            resized = resized[..., 0]
        local_box = self._mouth_box(resized)
        if local_box is None:
            return frame_shape, None, np.empty((0, 0), dtype=np.float32)
        lx0, ly0, lx1, ly1 = local_box
        crop_weights = self._feather(resized[ly0:ly1, lx0:lx1])
        return (
            frame_shape,
            (x0 + lx0, y0 + ly0, x0 + lx1, y0 + ly1),
            np.ascontiguousarray(crop_weights),
        )

    @staticmethod
    def _feather(mask: np.ndarray) -> np.ndarray:
        values = np.asarray(mask, dtype=np.float32)
        if values.ndim == 3:
            values = values[..., 0]
        maximum = float(values.max()) if values.size else 0.0
        if maximum > 1.0:
            values /= 255.0
        return np.clip(values, 0.0, 1.0)
