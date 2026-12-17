# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from types import SimpleNamespace

import numpy as np
import pytest

from nova_render.feathertalk import (
    FUTURE_PICTURES,
    PCM_CHUNK,
    PCM_PER_PICTURE,
    START_BUFFER_SECONDS,
    StreamingPCM,
)


pytestmark = pytest.mark.avatar


def test_playback_and_lookahead_share_the_same_pcm_center():
    parent = SimpleNamespace(accepts_media=lambda *_: True)
    stream = StreamingPCM(parent)
    for seq in range((FUTURE_PICTURES + 1) * PCM_PER_PICTURE):
        stream.put_audio_frame(np.full(PCM_CHUNK, seq + 1, dtype=np.float32),
                               {"turn_id": "reply", "media_sequence": seq})
    for start in (0, 2, 4):
        batch, waveform, center = stream.take()
        assert [event["media_sequence"] for _, _, event in batch] == [start, start + 1]
        assert waveform[center * PCM_CHUNK * PCM_PER_PICTURE] == start + 1


def test_interrupt_discards_pcm_and_lookahead_from_the_previous_turn():
    generation = 0
    parent = SimpleNamespace(accepts_media=lambda event, _: event["generation"] == generation)
    stream = StreamingPCM(parent)

    def feed(value):
        for _ in range(3):
            stream.put_audio_frame(np.full(PCM_CHUNK, value, dtype=np.float32),
                                   {"turn_id": str(generation), "generation": generation})

    feed(1)
    assert stream.take()[1] is None
    stream.first_pending_at -= START_BUFFER_SECONDS
    assert stream.take()[1].max() == 1
    generation = 1
    stream.flush_talk()
    feed(2)
    assert stream.take()[1] is None
    stream.first_pending_at -= START_BUFFER_SECONDS
    batch, waveform, center = stream.take()
    assert all(event["generation"] == 1 for _, _, event in batch)
    assert center == 0
    assert np.array_equal(np.unique(waveform), [0, 2])


def test_generation_change_during_lookahead_does_not_render_an_empty_window():
    accepts = iter((True, True, False))
    parent = SimpleNamespace(accepts_media=lambda *_: next(accepts))
    stream = StreamingPCM(parent)
    stream.put_audio_frame(np.ones(PCM_CHUNK, dtype=np.float32), {"turn_id": "old"})
    batch, waveform, _ = stream.take()
    assert waveform is None
    assert all(frame_type == 1 for _, frame_type, _ in batch)


def test_odd_pcm_counts_keep_the_picture_index_aligned_with_the_window():
    parent = SimpleNamespace(accepts_media=lambda *_: True)
    stream = StreamingPCM(parent)
    for seq in range(3):
        stream.put_audio_frame(np.full(PCM_CHUNK, seq + 1, dtype=np.float32),
                               {"turn_id": "reply", "media_sequence": seq})
    stream.first_pending_at -= START_BUFFER_SECONDS
    _, _, first = stream.take()
    batch, waveform, second = stream.take()
    assert (first, second) == (0, 1)
    # The lone trailing chunk sits at the second picture's center.
    assert waveform[second * PCM_CHUNK * PCM_PER_PICTURE] == 3
    assert len(batch) == PCM_PER_PICTURE


def test_history_full_pins_the_index_at_the_history_window():
    from nova_render.feathertalk import HISTORY_PICTURES

    parent = SimpleNamespace(accepts_media=lambda *_: True)
    stream = StreamingPCM(parent)
    total = (HISTORY_PICTURES + FUTURE_PICTURES + 5) * PCM_PER_PICTURE
    for seq in range(total):
        stream.put_audio_frame(np.full(PCM_CHUNK, seq + 1, dtype=np.float32),
                               {"turn_id": "reply", "media_sequence": seq})
    stream.first_pending_at -= START_BUFFER_SECONDS
    for picture in range(HISTORY_PICTURES + 3):
        _, waveform, index = stream.take()
        assert index == min(picture, HISTORY_PICTURES)
        assert waveform[index * PCM_CHUNK * PCM_PER_PICTURE] == picture * PCM_PER_PICTURE + 1


def _renderer(monkeypatch, green_screens=None):
    from threading import Event

    from nova_render import catalog
    from nova_render.feathertalk import FeatherAssets, FeatherTalkRenderer

    flags = green_screens or {}
    monkeypatch.setattr(catalog, "avatar_uses_green_screen", lambda aid: flags.get(aid, False))
    model = SimpleNamespace(api=SimpleNamespace(FramePicker=lambda count: SimpleNamespace(
        next=lambda: 0, count=count)))
    frames = [np.zeros((2, 2, 3), np.uint8)] * 2
    config = SimpleNamespace(sessionid="s", audio=SimpleNamespace(fps=50), customopt=[],
                             model=SimpleNamespace(avatar_id="main"))
    renderer = FeatherTalkRenderer(config, model, FeatherAssets(frames, object()))
    renderer.process_frames = lambda *_args: None
    return renderer, Event(), FeatherAssets


def test_bind_profile_follows_the_new_avatars_green_screen_flag(monkeypatch):
    renderer, _, assets_type = _renderer(monkeypatch, {"main": False, "member": True})
    assert renderer._green_screen is False
    config = SimpleNamespace(sessionid=None, model=SimpleNamespace(avatar_id="member"))
    renderer.bind_profile(config, assets_type([np.zeros((2, 2, 3), np.uint8)] * 3, object()))
    assert renderer._green_screen is True
    assert renderer.picker.count == 3


def test_a_failed_prediction_keeps_the_render_loop_running(monkeypatch):
    renderer, quit_event, _ = _renderer(monkeypatch)
    calls = iter(range(10))
    speaking = ([(np.zeros(PCM_CHUNK, np.float32), 0, {})] * 2, np.zeros(4, np.float32), 0)

    def take():
        if next(calls) >= 2:
            quit_event.set()
        return speaking

    renderer.audio_stream.take = take
    outcomes = iter([RuntimeError("cuda oom"), np.full((2, 2, 3), 7, np.uint8)])

    def predict(*_args):
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    renderer._predict = predict
    renderer.render(quit_event)
    first, second = renderer.res_frame_queue.get_nowait(), renderer.res_frame_queue.get_nowait()
    assert first[0] is not None  # an idle frame keeps the speaking batch playable
    assert second[0].max() == 7


@pytest.mark.parametrize("idle_motion, indices", [(True, [0, 1]), (False, [0, 0])])
def test_idle_playback_only_advances_for_closed_mouth_material(monkeypatch, idle_motion, indices, idle_files):
    renderer, quit_event, assets_type = _renderer(monkeypatch)
    config = SimpleNamespace(sessionid=None, model=SimpleNamespace(avatar_id="member"))
    assets = assets_type(idle_files, object(), idle_motion=idle_motion)
    renderer.bind_profile(config, assets)
    calls = iter(range(3))

    def take():
        if next(calls) == 2:
            quit_event.set()
        return [(np.zeros(PCM_CHUNK), 1, None)] * 2, None, 0

    renderer.audio_stream.take = take
    renderer.render(quit_event)
    for expected in indices:
        prediction, idx, _, _ = renderer.res_frame_queue.get_nowait()
        assert prediction is None
        assert idx == expected


@pytest.fixture
def idle_files(tmp_path):
    from nova_render.feathertalk import FrameFiles
    import cv2

    for name in ("full_body_img", "landmarks"):
        (tmp_path / name).mkdir()
    idle = np.zeros((128, 128, 3), np.uint8)
    for idx in range(2):
        cv2.imwrite(str(tmp_path / "full_body_img" / f"{idx}.jpg"), idle)
        points = np.zeros((110, 2))
        points[90:] = [[44 + idx, 88], [84 + idx, 88]] * 10
        np.savetxt(tmp_path / "landmarks" / f"{idx}.lms", points, fmt="%d")
    return FrameFiles(tmp_path, 2)


def test_idle_return_blends_only_the_moving_mouth_and_flush_resets_it(idle_files):
    from nova_render.feathertalk import idle_transition

    idle = idle_files[0]
    transition = idle_transition(idle_files)
    transition.compose(np.full_like(idle, 255), index=0, is_speech=True, eventpoint={})
    output = transition.compose(idle, index=1, is_speech=False, eventpoint={})
    assert 0 < output[88, 65, 0] < 255
    assert not output[:30].any()
    transition.reset()
    assert not transition.compose(idle, index=0, is_speech=False, eventpoint={}).any()
