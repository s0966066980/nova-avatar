# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""從閉嘴正面影片生成數字人角色素材。"""
from __future__ import annotations

import gc
import json
import re
import shutil
import uuid
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

from src.avatars.asset_io import coords_present, save_coords
from src.avatars.catalog import (
    IMPORTABLE_ENGINES,
    avatars_root,
    detect_avatar_type,
    is_safe_avatar_id,
    list_avatar_characters,
)
from src.avatars.face_detectors import S3FD, list_face_detectors
from src.avatars.mouth_quality import QualityError, normalize_quality
from src.utils.logging import logger
from src.utils.paths import get_data_dir, get_models_dir

ProgressCb = Optional[Callable[[int, str], None]]

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv"}
MAX_FRAMES = 300
COORD_PLACEHOLDER = (0.0, 0.0, 0.0, 0.0)


class BuildError(Exception):
    pass


def slugify_name(name: str) -> str:
    stem = Path(name).stem.lower()
    stem = re.sub(r"[^a-z0-9]+", "_", stem)
    stem = stem.strip("_")[:32]
    return stem


def suggest_avatar_id(engine: str, source_name: str, existing: Optional[set] = None) -> str:
    existing = existing if existing is not None else {
        item["id"] for item in list_avatar_characters()
    }
    slug = slugify_name(source_name)
    base = f"{engine}_{slug}" if slug else f"{engine}_avatar"
    if not is_safe_avatar_id(base):
        base = f"{engine}_avatar"
    if base not in existing:
        return base
    index = 2
    while f"{base}_{index}" in existing:
        index += 1
    return f"{base}_{index}"


def uploads_dir() -> Path:
    path = get_data_dir() / "imports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def extract_frames(video_path: Path, dest_dir: Path, max_frames: int = MAX_FRAMES) -> int:
    dest_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise BuildError("無法開啟影片檔案，請換成 mp4 / mov / webm")
    count = 0
    try:
        while count < max_frames:
            ok, frame = cap.read()
            if not ok:
                break
            # Keep creation assets clean. The live output adds project branding
            # after any green-screen background composition.
            cv2.imwrite(str(dest_dir / f"{count:08d}.png"), frame)
            count += 1
    finally:
        cap.release()
    if count == 0:
        raise BuildError("影片裡沒有可讀的畫面")
    return count


def _is_usable_avatar_dir(avatar_dir: Path) -> bool:
    if not avatar_dir.is_dir() or avatar_dir.is_symlink():
        return False
    detected = detect_avatar_type(avatar_dir)
    if detected is None:
        return False
    if detected == "musetalk":
        return (
            (avatar_dir / "latents.pt").is_file()
            and coords_present(avatar_dir, "coords")
            and coords_present(avatar_dir, "mask_coords")
            and (avatar_dir / "full_imgs").is_dir()
            and (avatar_dir / "mask").is_dir()
        )
    return False


def build_character(
    engine: str,
    video_path: Path,
    avatar_id: str,
    *,
    overwrite: bool = False,
    progress: ProgressCb = None,
    quality: Optional[dict] = None,
    green_screen: bool = False,
    face_detector: str = S3FD,
) -> dict:
    engine = (engine or "").strip().lower()
    avatar_id = (avatar_id or "").strip()
    if engine not in IMPORTABLE_ENGINES:
        raise BuildError("這個引擎不能從影片生成角色，請使用 MuseTalk")
    if not is_safe_avatar_id(avatar_id):
        raise BuildError("角色名稱只能使用字母、數字、下劃線和短橫線")
    if not video_path.is_file():
        raise BuildError("找不到上傳的影片")
    detector = next((item for item in list_face_detectors() if item["id"] == face_detector), None)
    if detector is None:
        raise BuildError("不支援的臉部偵測器")
    if not detector["available"]:
        raise BuildError(detector["reason"])

    root = avatars_root()
    dest = root / avatar_id
    if dest.is_symlink():
        raise BuildError(f"角色 {avatar_id} 為符號連結，無法覆蓋")
    if dest.exists() and not overwrite and _is_usable_avatar_dir(dest):
        raise BuildError(f"角色 {avatar_id} 已存在，請換一個名稱")

    def report(percent: int, message: str) -> None:
        if progress:
            progress(percent, message)
        logger.info(f"[import {avatar_id}] {percent}% {message}")

    root.mkdir(parents=True, exist_ok=True)
    work_dir = root / f".building-{avatar_id}-{uuid.uuid4().hex[:8]}"
    work_dir.mkdir(parents=True, exist_ok=False)

    try:
        # Keep the exact uploaded source with the generated avatar. Import jobs
        # remove their temporary upload after this build finishes.
        source_name = f"source{video_path.suffix.lower()}"
        shutil.copy2(video_path, work_dir / source_name)
        report(5, "正在抽取影片幀")
        full_imgs = work_dir / "full_imgs"
        frame_count = extract_frames(video_path, full_imgs)
        report(20, f"已抽取 {frame_count} 幀，開始做人臉處理")
        try:
            options = normalize_quality(quality)
        except QualityError as exc:
            raise BuildError(str(exc)) from exc
        options["green_screen"] = bool(green_screen)
        options["face_detector"] = face_detector

        _build_musetalk(work_dir, avatar_id, source_name, report, options)

        backup_dir = None
        if dest.exists():
            backup_dir = dest.with_name(f".{dest.name}.bak-{uuid.uuid4().hex[:8]}")
            dest.rename(backup_dir)
        try:
            work_dir.rename(dest)
        except Exception:
            if backup_dir is not None and backup_dir.exists() and not dest.exists():
                backup_dir.rename(dest)
            raise
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
        report(100, "角色製作完成")
        return {
            "type": engine,
            "avatar_id": avatar_id,
            "frames": frame_count,
        }
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)


def _sorted_images(folder: Path) -> list[Path]:
    images = sorted(
        [p for p in folder.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg"}],
        key=lambda p: int(p.stem) if p.stem.isdigit() else p.stem,
    )
    if not images:
        raise BuildError("沒有抽到可用的圖片幀")
    return images


def _build_musetalk(
    work_dir: Path,
    avatar_id: str,
    video_path: str,
    report: Callable[[int, str], None],
    options: dict,
) -> None:
    import torch

    from src.avatars.musetalk.utils.blending import get_image_prepare_material
    from src.avatars.musetalk.utils.face_parsing import FaceParsing
    from src.avatars.musetalk.utils.preprocessing import (
        get_landmark_and_bbox,
        release_face_detector,
    )

    full_imgs = work_dir / "full_imgs"
    mask_dir = work_dir / "mask"
    mask_dir.mkdir(parents=True, exist_ok=True)
    img_paths = [str(p) for p in _sorted_images(full_imgs)]
    musetalk = options["musetalk"]

    info = {
        "avatar_id": avatar_id,
        "video_path": f"data/avatars/{avatar_id}/{video_path}",
        "source_path": f"data/avatars/{avatar_id}/{video_path}",
        "engine": "musetalk",
        "source_project": "Nova Avatar",
        "source_type": "user_upload",
        "green_screen": bool(options.get("green_screen", False)),
        "face_detector": options.get("face_detector", S3FD),
        **musetalk,
        "mouth_sharpen": options["mouth_sharpen"],
        "paste_interpolation": options["paste_interpolation"],
    }
    (work_dir / "avator_info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    report(30, "正在檢測人臉與關鍵點")
    try:
        coord_list, frame_list = get_landmark_and_bbox(
            img_paths,
            musetalk["bbox_shift"],
            info["face_detector"],
        )
    finally:
        release_face_detector()
    runtime_vae = _active_runtime_sd_vae()
    vae = _musetalk_vae()
    owns_vae = vae is not runtime_vae
    extra_margin = musetalk["extra_margin"]
    latents = []
    kept_coords = []
    kept_frames = []
    try:
        for bbox, frame in zip(coord_list, frame_list):
            if tuple(bbox) == COORD_PLACEHOLDER:
                continue
            x1, y1, x2, y2 = [int(v) for v in bbox]
            y2 = min(y2 + extra_margin, frame.shape[0])
            crop = frame[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            resized = cv2.resize(crop, (256, 256), interpolation=cv2.INTER_LANCZOS4)
            latents.append(vae.get_latents_for_unet(resized))
            kept_coords.append([x1, y1, x2, y2])
            kept_frames.append(frame)
    finally:
        # Release temporary SD-VAE encoder immediately after latent caching so
        # FaceParsing and subsequent steps do not overlap with VAE GPU memory.
        if owns_vae and vae is not None:
            if hasattr(vae, "release"):
                vae.release()
            del vae
            _release_cuda_cache()

    if not latents:
        raise BuildError("沒有檢測到人臉。請使用正面、閉嘴、臉部清晰的短影片")

    report(65, "正在生成口型遮罩")
    # Only frames with matching face coordinates and latents belong in the
    # playable cycle. Removed frames remain recoverable from source_path.
    for image_path in _sorted_images(full_imgs):
        image_path.unlink()
    fp = FaceParsing(
        left_cheek_width=musetalk["left_cheek_width"],
        right_cheek_width=musetalk["right_cheek_width"],
    )
    mask_coords = []
    for index, frame in enumerate(kept_frames):
        cv2.imwrite(str(full_imgs / f"{index:08d}.png"), frame)
        x1, y1, x2, y2 = kept_coords[index]
        mask, crop_box = get_image_prepare_material(
            frame,
            [x1, y1, x2, y2],
            fp=fp,
            mode=musetalk["parsing_mode"],
            upper_boundary_ratio=musetalk["upper_boundary_ratio"],
            expand=musetalk["expand"],
            mask_blur_ratio=musetalk["mask_blur_ratio"],
        )
        cv2.imwrite(str(mask_dir / f"{index:08d}.png"), mask)
        mask_coords.append(crop_box)
        if index == 0 or (index + 1) % 30 == 0:
            report(65 + int(25 * (index + 1) / len(kept_frames)), f"遮罩 {index + 1}/{len(kept_frames)}")

    leftover = list(full_imgs.glob("*.png"))
    keep = {f"{i:08d}.png" for i in range(len(kept_frames))}
    for path in leftover:
        if path.name not in keep:
            path.unlink(missing_ok=True)

    save_coords(work_dir / "coords.json", kept_coords)
    save_coords(work_dir / "mask_coords.json", mask_coords)
    torch.save(latents, work_dir / "latents.pt")
    del fp
    _release_cuda_cache()


def _release_cuda_cache() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _has_live_sd_vae_encoder(candidate) -> bool:
    inner = candidate
    for _ in range(4):
        if inner is None:
            return False
        inst_dict = getattr(inner, "__dict__", {})
        if "original" in inst_dict:
            inner = inst_dict["original"]
            continue
        break
    if inner is None:
        return False
    return (
        getattr(inner, "vae", None) is not None
        and hasattr(inner, "get_latents_for_unet")
    )


def _active_runtime_sd_vae():
    try:
        from src.server.state import state

        if (
            state.config is not None
            and getattr(state.config.model, "type", None) == "musetalk"
            and state.model is not None
            and _has_live_sd_vae_encoder(state.model[0])
        ):
            return state.model[0]
    except Exception:
        pass
    return None


def _musetalk_vae():
    runtime_vae = _active_runtime_sd_vae()
    if runtime_vae is not None:
        return runtime_vae

    import torch

    from src.avatars.musetalk.models.vae import VAE

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    vae = VAE(model_path=str(get_models_dir() / "sd-vae"))
    if hasattr(vae, "drop_decoder"):
        vae.drop_decoder()
    vae.vae = vae.vae.half().to(device) if device.type == "cuda" else vae.vae.to(device)
    return vae
