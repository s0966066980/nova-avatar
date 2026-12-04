# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""State of the greeting the stage plays when idle.

Owns the greeting text, the voice borrowed for a console trial, whether audio
has started, the console trial preparation task and the "returning to main"
flag. The turn fencing stays on the voice session and reaches this class only
through the callables given at construction. Everything here runs on the
session's event loop.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from nova_contracts.tts import strip_visual_markup
from nova_core.greetings.content import GreetingError
from nova_tts import config_section as tts_section


class GreetingPlayback:
    def __init__(
        self,
        *,
        tts: Callable[[], Any],
        is_idle: Callable[[], bool],
        begin_turn: Callable[[], str],
        speak: Callable[[str, str], None],
        cancel: Callable[[], None],
    ) -> None:
        self._tts = tts
        self._is_idle = is_idle
        self._begin_turn = begin_turn
        self._speak = speak
        self._cancel = cancel
        self.text = ""
        self.tts_voice: Optional[Any] = None
        self.started = False
        self.trial_preparation: Optional[Any] = None
        self.returning = False

    def start(self, text: str, *, playback_config: Any = None) -> str:
        """Queue fenced TTS without manufacturing a visitor history turn."""
        if not strip_visual_markup(text):
            raise GreetingError("招呼文案沒有可朗讀文字，請補上招呼內容")
        if not self._is_idle():
            raise RuntimeError("目前有其他對話，請等待播放結束")
        tts = self._tts()
        if playback_config is not None and tts is not None:
            self.tts_voice = tts.voice
            tts.set_voice(tts_section.voice(playback_config.tts))
        self.text = text
        self.started = False
        turn_id = self._begin_turn()
        try:
            self._speak(text, turn_id)
        except Exception:
            self._cancel()
            raise
        return turn_id

    def cancel_trial(self) -> None:
        task = self.trial_preparation
        if task is not None:
            task.cancel()
            self.trial_preparation = None

    def restore_voice(self) -> None:
        if self.tts_voice is not None:
            self._tts().set_voice(self.tts_voice)
            self.tts_voice = None
