# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""VAD 服務層：按配置建立即時語音的端點檢測器"""

from __future__ import annotations

from nova_core.vad.factory import create_vad_from_config


def _segmenter_kwargs(vad_config) -> dict:
    return {
        "speech_start_ms": getattr(vad_config, "speech_start_ms", 100),
        "min_speech_ms": getattr(vad_config, "min_speech_ms", 250),
        "min_silence_ms": getattr(vad_config, "min_silence_ms", 500),
        "speech_pad_ms": getattr(vad_config, "speech_pad_ms", 150),
        "max_speech_ms": getattr(vad_config, "max_speech_ms", 15000),
    }


def create_segmenter(vad_config, config=None):
    """
    按配置建立一個流式端點檢測器（給 WebSocket / WebRTC 音軌這類即時場景用）

    用法：
        segmenter = create_segmenter(state.config.vad)
        for seg in segmenter.process(pcm_chunk):
            ...  # seg.audio 是一整句話
    """
    from nova_core.vad.segmenter import VADSegmenter

    # Silero keeps recurrent state inside the model. Each microphone runs in
    # its own executor, so sharing the singleton here mixes conversations and
    # can corrupt native Torch state during concurrent inference/reset.
    vad = create_vad_from_config(vad_config, config=config)
    return VADSegmenter(vad, **_segmenter_kwargs(vad_config))


__all__ = ["create_segmenter"]
