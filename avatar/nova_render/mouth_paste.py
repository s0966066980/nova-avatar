# Portions derived from MuseTalk.
# Copyright (c) 2024 Tencent Music Entertainment Group.
# Licensed under the MIT License.
# Modified by HongXian0903 for integration with Nova Avatar, 2026.
# See third_party/licenses/MuseTalk-LICENSE.txt.

"""Blend a generated mouth into its source picture, touching only the pixels it changes."""
from __future__ import annotations

from typing import NamedTuple, Optional, Sequence

import cv2
import numpy as np

_OPACITY = np.arange(256, dtype=np.float64) / 255
_FOREGROUND = _OPACITY.astype(np.float32)
_BACKGROUND = 1 - _FOREGROUND


class PasteRegion(NamedTuple):
    """Where one picture's mask lets the generated face through, in picture coordinates."""

    top: int
    left: int
    mask: np.ndarray


def paste_region(face_box: Sequence[int], mask: np.ndarray, mask_box: Sequence[int]) -> Optional[PasteRegion]:
    """The visible part of ``mask`` inside the face box; ``None`` when it hides everything."""
    gray = cv2.cvtColor(mask, cv2.COLOR_BGR2GRAY) if mask.ndim == 3 else mask
    left, top = mask_box[0], mask_box[1]
    # The mask covers more than the face; outside the face it blends a pixel with itself.
    x0, y0 = max(face_box[0] - left, 0), max(face_box[1] - top, 0)
    inside = gray[y0:max(face_box[3] - top, 0), x0:max(face_box[2] - left, 0)]
    x, y, width, height = cv2.boundingRect(inside) if inside.size else (0, 0, 0, 0)
    if not width:
        return None
    return PasteRegion(top + y0 + y, left + x0 + x, inside[y:y + height, x:x + width].copy())


def paste_mouth(picture: np.ndarray, face: np.ndarray, face_box: Sequence[int],
                region: Optional[PasteRegion]) -> np.ndarray:
    """A copy of ``picture`` with ``face`` (sized to ``face_box``) shown through ``region``."""
    result = picture.copy()
    if region is None:
        return result
    top, left, mask = region
    height, width = mask.shape
    target = result[top:top + height, left:left + width]
    source = face[top - face_box[1]:, left - face_box[0]:][:height, :width]
    target[:] = cv2.blendLinear(source, target, cv2.LUT(mask, _FOREGROUND), cv2.LUT(mask, _BACKGROUND))
    return result
