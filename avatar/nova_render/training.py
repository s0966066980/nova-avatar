# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Run the installed FeatherTalk training tools in isolated child processes."""

from __future__ import annotations

import os
import pickle
import re
import signal
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

import cv2
import numpy as np

from nova_core.utils.paths import get_models_dir
from nova_render.face_detectors import ANIME, S3FD, AnimeFaceDetector


def _tools() -> Path:
    package = find_spec("feathertalk")
    if package is None or not package.submodule_search_locations:
        raise RuntimeError("請先安裝 FeatherTalk 及其訓練工具")
    root = Path(next(iter(package.submodule_search_locations)))
    for name in (
        "train.py",
        "data_utils/process.py",
        "data_utils/scrfd_2.5g_kps.onnx",
        "data_utils/checkpoint_epoch_335.pth.tar",
        "data_utils/mean_face.txt",
    ):
        if not (root / name).is_file():
            raise RuntimeError(f"請補齊 FeatherTalk 的 {name}")
    return root


class _AnimeFaces:
    """The anime detector behind the interface of FeatherTalk's own SCRFD."""

    def __init__(self, *_args, **_kwargs) -> None:
        self._detector = AnimeFaceDetector()

    def detect(self, image):
        faces = self._detector.detect_from_image(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        if not faces:
            raise ValueError("動漫臉偵測器在影格中找不到臉")
        x1, y1, x2, y2 = faces[0][:4]
        # Upstream only uses the eye points for a rotation it never applies.
        return np.array([[x1, y1, x2 - x1, y2 - y1]]), [0], np.zeros((1, 5, 2))


def use_anime_faces() -> None:
    """Called in the preprocessing child, whose working directory holds this module."""
    import get_landmark  # pyright: ignore[reportMissingImports]

    get_landmark.SCRFD = _AnimeFaces


def _frame_count(video: Path) -> int:
    capture = cv2.VideoCapture(str(video))
    try:
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if capture.get(cv2.CAP_PROP_FPS) != 25 or count < 2:
            raise ValueError("請確認影片可讀取、至少兩幀且為 25 FPS")
        return count
    finally:
        capture.release()


def _run(args, cwd, log, control, observe=None):
    # FeatherTalk forks ffmpeg and data loader workers. Stop the whole process
    # group on cancellation, including when a progress callback raises.
    requested = control()
    if requested in ("pause", "cancel"):
        return requested
    with log.open("wb") as output, log.open("rb") as reader:
        child = subprocess.Popen(
            # Its own session outlives a killed backend, so the kernel ends it with us.
            ["setpriv", "--pdeathsig", "KILL", sys.executable, "-u", *args],
            cwd=cwd,
            start_new_session=True,
            stdout=output,
            stderr=subprocess.STDOUT,
            env={**os.environ, "OMP_NUM_THREADS": "1", "OPENCV_FOR_THREADS_NUM": "2"},
        )
        try:
            while True:
                done = child.poll() is not None
                action = control()
                if observe and observe(reader.read(), done, action):
                    return "pause"
                if action == "cancel" or (action == "pause" and not observe):
                    return action
                if done:
                    break
                sleep(0.25)
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
        if child.returncode:
            reader.seek(max(0, log.stat().st_size - 4096))
            if b"out of memory" in reader.read().lower():
                raise MemoryError("GPU 顯存不足")
            raise RuntimeError(f"FeatherTalk 執行失敗，請檢查 {log.name}")
    return "completed"


def _verify_frames(directory: Path, count: int) -> None:
    if len(list((directory / "full_body_img").glob("*.jpg"))) != count:
        raise ValueError("擷取影格數與影片長度不符")
    for index in range(count):
        if not (directory / "full_body_img" / f"{index}.jpg").stat().st_size:
            raise ValueError(f"第 {index} 幀影像損壞")
        points = np.loadtxt(directory / "landmarks" / f"{index}.lms")
        if points.shape != (110, 2) or not np.isfinite(points).all():
            raise ValueError(f"第 {index} 幀臉部關鍵點無效")


def _prepare(folder: Path, idle: bool, control, face_detector: str) -> str:
    folder = folder.resolve()
    source = folder / ("idle.mp4" if idle else "train.mp4")
    count = _frame_count(source)
    target = folder / ("idle" if idle else "dataset")
    if target.is_dir() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns:
        try:
            _verify_dataset(target, count, idle)
        except (OSError, ValueError):
            pass  # Rebuild a damaged or partially cleared cache.
        else:
            return "completed"

    tools = _tools() / "data_utils"
    # FeatherTalk's own SCRFD serves real faces, so S3FD changes nothing here.
    patch = "from nova_render.training import use_anime_faces; use_anime_faces(); " if face_detector == ANIME else ""
    with TemporaryDirectory(dir=folder) as temp:
        staging = Path(temp) / "data"
        staging.mkdir()
        video = staging / source.name
        os.link(source, video)
        if idle:
            # No audio input for idle poses. Run just the image processing
            # stages in FeatherTalk's data_utils working directory.
            (staging / "landmarks").mkdir()
            args = [
                "-c",
                patch + "import process,sys; process.extract_images(sys.argv[1]); "
                "process.get_landmark(sys.argv[1], sys.argv[2])",
                video,
                staging / "landmarks",
            ]
        else:
            weights = get_models_dir() / "feathertalk/feather_hubert.pth"
            if not weights.is_file():
                raise RuntimeError("請先安裝 feather_hubert.pth")
            args = ["-c", patch + "import process; process.main()",
                    video, "--feather_hubert_checkpoint", weights]
        status = _run(args, tools, folder / f"{target.name}.log", control)
        if status != "completed":
            return status
        video.unlink()
        _verify_dataset(staging, count, idle)
        if target.exists():
            target.rename(Path(temp) / "old")
        staging.rename(target)
    return "completed"


def _verify_dataset(directory: Path, count: int, idle: bool) -> None:
    _verify_frames(directory, count)
    if not idle:
        features = np.load(directory / "aud_hu.npy", mmap_mode="r")
        if features.shape[1:] != (2, 1024) or abs(len(features) - count) > 2:
            raise ValueError("請檢查訓練影片的音訊長度與影格同步")


def prepare(folder: Path, control=lambda: "", face_detector: str = S3FD) -> str:
    return _prepare(folder, False, control, face_detector)


def prepare_idle(folder: Path, control=lambda: "", face_detector: str = S3FD) -> str:
    return _prepare(folder, True, control, face_detector)


def _valid_checkpoint(path: Path, epoch: int, architecture: str) -> bool:
    import torch

    try:
        state = torch.load(path, map_location="cpu", weights_only=True)
        config = state["model_config"]
        return (
            state["epoch"] == epoch - 1
            and config["model_type"] == architecture
            and not config["reparameterized"]
            and bool(state["model"])
            and bool(state["optimizer"]["param_groups"])
        )
    except (
        EOFError,
        KeyError,
        ValueError,
        TypeError,
        OSError,
        RuntimeError,
        pickle.UnpicklingError,
    ):
        return False


def _saved_epochs(directory: Path):
    return sorted(
        (int(p.stem) + 1 for p in directory.glob("*.pth") if p.stem.isdigit()),
        reverse=True,
    )


def _publish_checkpoint(directory: Path, epoch: int):
    # The external trainer overwrites last.pth in place. Publish our own link
    # only after a complete numbered checkpoint has been validated.
    link = directory / ".latest"
    link.unlink(missing_ok=True)
    link.hardlink_to(directory / f"{epoch - 1}.pth")
    link.replace(directory / "last.pth")
    for previous in _saved_epochs(directory)[4:]:
        (directory / f"{previous - 1}.pth").unlink()


def _run_epochs(folder, architecture, epochs, batch, progress, control):
    directory = folder / "checkpoints"
    directory.mkdir(exist_ok=True)
    candidates = _saved_epochs(directory)
    completed = 0
    for epoch in candidates:
        if _valid_checkpoint(directory / f"{epoch - 1}.pth", epoch, architecture):
            completed = epoch
            _publish_checkpoint(directory, epoch)
            break
    if candidates and not completed:
        raise ValueError("檢查點損壞或模型架構不符，請還原訓練資料或重新訓練")
    if completed > epochs:
        raise ValueError("續訓總輪數須高於已完成輪數")
    if completed == epochs:
        progress(checkpoint=completed)
        return "completed"

    with TemporaryDirectory(dir=directory) as pending:
        args = [
            "train.py",
            "--dataset_dir",
            folder / "dataset",
            "--save_dir",
            pending,
            "--model",
            architecture,
            "--epochs",
            str(epochs),
            "--batchsize",
            str(batch),
        ]
        if completed:
            args.extend(["--resume", directory / "last.pth"])

        previous = completed
        tail = b""

        def observe(data, done, action):
            nonlocal previous, tail
            # tqdm rounds percentages before the final batch. Compare frame counts.
            tail += data
            for match in re.finditer(
                rb"Epoch (\d+)/\d+:\s*100%\|[^\r\n|]*\|\s*(\d+)/(\d+)\s"
                rb"[^\r\n]*?loss=([0-9.eE+-]+)[,\]]", tail
            ):
                epoch = int(match[1])
                if epoch > previous and match[2] == match[3]:
                    progress(epoch=epoch, loss=float(match[4]))
                    previous = epoch
            tail = tail[-1024:]
            for epoch in sorted(_saved_epochs(Path(pending))):
                source = Path(pending) / f"{epoch - 1}.pth"
                if not _valid_checkpoint(source, epoch, architecture):
                    if done:
                        raise ValueError(f"第 {epoch} 輪檢查點不完整")
                    continue
                source.replace(directory / source.name)
                _publish_checkpoint(directory, epoch)
                if epoch == 5 or epoch % 25 == 0 or epoch == epochs:
                    progress(checkpoint=epoch)
                if action == "pause" and epoch < epochs:
                    return True
            return False

        result = _run(args, _tools(), folder / "training.log", control, observe)
    if result == "completed" and not (directory / f"{epochs - 1}.pth").is_file():
        raise RuntimeError("訓練結束但未產生最終權重")
    return result


def train(folder: Path, options: dict, progress, control) -> str:
    """Train or continue up to the requested total epoch count."""
    architecture = options.get("architecture", "feathertalk")
    epochs = options.get("epochs", 60)
    batch = options.get("batch_size", 8)
    if architecture not in ("feathertalk", "mobileone"):
        raise ValueError("請選擇 FeatherTalk 或 MobileOne")
    if not all(type(n) is int and n > 0 for n in (batch, epochs)):
        raise ValueError("訓練輪數及批次大小須為正整數")
    folder = folder.resolve()
    status = prepare(folder, control, options.get("face_detector", S3FD))
    if status != "completed":
        return status
    while True:
        try:
            return _run_epochs(folder, architecture, epochs, batch, progress, control)
        except MemoryError:
            if batch == 1:
                raise
            batch //= 2
            progress(
                batch_size=batch, adjustment=f"顯存不足，批次大小降為 {batch} 後重試"
            )
