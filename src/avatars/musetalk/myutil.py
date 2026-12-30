# Portions derived from MuseTalk.
# Copyright (c) 2024 Tencent Music Entertainment Group.
# Licensed under the MIT License.
# Modified by HongXian0903 for integration with Nova Avatar, 2026.
# See third_party/licenses/MuseTalk-LICENSE.txt.

import cv2
import numpy as np


def prepare_blend_roi(image_shape, face_shape, face_box, mask_array, crop_box):
    """Precompute active mouth bbox and float32 alpha mask for one static frame."""
    x, y, x1, y1 = (int(v) for v in face_box)
    x_s, y_s, x_e, y_e = (int(v) for v in crop_box)
    img_h, img_w = image_shape[:2]
    face_h, face_w = face_shape[:2]
    mask_h, mask_w = mask_array.shape[:2]

    ix1 = max(0, x, x_s)
    iy1 = max(0, y, y_s)
    ix2 = min(img_w, x + face_w, x_s + mask_w, x1, x_e)
    iy2 = min(img_h, y + face_h, y_s + mask_h, y1, y_e)
    if ix2 <= ix1 or iy2 <= iy1:
        return None

    mask_roi = mask_array[iy1 - y_s : iy2 - y_s, ix1 - x_s : ix2 - x_s]
    if mask_roi.ndim == 3:
        mask_roi = cv2.cvtColor(mask_roi, cv2.COLOR_BGR2GRAY)

    # Tighten further to the active mouth mask (>0) so unchanged face/cheek
    # pixels inside face_box ∩ crop_box skip float conversion and blending.
    nonzero = cv2.findNonZero(mask_roi)
    if nonzero is None:
        return None
    rx, ry, rw, rh = cv2.boundingRect(nonzero)
    bx1, by1 = ix1 + rx, iy1 + ry
    bx2, by2 = bx1 + rw, by1 + rh
    alpha = np.ascontiguousarray(
        mask_roi[ry : ry + rh, rx : rx + rw].astype(np.float32)[..., None] * (1.0 / 255.0)
    )
    return (bx1, by1, bx2, by2, alpha)


def get_image_blending(image, face, face_box, mask_array, crop_box, *, prepared=None):
    """Blend generated mouth pixels onto a copy of ``image`` within the active ROI."""
    out = image.copy()
    if prepared is None:
        prepared = prepare_blend_roi(out.shape, face.shape, face_box, mask_array, crop_box)
    if prepared is None:
        return out
    x, y = int(face_box[0]), int(face_box[1])
    bx1, by1, bx2, by2, alpha = prepared

    face_roi = face[by1 - y : by2 - y, bx1 - x : bx2 - x]
    body_roi = out[by1:by2, bx1:bx2]

    blended = (
        face_roi.astype(np.float32) * alpha
        + body_roi.astype(np.float32) * (1.0 - alpha)
    )
    out[by1:by2, bx1:bx2] = np.clip(np.rint(blended), 0, 255).astype(np.uint8)
    return out
