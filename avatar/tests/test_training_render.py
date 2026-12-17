# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import pytest

from nova_render.training_render import source_indices

pytestmark = pytest.mark.avatar


def test_24fps_source_keeps_duration_and_reverses_at_each_end():
    forward = source_indices(144, 24)
    assert len(forward) == 150
    assert sorted(set(forward)) == list(range(144))
    assert source_indices(3, 25, 8) == [0, 1, 2, 2, 1, 0, 0, 1]


@pytest.mark.parametrize("fps", [0, -1, float("nan")])
def test_invalid_source_fps_is_rejected(fps):
    with pytest.raises(ValueError):
        source_indices(145, fps)


def test_render_rejects_unmanaged_avatar_before_loading_weights(tmp_path):
    from nova_render.training_render import render_video

    with pytest.raises(ValueError, match="MuseTalk"):
        render_video(None, tmp_path, {"avatar_id": "../outside", "seconds": 1})


def test_encoded_movie_has_synchronized_pcm_and_video(tmp_path):
    import shutil
    import wave

    import av
    import numpy as np

    from nova_render.training_render import encode_video

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is required for training")
    audio = tmp_path / "audio.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((1, 2, 16000, 16000, "NONE", ""))
        wav.writeframes(bytes(32000))
    output = tmp_path / "train.mp4"
    shape = (32, 32, 3)
    green = np.full(shape, [0, 255, 0], np.uint8)
    encode_video(output, [green] * 25, shape, audio)
    with av.open(str(output)) as movie:
        video = movie.streams.video[0]
        sound = movie.streams.audio[0]
        assert video.average_rate == 25
        assert video.frames == 25
        assert sound.duration * sound.time_base == video.duration * video.time_base == 1
        first = next(movie.decode(video=0)).to_ndarray(format="bgr24")
        assert first[:, :, 1].min() > 245


def test_incomplete_render_preserves_previous_clip(tmp_path):
    import numpy as np
    import shutil

    from nova_render.training_render import encode_video

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is required for training")
    output = tmp_path / "train.mp4"
    output.write_bytes(b"old")
    with pytest.raises(ValueError, match="影格大小"):
        encode_video(output, [np.zeros((32, 40, 3), np.uint8)], (32, 32, 3))
    assert output.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [output]
