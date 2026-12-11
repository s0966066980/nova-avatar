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
