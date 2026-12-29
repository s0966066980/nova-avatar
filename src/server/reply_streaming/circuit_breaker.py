# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Content-free circuit breaker for the reply streaming pipeline."""
from __future__ import annotations

import time
from collections import deque
from typing import Callable

_CIRCUIT_OPEN_REPLIES = {
    "zh-TW": "我現在暫時無法回答，請稍後再試。",
    "en-US": "I cannot answer right now. Please try again in a moment.",
    "ja-JP": "ただいまお答えできません。しばらくしてからもう一度お試しください。",
    "ko-KR": "지금은 답변할 수 없습니다. 잠시 후 다시 시도해 주세요.",
}


def circuit_open_reply(language: str = "zh-TW") -> str:
    """Return the fixed spoken reply used while the circuit breaker is open."""
    return _CIRCUIT_OPEN_REPLIES.get(language, _CIRCUIT_OPEN_REPLIES["zh-TW"])


class ReplyCircuitBreaker:
    """Open after three recent failed turns and affect only later turns.

    While open, ``allows_streaming`` is False for ``cooldown_seconds`` and the
    caller ends a visitor turn with a fixed sentence instead of calling the LLM.
    After the cooldown the breaker is half-open: the next turn tries streaming,
    and its outcome closes the breaker or reopens it for another full cooldown.
    Only turns that tried streaming report an outcome.
    """

    def __init__(
        self,
        *,
        threshold: int = 3,
        window_seconds: float = 300.0,
        cooldown_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = threshold
        self._window_seconds = window_seconds
        self._cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._errors: deque[float] = deque()
        self._open = False
        self._opened_at = 0.0

    def allows_streaming(self) -> bool:
        """Whether the next turn may call the LLM: closed, or open past its cooldown."""
        self._prune()
        return not self._open or self._half_open()

    def record_pipeline_error(self) -> bool:
        """Return True only when this error newly opens the breaker."""
        self._prune()
        now = self._clock()
        self._errors.append(now)
        if self._open:
            # The half-open trial failed: wait a full cooldown again.
            self._opened_at = now
            return False
        if len(self._errors) < self._threshold:
            return False
        self._open = True
        self._opened_at = now
        return True

    def record_turn_success(self) -> None:
        """A successful streaming turn breaks the streak and closes the breaker."""
        self._open = False
        self._errors.clear()

    @property
    def is_open(self) -> bool:
        return self._open

    def _half_open(self) -> bool:
        return self._open and (self._clock() - self._opened_at) >= self._cooldown_seconds

    def _prune(self) -> None:
        cutoff = self._clock() - self._window_seconds
        while self._errors and self._errors[0] < cutoff:
            self._errors.popleft()
