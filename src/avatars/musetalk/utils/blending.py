# Portions derived from MuseTalk.
# Copyright (c) 2024 Tencent Music Entertainment Group.
# Licensed under the MIT License.
# Modified by HongXian0903 for integration with Nova Avatar, 2026.

from PIL import Image
import numpy as np
import cv2
import copy


def get_crop_box(box, expand):
    x, y, x1, y1 = box
    x_c, y_c = (x+x1)//2, (y+y1)//2
    w, h = x1-x, y1-y
    s = int(max(w, h)//2*expand)
    crop_box = [x_c-s, y_c-s, x_c+s, y_c+s]
    return crop_box, s


def face_seg(image, mode="raw", fp=None):
    """
    對影像進行面部解析，生成面部區域的掩碼。

    Args:
        image (PIL.Image): 輸入影像。

    Returns:
        PIL.Image: 面部區域的掩碼影像。
    """
    seg_image = fp(image, mode=mode)  # 使用 FaceParsing 模型解析面部
    if seg_image is None:
        print("error, no person_segment")  # 如果沒有檢測到面部，返回錯誤
        return None

    seg_image = seg_image.resize(image.size)  # 將掩碼影像調整為輸入影像的大小
    return seg_image


def get_image_blending(image, face, face_box, mask_array, crop_box):
    out = image.copy()
    x, y, x1, y1 = (int(v) for v in face_box)
    x_s, y_s, x_e, y_e = (int(v) for v in crop_box)
    img_h, img_w = out.shape[:2]
    face_h, face_w = face.shape[:2]
    mask_h, mask_w = mask_array.shape[:2]

    ix1 = max(0, x, x_s)
    iy1 = max(0, y, y_s)
    ix2 = min(img_w, x + face_w, x_s + mask_w, x1, x_e)
    iy2 = min(img_h, y + face_h, y_s + mask_h, y1, y_e)
    if ix2 <= ix1 or iy2 <= iy1:
        return out

    face_roi = face[iy1 - y : iy2 - y, ix1 - x : ix2 - x]
    body_roi = out[iy1:iy2, ix1:ix2]
    mask_roi = mask_array[iy1 - y_s : iy2 - y_s, ix1 - x_s : ix2 - x_s]
    if mask_roi.ndim == 3:
        mask_roi = cv2.cvtColor(mask_roi, cv2.COLOR_RGB2GRAY)

    alpha = mask_roi.astype(np.float32)[..., None] * (1.0 / 255.0)
    blended = (
        face_roi.astype(np.float32) * alpha
        + body_roi.astype(np.float32) * (1.0 - alpha)
    )
    out[iy1:iy2, ix1:ix2] = np.clip(np.rint(blended), 0, 255).astype(np.uint8)
    return out


def get_image_prepare_material(
    image,
    face_box,
    upper_boundary_ratio=0.5,
    expand=1.5,
    fp=None,
    mode="raw",
    mask_blur_ratio=0.1,
):
    body = Image.fromarray(image[:,:,::-1])

    x, y, x1, y1 = face_box
    #print(x1-x,y1-y)
    crop_box, s = get_crop_box(face_box, expand)
    x_s, y_s, x_e, y_e = crop_box

    face_large = body.crop(crop_box)
    ori_shape = face_large.size

    mask_image = face_seg(face_large, mode=mode, fp=fp)
    if mask_image is None:
        raise ValueError("Face parsing returned no mask for frame")
    mask_small = mask_image.crop((x-x_s, y-y_s, x1-x_s, y1-y_s))
    mask_image = Image.new('L', ori_shape, 0)
    mask_image.paste(mask_small, (x-x_s, y-y_s, x1-x_s, y1-y_s))

    # keep upper_boundary_ratio of talking area
    width, height = mask_image.size
    top_boundary = int(height * upper_boundary_ratio)
    modified_mask_image = Image.new('L', ori_shape, 0)
    modified_mask_image.paste(mask_image.crop((0, top_boundary, width, height)), (0, top_boundary))

    mask_array = np.array(modified_mask_image)
    blur_kernel_size = int(mask_blur_ratio * ori_shape[0] // 2 * 2) + 1
    if mask_blur_ratio > 0 and blur_kernel_size >= 3:
        if blur_kernel_size % 2 == 0:
            blur_kernel_size += 1
        mask_array = cv2.GaussianBlur(mask_array, (blur_kernel_size, blur_kernel_size), 0)
    return mask_array, crop_box
