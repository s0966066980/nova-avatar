# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""NVIDIA MagpieTTS Multilingual on this machine's GPU; see ``magpie_runtime``."""
from __future__ import annotations

from typing import Callable

import numpy as np

from nova_tts import magpie_runtime
from nova_tts.engines.prefetching import PrefetchingTTS
from nova_tts.spoken_numbers import spell_numbers
from nova_tts.voice_catalog import magpie_speaker


# The codec leaves noise this loud after the last word, for up to 0.4 s.
TAIL_NOISE_RMS = 0.004


def silence_tail(samples: np.ndarray, frame: int = 160, fade: int = 640) -> np.ndarray:
    """``samples`` with the noise after the last word faded out, so the mouth closes on time."""
    frames = samples[: samples.size // frame * frame].reshape(-1, frame)
    spoken = np.flatnonzero(np.sqrt(np.mean(np.square(frames), axis=1)) > TAIL_NOISE_RMS)
    if not spoken.size:
        return samples
    result = samples.copy()
    tail = result[(spoken[-1] + 1) * frame:]
    tail[:fade] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[: tail.size]
    tail[fade:] = 0.0
    return result


class MagpieTTS(PrefetchingTTS):
    LOG_NAME = "magpietts"

    def __init__(self, config, sink, *, runtime: magpie_runtime.MagpieRuntime | None = None) -> None:
        super().__init__(config, sink)
        self._runtime = runtime or magpie_runtime.runtime

    def process_tts(self, quit_event) -> None:
        with self._runtime.in_use():
            super().process_tts(quit_event)

    def txt_to_audio(self, msg: tuple[str, dict]) -> None:
        with self._runtime.in_use():
            super().txt_to_audio(msg)

    def _synthesize_fragment(
        self, text: str, textevent: dict, alive: Callable[[], bool] | None = None
    ) -> np.ndarray:
        language, voice = magpie_speaker(self.config.tts.ref_file)
        return silence_tail(self._runtime.synthesize(
            spell_numbers(text, language), language=language, voice=voice, alive=alive or (lambda: True)))
