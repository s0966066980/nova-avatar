# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import shutil
import wave

import av
import cv2
import numpy as np
import pytest


pytestmark = pytest.mark.avatar


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_epoch_preview_and_comparison_share_the_same_pose_and_audio(
    tmp_path, monkeypatch
):
    from nova_render import training_preview

    root = tmp_path / "idle" / "full_body_img"
    root.mkdir(parents=True)
    for i in range(3):
        cv2.imwrite(str(root / f"{i}.jpg"), np.full((64, 64, 3), i * 64, np.uint8))
    (tmp_path / "dataset").mkdir()
    np.save(tmp_path / "dataset" / "aud_hu.npy", np.zeros((150, 2, 1024), np.float32))
    with wave.open(str(tmp_path / "audio.wav"), "wb") as wav:
        wav.setparams((1, 2, 16000, 96000, "NONE", ""))
        wav.writeframes(bytes(192000))

    def fake_inference(folder, frames, features, indices):
        for i in indices:
            yield frames[i]

    monkeypatch.setattr(training_preview, "predict_frames", fake_inference)
    training_preview.preview(tmp_path, {"seconds": 6}, 5)
    metrics = training_preview.compare(tmp_path, {"seconds": 6})
    assert metrics["feather_fps"] > 0
    for filename, duration in (("preview-5.mp4", 5), ("feather.mp4", 6)):
        with av.open(str(tmp_path / filename)) as movie:
            video = movie.streams.video[0]
            audio = movie.streams.audio[0]
            assert video.frames == duration * 25
            assert audio.time_base * audio.duration == duration
            decoded = movie.decode(video=0)
            values = [next(decoded).to_ndarray(format="bgr24").mean() for _ in range(6)]
            assert values == pytest.approx([0, 64, 128, 128, 64, 0], abs=5)
