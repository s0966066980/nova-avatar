# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Standalone MIT-licensed LibreYOLO GTR inference runtime for person proximity."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Mapping
import urllib.request

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from .box_ops import box_cxcywh_to_xyxy
from .depth import IMAGENET_MEAN, IMAGENET_STD, LibreGTRDepthModel
from .depth import postprocess as postprocess_gtr_depth
from .depth import preprocess_numpy as preprocess_depth_numpy
from .nn import LibreGTRModel
from .seg import SEG_MASK_DOWNSAMPLE_RATIO

HF_GTR_WEIGHTS: dict[str, str] = {
    "LibreGTRs-seg.pt": (
        "https://huggingface.co/LibreYOLO/LibreGTRs-seg/resolve/"
        "d568a30d0141363107d8e61329040aab68b42393/LibreGTRs-seg.pt"
    ),
    "LibreGTRs-depth.pt": (
        "https://huggingface.co/LibreYOLO/LibreGTRs-depth/resolve/"
        "1cbea39e5b38a2efd83eca5fe8ba0a30a70de5e7/LibreGTRs-depth.pt"
    ),
}

_MEAN = np.array(IMAGENET_MEAN, dtype=np.float32)
_STD = np.array(IMAGENET_STD, dtype=np.float32)


def unwrap_state_dict(checkpoint: Any) -> dict[str, Any]:
    """Extract raw model state_dict from LibreYOLO/GTR checkpoint wrappers."""
    if not isinstance(checkpoint, Mapping):
        raise ValueError("Invalid checkpoint format: expected mapping")
    ema = checkpoint.get("ema")
    if isinstance(ema, Mapping) and isinstance(ema.get("module"), Mapping):
        return dict(ema["module"])
    for key in ("model", "state_dict"):
        nested = checkpoint.get(key)
        if isinstance(nested, Mapping):
            return dict(nested)
    return dict(checkpoint)


def preprocess_seg_rgb(rgb_hwc: np.ndarray, input_size: int = 640) -> torch.Tensor:
    """Resize RGB image and apply ImageNet normalization for LibreGTRs-seg."""
    resized = cv2.resize(rgb_hwc, (input_size, input_size), interpolation=cv2.INTER_LINEAR)
    arr = (resized.astype(np.float32) / 255.0 - _MEAN) / _STD
    return torch.from_numpy(arr.transpose(2, 0, 1)).unsqueeze(0)


def postprocess_seg(
    outputs: Mapping[str, torch.Tensor],
    conf_thres: float,
    original_size: tuple[int, int],
    max_det: int = 100,
    target_class: int | None = None,
) -> dict[str, Any]:
    """Decode LibreGTRModel segmentation outputs to boxes, scores, classes, and masks."""
    out_logits = outputs["pred_logits"]
    out_bbox = outputs["pred_boxes"]
    mask_pred = outputs.get("pred_masks")
    if out_logits.dim() == 3:
        out_logits = out_logits[0]
        out_bbox = out_bbox[0]
        if mask_pred is not None:
            mask_pred = mask_pred[0]

    num_classes = out_logits.shape[-1]
    prob = out_logits.sigmoid()
    topk_values, topk_indices = torch.topk(prob.reshape(-1), min(max_det, prob.numel()))
    query_idx = topk_indices // num_classes
    class_idx = topk_indices % num_classes

    boxes = box_cxcywh_to_xyxy(out_bbox)[query_idx]
    keep = topk_values >= conf_thres
    if target_class is not None:
        keep = keep & (class_idx == int(target_class))
    scores = topk_values[keep]
    class_idx = class_idx[keep]
    boxes = boxes[keep]
    sel_query = query_idx[keep]

    ow, oh = original_size
    scale = torch.tensor([ow, oh, ow, oh], dtype=boxes.dtype, device=boxes.device)
    boxes = boxes * scale

    if mask_pred is not None and sel_query.numel() > 0:
        sel_masks = F.interpolate(
            mask_pred[sel_query].unsqueeze(1).float(),
            size=(int(oh), int(ow)),
            mode="bilinear",
            align_corners=False,
        )
        masks_np = (sel_masks.squeeze(1) > 0.0).cpu().numpy()
    else:
        masks_np = np.zeros((0, int(oh), int(ow)), dtype=bool)

    return {
        "boxes": boxes.cpu().numpy() if boxes.numel() else np.zeros((0, 4), dtype=np.float32),
        "scores": scores.cpu().numpy() if scores.numel() else np.zeros((0,), dtype=np.float32),
        "classes": class_idx.cpu().numpy() if class_idx.numel() else np.zeros((0,), dtype=np.int64),
        "masks": masks_np,
    }


def postprocess_depth_meters(
    output: torch.Tensor,
    original_size: tuple[int, int],
) -> np.ndarray:
    """Convert LibreGTRDepthModel inverse-depth output (1 / m) back to metric metres."""
    inv_depth = postprocess_gtr_depth(output, original_size)["depth"].numpy().astype(np.float32)
    return 1.0 / np.clip(inv_depth, 1e-4, None)


def resolve_or_download_weight(
    model_spec: str,
    search_dirs: list[Path],
    *,
    expected_sha256: str | None = None,
    timeout: float = 60.0,
) -> Path:
    """Resolve local weight path or download pinned MIT LibreGTR weight on demand."""
    candidate = Path(model_spec).expanduser()
    if candidate.is_file():
        return candidate
    name = Path(model_spec).name
    for directory in search_dirs:
        nested = directory / name
        if nested.is_file():
            return nested

    url = HF_GTR_WEIGHTS.get(name)
    if url is None:
        raise FileNotFoundError(f"找不到模型權重：{model_spec}")

    target_dir = search_dirs[0] if search_dirs else Path.cwd()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / name
    tmp = target.with_name(f"{name}.{os.getpid()}.tmp")
    hasher = hashlib.sha256() if expected_sha256 else None
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp, tmp.open("wb") as out:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                if hasher is not None:
                    hasher.update(chunk)
                out.write(chunk)
        if hasher is not None and hasher.hexdigest().lower() != expected_sha256.strip().lower():
            raise ValueError(f"模型權重 SHA-256 驗證失敗：{name}")
        os.replace(tmp, target)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


class GTRProximityEngine:
    """MIT-licensed LibreGTRs-seg + LibreGTRs-depth person-distance inference engine."""

    def __init__(
        self,
        seg_model_path: str = "LibreGTRs-seg.pt",
        depth_model_path: str = "LibreGTRs-depth.pt",
        *,
        device: str = "auto",
        models_dir: str = "",
        cache_dir: str = "",
    ) -> None:
        search_dirs: list[Path] = []
        for raw_dir in (models_dir, cache_dir):
            cleaned = str(raw_dir or "").strip()
            if cleaned:
                search_dirs.append(Path(cleaned).expanduser())
        if not search_dirs:
            search_dirs.append(Path.cwd() / "models" / "yolo")

        if device == "auto":
            self.device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
        elif str(device).isdigit():
            self.device = torch.device(f"cuda:{device}")
        else:
            self.device = torch.device(device)

        seg_ckpt_path = resolve_or_download_weight(seg_model_path, search_dirs)
        depth_ckpt_path = resolve_or_download_weight(depth_model_path, search_dirs)

        self.seg_model = LibreGTRModel(
            config="s",
            nb_classes=80,
            eval_spatial_size=(640, 640),
            mask_downsample_ratio=SEG_MASK_DOWNSAMPLE_RATIO,
        )
        seg_ckpt = torch.load(seg_ckpt_path, map_location="cpu", weights_only=True)
        self.seg_model.load_state_dict(unwrap_state_dict(seg_ckpt), strict=True)
        self.seg_model.deploy().to(self.device)

        self.depth_model = LibreGTRDepthModel(config="s", eval_spatial_size=(640, 640))
        depth_ckpt = torch.load(depth_ckpt_path, map_location="cpu", weights_only=True)
        self.depth_model.load_state_dict(unwrap_state_dict(depth_ckpt), strict=True)
        self.depth_model.deploy().to(self.device)

    @torch.inference_mode()
    def predict_person_detections(
        self,
        frame_bgr: np.ndarray,
        *,
        conf: float = 0.5,
    ) -> list[dict[str, Any]]:
        """Detect persons (class 0) and estimate per-person median depth in metres."""
        h, w = frame_bgr.shape[:2]
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)

        use_amp = self.device.type == "cuda"
        seg_tensor = preprocess_seg_rgb(rgb, input_size=640).to(self.device)
        with torch.autocast("cuda", dtype=torch.float16, enabled=use_amp):
            seg_out = self.seg_model(seg_tensor)
        decoded = postprocess_seg(
            seg_out, conf_thres=conf, original_size=(w, h), target_class=0
        )

        person_indices = [
            idx for idx, cls_id in enumerate(decoded["classes"]) if int(cls_id) == 0
        ]
        if not person_indices:
            return []

        depth_chw, _ = preprocess_depth_numpy(rgb, input_size=640)
        depth_tensor = torch.from_numpy(depth_chw).unsqueeze(0).to(self.device)
        with torch.autocast("cuda", dtype=torch.float16, enabled=use_amp):
            depth_out = self.depth_model(depth_tensor)
        depth_meters = postprocess_depth_meters(depth_out, original_size=(w, h))

        detections: list[dict[str, Any]] = []
        for idx in person_indices:
            mask = decoded["masks"][idx]
            valid = depth_meters[mask & np.isfinite(depth_meters) & (depth_meters > 0)]
            if valid.size < 10:
                continue
            x1, y1, x2, y2 = [int(round(v)) for v in decoded["boxes"][idx][:4]]
            detections.append(
                {
                    "distance_m": round(float(np.median(valid)), 3),
                    "confidence": round(float(decoded["scores"][idx]), 3),
                    "bbox": [max(0, x1), max(0, y1), min(w, x2), min(h, y2)],
                }
            )
        return detections
