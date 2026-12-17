# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Glue between one voice session and its per-turn ``TurnMetrics``.

Threading: ``mark_*``, ``observe_*`` and ``record_stale_drop`` may be called
from renderer and TTS threads. They mutate ``TurnMetrics`` directly, which has
no lock; the values are idempotent marks and durations. ``stage_reporter`` is
the only path that marshals onto the session loop with ``call_soon_threadsafe``.
"""
from __future__ import annotations

from typing import Callable, Optional

from nova_core.server.recent_keys import RecentKeys
from nova_core.server.reply_streaming.metrics import TurnMetrics
from nova_core.utils.logging import logger


class TurnMetricsRecorder:
    def __init__(
        self,
        clock: Callable[[], float],
        test_result_sink: Optional[Callable[[dict], object]],
        *,
        emit: Callable[..., None],
        played_text: Callable[[], str],
        is_current: Callable[[str, int], bool],
    ) -> None:
        self._clock = clock
        self.test_result_sink = test_result_sink
        self._emit = emit
        self._played_text = played_text
        self._is_current = is_current
        self.current: Optional[TurnMetrics] = None
        self.emitted_turns = RecentKeys(64)

    def begin(self, turn_id: str) -> None:
        if self.current is None or self.current.snapshot()["turn_id"] != turn_id:
            self.current = TurnMetrics(turn_id, clock=self._clock)

    def snapshot(self) -> Optional[dict]:
        """Return the latest turn's content-free baseline measurements."""
        if self.current is None:
            return None
        return self.current.snapshot()

    def emit_turn(self, terminal_reason: str, *, turn_id: Optional[str]) -> None:
        if (
            not turn_id
            or turn_id in self.emitted_turns
            or self.current is None
        ):
            return
        snapshot = self.current.snapshot()
        if snapshot.get("turn_id") != turn_id:
            return
        self.emitted_turns.add(turn_id)
        metric_payload = {
            "turn_id": turn_id,
            "terminal_reason": terminal_reason,
            "metrics": snapshot,
        }
        if callable(self.test_result_sink):
            try:
                self.test_result_sink(
                    {
                        **metric_payload,
                        "assistant_response": self._played_text(),
                    }
                )
            except Exception:
                logger.exception("Persisting voice test result failed")
        self._emit(
            "turn_metrics",
            **metric_payload,
        )

    def record_stale_drop(self, stage: str, reason: str) -> None:
        if self.current is not None:
            self.current.record_stale_drop(stage, reason)

    def observe_media_timing(
        self,
        *,
        media_debt_seconds: Optional[float] = None,
        av_offset_seconds: Optional[float] = None,
    ) -> None:
        """Record outbound queue and A/V timing without accepting media content."""
        if self.current is None:
            return
        if media_debt_seconds is not None:
            self.current.observe_media_debt(media_debt_seconds)
        if av_offset_seconds is not None:
            self.current.observe_av_offset(av_offset_seconds)

    def observe_audio_pacing(
        self,
        *,
        lag_seconds: float = 0.0,
        rebase_count: int = 0,
        min_release_interval_seconds: Optional[float] = None,
        catch_up_burst_count: int = 0,
    ) -> None:
        if self.current is None:
            return
        self.current.observe_audio_pacing(
            lag_seconds=lag_seconds,
            rebase_count=rebase_count,
            min_release_interval_seconds=min_release_interval_seconds,
            catch_up_burst_count=catch_up_burst_count,
        )

    def observe_tts_onset_preroll_ms(self, milliseconds: float) -> None:
        if self.current is None:
            return
        self.current.observe_tts_onset_preroll_ms(milliseconds)

    def observe_tts_retry(self, *, after_commit: bool) -> None:
        if self.current is None:
            return
        self.current.observe_tts_retry(after_commit=after_commit)

    def mark_stage_start(self, stage: str) -> None:
        if self.current is not None:
            self.current.mark_stage_start(stage)

    def mark_stage_end(self, stage: str) -> None:
        if self.current is not None:
            self.current.mark_stage_end(stage)

    def stage_reporter(self, loop, turn_id: str, generation: int):
        """Deliver a worker-thread stage duration to this turn on its loop."""
        def deliver(stage: str, seconds: float) -> None:
            if self.current is not None and self._is_current(turn_id, generation):
                self.current.record_stage_duration(stage, seconds)

        def report(stage: str, seconds: float) -> None:
            try:
                loop.call_soon_threadsafe(deliver, stage, seconds)
            except RuntimeError:
                logger.debug("Dropped %s timing: session loop closed", stage)

        return report
