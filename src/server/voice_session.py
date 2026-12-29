# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""One WebRTC microphone session and its server-owned conversation turns.

The class deliberately exposes only audio/control input and an event sink.  VAD
buffers, turn identity, stale-result protection and STT -> LLM -> TTS ordering
remain private so routes and UI cannot accidentally create competing pipelines.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import RLock
import time
from typing import Callable, Optional
from uuid import uuid4

import numpy as np
from av.audio.resampler import AudioResampler

from src.knowledge.service import get_knowledge_service  # noqa: F401
from src.knowledge.settings import DEFAULT_REFUSAL_MESSAGE, avatar_settings
from src.llm.rules import snapshot_from_config
from src.llm.service import (
    clear_session_history,
    commit_session_history,
    llm_response,  # noqa: F401
    prepare_spoken_history,  # noqa: F401
    session_history,  # noqa: F401
)
from src.server.reply_streaming.circuit_breaker import ReplyCircuitBreaker
from src.server.reply_streaming.metrics import TurnMetrics
from src.server.reply_streaming.turn import TurnContext, TurnEnvelope
from src.server.voice import audio_capture, events, playback, turn_runner
from src.server.voice.turn_runner import speech_input_rejection_reason  # noqa: F401
from src.utils.logging import logger
from src.weather import resolve_weather_plan, weather_service  # noqa: F401

EventSink = Callable[[str], None]
TestResultSink = Callable[[dict], object]
OUTPUT_STALL_FRAMES = 50  # one second at the 20 ms audio commit clock


class VoiceTurnSession:
    """Own the complete lifetime of hands-free turns for one peer connection."""

    def __init__(
        self,
        sessionid: int,
        config,
        avatar,
        *,
        clock: Callable[[], float] = time.monotonic,
        presenter: str = "console",
        test_result_sink: Optional[TestResultSink] = None,
    ) -> None:
        self.sessionid = sessionid
        self.config = config
        self.avatar = avatar
        self._presenter = presenter if presenter in {"console", "stage"} else "console"
        self._event_sink: Optional[EventSink] = None
        self._test_result_sink = test_result_sink
        self._sequence = 0
        self._turn_id: Optional[str] = None
        self._generation = 0
        self._capture_requested = True
        self._gate_open = False
        self._manual_pause = False
        self._closed = False
        from src.server.conversations import configure_avatar, defaults

        self._conversation = defaults(getattr(avatar, "config", None) or config)
        self._settings_switching = False
        self._pending_history_limit = None
        self._settings_lock = asyncio.Lock()
        configure_avatar(avatar, self._conversation)
        self._prepare_error = ""
        self._preparing = False
        self._segmenter = None
        self._asr = None
        self._track_task: Optional[asyncio.Task] = None
        self._turn_task: Optional[asyncio.Task] = None
        self._tail_task: Optional[asyncio.Task] = None
        self._finalize_task: Optional[asyncio.Task] = None
        self._output_active = False
        self._metrics_clock = clock
        self._metrics: Optional[TurnMetrics] = None
        self._turn_context: Optional[TurnContext] = None
        self._rules_snapshot = None
        self._assistant_profile_snapshot = None
        self._rag_snapshot = {
            "enabled": False,
            "dataset_ids": [],
            "document_ids": [],
            "strict_grounding": True,
            "refusal_message": DEFAULT_REFUSAL_MESSAGE,
        }
        self._weather_snapshot = None
        self._weather_confirmed: dict[str, str] = {}
        self._circuit_breaker = ReplyCircuitBreaker(clock=clock)
        # Set per visitor turn: the open breaker ends the turn with a fixed
        # sentence instead of calling the LLM.
        self._circuit_refused = False
        self._turn_origin = "visitor"
        self._fragment_lock = RLock()
        self._fragment_texts: dict[int, str] = {}
        self._played_fragment_sequences: set[int] = set()
        self._ended_fragment_sequences: set[int] = set()
        self._played_fragments: list[str] = []
        self._history_finalized_turns: dict[str, None] = {}
        self._metrics_emitted_turns: dict[str, None] = {}
        self._board_display_receipts: set[tuple[str, str, int, str]] = set()
        self._conversation_dirty = False
        self._conversation_epoch = 0
        self._stage_recommended_prompts: list[str] = []
        self._stage_greeting_task: Optional[asyncio.Task] = None
        self._idle_reset_task: Optional[asyncio.Task] = None
        from src.server.attachments import AttachmentStore

        self.attachments = AttachmentStore()
        self._attachment_busy = 0
        self._composer_editing = False
        self._client_request_id = None
        self._cancelled_text_requests: set[str] = set()
        self._llm_finished = False
        self._media_player = None
        self._event_loop: Optional[asyncio.AbstractEventLoop] = None
        self._silent_output_frames = 0
        self._tts_pending_silent_frames = 0
        timeout_sec = float(
            getattr(
                getattr(self.config, "reply_streaming", None),
                "inter_fragment_timeout_seconds",
                5.0,
            )
            or 5.0
        )
        self._inter_fragment_stall_frames = max(
            OUTPUT_STALL_FRAMES, int(timeout_sec / 0.02)
        )
        self._segmenter_reset_pending = True
        self._resampler = AudioResampler(format="s16", layout="mono", rate=16000)
        # Silero/PyTorch must never run on aiohttp/aiortc's media event loop.
        # One worker preserves the segmenter's stateful frame ordering.
        self._voice_executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=f"voice-input-{sessionid}",
        )
        configure_media_fence = getattr(self.avatar, "configure_media_fence", None)
        if callable(configure_media_fence):
            configure_media_fence(
                media_guard=self.accepts_media,
                on_stale_drop=self.record_stale_drop,
                on_fragment_queued=self.register_fragment,
                on_fragment_failed=self.on_fragment_synthesis_failed,
                fragment_playback_committed=self.fragment_playback_committed,
                fragment_playback_ended=self.fragment_playback_ended,
                on_tts_onset_preroll_ms=self.observe_tts_onset_preroll_ms,
                on_tts_retry=self.observe_tts_retry,
                on_stage_end=self.mark_stage_end,
                on_llm_chunk=self._on_llm_chunk,
            )

    async def _warm_knowledge_embedding(self) -> None:
        await audio_capture.warm_knowledge_embedding(self)

    async def prepare(self) -> None:
        """Prewarm Silero and STT before the session may announce listening."""
        if not bool(getattr(self.config.vad, "enabled", True)):
            self._preparing = False
            self._close_gate()
            await self._warm_knowledge_embedding()
            self._emit("state", state="paused")
            return
        self._preparing = True
        self._close_gate()
        self._emit("state", state="preparing")
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(None, self._prepare_sync)
            if self._conversation["locale"] != "zh-TW":
                from src.server.conversations import warm_voice

                await warm_voice(self.config, self._conversation)
            await self._warm_knowledge_embedding()
        except Exception as exc:
            self._preparing = False
            self._prepare_error = str(exc)
            self._gate_open = False
            logger.exception("Voice session prewarm failed")
            self._emit("state", state="degraded", error=self._prepare_error)
            return
        self._preparing = False
        self._refresh_gate()

    def _prepare_sync(self) -> None:
        audio_capture.prepare_sync(self)

    def attach_event_sink(self, sink: EventSink) -> None:
        self._event_sink = sink
        self._emit("conversation_settings", **self._conversation)
        if self._prepare_error:
            self._emit("state", state="degraded", error=self._prepare_error)
        else:
            self._refresh_gate()
        self._schedule_stage_greeting()

    @property
    def event_sink_ready(self) -> bool:
        """Whether asynchronous text/voice reply events have a destination."""
        return self._event_sink is not None

    def detach_event_sink(self) -> None:
        self._event_sink = None
        self._close_gate()

    def attach_media_player(self, player) -> None:
        self._media_player = player
        configure_audio_output = getattr(self.avatar, "configure_audio_output", None)
        reply_streaming = getattr(self.config, "reply_streaming", None)
        if (
            callable(configure_audio_output)
            and bool(getattr(reply_streaming, "decoupled_audio_clock", False))
        ):
            try:
                configure_audio_output(player.audio, asyncio.get_running_loop())
            except RuntimeError:
                logger.debug("audio output fan-out deferred: no running event loop")

    def handle_control(self, raw_message: str) -> None:
        events.handle_control(self, raw_message)

    def start_track(self, track) -> None:
        if self._track_task:
            self._track_task.cancel()
        self._track_task = asyncio.create_task(self._consume_track(track))

    async def _apply_conversation_control(
        self, values: dict, *, skip_melo_warm: bool = False
    ) -> bool:
        try:
            await self.apply_conversation(values, skip_melo_warm=skip_melo_warm)
            return True
        except (ValueError, RuntimeError, TypeError) as exc:
            if not getattr(exc, "_conversation_error_emitted", False):
                self._emit("conversation_settings_error", error=str(exc), **self._conversation)
            return False

    async def apply_conversation(
        self, values: dict, *, skip_melo_warm: bool = False
    ) -> None:
        from src.config.locale import FOUR_LOCALE_MAIN_TTS_ENGINES, LOCALE_SPECS, VOICE_FIELDS
        from src.llm.service import set_session_history_limit
        from src.server.conversations import (
            check_language_support,
            configure_avatar,
            resolve_asr_language,
            validate,
            warm_voice,
        )

        async with self._settings_lock:
            candidate = validate(values, self._conversation, config=self.config)
            locale_changed = candidate["locale"] != self._conversation["locale"]
            language_change = any(
                candidate[key] != self._conversation[key]
                for key in ("locale", *VOICE_FIELDS)
            )
            if language_change:
                tts_type = getattr(self.config.tts, "type", "")
                if (
                    tts_type not in set(FOUR_LOCALE_MAIN_TTS_ENGINES)
                    and any(candidate[key] != self._conversation[key] for key in VOICE_FIELDS)
                ):
                    raise ValueError("voice_controls_require_edge_tts")
                check_language_support(self.config, candidate["locale"])
                capture, paused = self._capture_requested, self._manual_pause
                self._settings_switching = True
                self._emit("conversation_settings_pending")
                self._close_gate()
                try:
                    await self.interrupt()
                    if self._closed:
                        raise RuntimeError("對話已結束")
                    if not (skip_melo_warm and tts_type == "melotts"):
                        await warm_voice(self.config, candidate)
                    if tts_type == "googletts":
                        for spec in LOCALE_SPECS:
                            if (
                                spec.code != candidate["locale"]
                                and candidate[spec.voice_field]
                                != self._conversation[spec.voice_field]
                            ):
                                await warm_voice(
                                    self.config, {**candidate, "locale": spec.code}
                                )
                    if self._closed:
                        raise RuntimeError("對話已結束")
                    # Old media is fenced before changing the per-avatar config.
                    configure_avatar(self.avatar, candidate)
                except Exception as exc:
                    err_code = (
                        str(exc)
                        if str(exc) == "google_credentials_not_ready"
                        else "voice_unavailable"
                    )
                    self._emit(
                        "conversation_settings_error",
                        error=err_code,
                        **self._conversation,
                    )
                    try:
                        setattr(exc, "_conversation_error_emitted", True)
                    except AttributeError:
                        pass
                    raise
                finally:
                    self._settings_switching = False
                    self._capture_requested, self._manual_pause = capture, paused
                    self._refresh_gate()
            limit = candidate["history_max_messages"]
            if (
                self._turn_id is not None
                or self._turn_task is not None
                or self._output_active
            ):
                self._pending_history_limit = limit
                candidate["history_max_messages"] = self._conversation[
                    "history_max_messages"
                ]
            else:
                self._pending_history_limit = None
                set_session_history_limit(self.sessionid, limit)
            self._conversation = candidate
            configure_avatar(self.avatar, candidate)
            if locale_changed:
                clear_session_history(self.sessionid)
                self._board_display_receipts.clear()
                self._emit("board_clear")
            if (
                language_change
                and self._asr is not None
                and getattr(self._asr, "supports_language_options", False) is True
            ):
                self._asr.set_language(
                    resolve_asr_language(self.config, candidate.get("locale"))
                )
            self._emit("conversation_settings", **self._conversation)

    async def _consume_track(self, track) -> None:
        await audio_capture.consume_track(self, track)

    def _segment_pcm_sync(self, pcm: np.ndarray):
        return audio_capture.segment_pcm_sync(self, pcm)

    async def feed_pcm(self, pcm: np.ndarray) -> None:
        """Feed mono 16 kHz int16 PCM; intentionally a small testable seam."""
        await audio_capture.feed_pcm(self, pcm)

    async def start_text_turn(
        self, text: str, *, interrupt: bool = True, attachments=None, request_id=None
    ) -> dict:
        """Start a typed turn through the same reply pipeline as speech."""
        text = str(text or "").strip()
        selected = self.attachments.selection if attachments is None else attachments
        self.attachments.validate_selection(selected)
        if not text and not selected:
            raise ValueError("文字訊息不可為空")
        if self._closed:
            raise RuntimeError("語音工作階段已關閉")
        if request_id and request_id in self._cancelled_text_requests:
            raise ValueError("cancelled")
        if interrupt and (
            self._turn_id is not None
            or self._turn_task is not None
            or self._output_active
        ):
            await self.interrupt()
        if self._turn_id is not None or self._turn_task is not None:
            raise RuntimeError("上一個對話輪次尚未結束")
        if request_id and request_id in self._cancelled_text_requests:
            raise ValueError("cancelled")
        self.attachments.select(selected, submitted=True)
        self._turn_id = uuid4().hex
        self._start_turn_context(self._turn_id)
        self._client_request_id = request_id
        # Text and console-test turns own the same single-turn session as
        # microphone turns. Pause capture before yielding to the LLM task so
        # VAD cannot replace this turn ID while it is waiting for first audio.
        self._close_gate()
        self._metrics.mark_speech_end()
        generation = self._generation
        turn_id = self._turn_id
        self._turn_task = asyncio.create_task(
            self._process_text_turn(text, turn_id, generation)
        )
        return {"turn_id": turn_id, "delivery": "events"}

    async def start_read_aloud_turn(self, text: str, *, interrupt: bool = True) -> dict:
        """Send fixed text to TTS with the normal capture and media fences."""
        text = str(text or "").strip()
        if not text:
            raise ValueError("朗讀文字不可為空")
        if self._closed:
            raise RuntimeError("語音工作階段已關閉")
        if interrupt and (
            self._turn_id is not None
            or self._turn_task is not None
            or self._output_active
        ):
            await self.interrupt()
        if self._turn_id is not None or self._turn_task is not None:
            raise RuntimeError("上一個對話輪次尚未結束")
        self._turn_id = uuid4().hex
        self._start_turn_context(self._turn_id, origin="read_aloud")
        self._event_loop = asyncio.get_running_loop()
        self._close_gate()
        self._metrics.mark_speech_end()
        self._llm_finished = True
        envelope = {
            "turn_id": self._turn_id,
            "generation": self._generation,
            "fragment_sequence": 0,
        }
        self._emit("state", state="tts_ready", turn_id=self._turn_id)
        try:
            self.avatar.put_msg_txt(text, envelope)
        except Exception:
            if self._turn_context is not None and not self._turn_context.terminal:
                self._turn_context.fail("tts_error")
            self._turn_id = None
            self._refresh_gate()
            raise
        return {"turn_id": self._turn_id, "delivery": "events"}

    async def cancel_text_request(self, request_id: str) -> None:
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 64:
            raise ValueError("invalid_request")
        if len(self._cancelled_text_requests) >= 128:
            self._cancelled_text_requests.pop()
        self._cancelled_text_requests.add(request_id)
        if request_id == self._client_request_id:
            await self.interrupt()

    async def _finalize_capture(self) -> None:
        await audio_capture.finalize_capture(self)

    async def _process_turn(
        self,
        audio: np.ndarray,
        sample_rate: int,
        turn_id: str,
        generation: int,
        *,
        speech_ms: int = 0,
    ) -> None:
        await turn_runner.process_speech_turn(
            self, audio, sample_rate, turn_id, generation, speech_ms=speech_ms
        )

    async def _process_text_turn(
        self, text: str, turn_id: str, generation: int
    ) -> None:
        await turn_runner.process_text_turn(self, text, turn_id, generation)

    def _handle_turn_error(
        self, exc: Exception, turn_id: str, generation: int
    ) -> None:
        turn_runner.handle_turn_error(self, exc, turn_id, generation)

    def on_output_audio(self, active: bool) -> None:
        """Called from the outbound WebRTC audio track for frame-accurate gating."""
        playback.on_output_audio(self, active)

    def register_fragment(self, text: str, eventpoint: dict) -> bool:
        """Register private fragment text before TTS; never expose it early."""
        return playback.register_fragment(self, text, eventpoint)

    def on_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
        """Marshal a TTS-worker failure onto the session event loop."""
        playback.on_fragment_synthesis_failed(self, eventpoint, reason)

    def _handle_fragment_synthesis_failure(
        self, eventpoint: dict, reason: str
    ) -> None:
        playback.handle_fragment_synthesis_failure(self, eventpoint, reason)

    def fragment_playback_committed(self, eventpoint: dict) -> bool:
        """True after a non-silent WebRTC frame for this fragment has been sent."""
        return playback.fragment_playback_committed(self, eventpoint)

    def fragment_playback_ended(self, eventpoint: dict) -> bool:
        return playback.fragment_playback_ended(self, eventpoint)

    def on_output_audio_frame(self, eventpoint: dict, active: bool) -> None:
        """Commit subtitle/text only after a current non-silent audio frame."""
        playback.on_output_audio_frame(self, eventpoint, active)

    @property
    def played_assistant_text(self) -> str:
        return playback.played_assistant_text(self)

    def _all_registered_fragments_ended(self) -> bool:
        return playback.all_registered_fragments_ended(self)

    def _has_unended_fragments(self) -> bool:
        return playback.has_unended_fragments(self)

    def _tts_has_pending_work(self) -> bool:
        return playback.tts_has_pending_work(self)

    def _fail_playback_turn(
        self, *, reason_prefix: str = "playback_error", error_code: str | None = None
    ) -> None:
        playback.fail_playback_turn(
            self, reason_prefix=reason_prefix, error_code=error_code
        )

    def _counts_toward_circuit(self) -> bool:
        """Only visitor turns that tried the LLM judge the pipeline."""
        return self._turn_origin == "visitor" and not self._circuit_refused

    async def _finish_tail_guard(self) -> None:
        await playback.finish_tail_guard(self)

    async def interrupt(self) -> None:
        """Cancel the old turn, flush all queued speech, then reopen after a tail guard."""
        interrupted_turn_id = self._turn_id
        if self._metrics is not None:
            self._metrics.mark_interrupt()
        if self._turn_context is not None:
            self._turn_context.cancel("interrupt")
        self._commit_history("interrupt")
        self._generation += 1
        gen = self._generation
        self._close_gate()
        if self._turn_task:
            self._turn_task.cancel()
            self._turn_task = None
        if self._tail_task:
            self._tail_task.cancel()
            self._tail_task = None
        if self._finalize_task:
            self._finalize_task.cancel()
            self._finalize_task = None
        self.avatar.flush_talk()
        if self._media_player is not None:
            self._media_player.discard_stale_media()
        self._output_active = False
        if self._metrics is not None:
            self._metrics.mark_output_stopped()
        self._emit("turn_cancelled", turn_id=interrupted_turn_id)
        self._emit("state", state="tail_guard", turn_id=interrupted_turn_id)
        await asyncio.sleep(0.3)
        if self._generation == gen and not self._closed:
            self._turn_id = None
            self._manual_pause = False
            self._capture_requested = True
            self._refresh_gate()
        self._emit_turn_metrics("interrupt", turn_id=interrupted_turn_id)

    async def close(self) -> None:
        self._cancel_idle_reset()
        self._cancel_stage_greeting()
        self._commit_history("disconnect")
        self._emit_turn_metrics("disconnect")
        self._closed = True
        self.attachments.close()
        if self._turn_context is not None:
            self._turn_context.cancel("disconnect")
        self._generation += 1
        self._close_gate()
        for task in (
            self._track_task,
            self._turn_task,
            self._tail_task,
            self._finalize_task,
        ):
            if task:
                task.cancel()
        self.avatar.flush_talk()
        if self._media_player is not None:
            self._media_player.discard_stale_media()
        self._event_sink = None
        self._voice_executor.shutdown(wait=False, cancel_futures=True)

    def _is_current(self, turn_id: str, generation: int) -> bool:
        turn_context = self._turn_context
        return (
            not self._closed
            and self._turn_id == turn_id
            and self._generation == generation
            and turn_context is not None
            and turn_context.turn_id == turn_id
            and turn_context.generation == generation
            and not turn_context.terminal
        )

    def _accept_llm_chunk(self, turn_context: TurnContext, sequence: int) -> bool:
        if self._turn_context is not turn_context:
            return False
        accepted = turn_context.accepts(
            turn_context.envelope(stage="llm_token", sequence=sequence)
        )
        if accepted:
            self.mark_stage_end("llm_first_token")
        return accepted

    def accepts_media(self, eventpoint: dict, stage: str) -> bool:
        """Validate one turn-aware media item at a cross-thread boundary."""
        turn_context = self._turn_context
        if turn_context is None or not isinstance(eventpoint, dict):
            return False
        try:
            turn_id = str(eventpoint["turn_id"])
            generation = int(eventpoint["generation"])
            if (
                self._closed
                or self._turn_id != turn_id
                or self._generation != generation
            ):
                return False
            envelope = TurnEnvelope(
                turn_id=turn_id,
                generation=generation,
                stage=stage,
                sequence=int(
                    eventpoint.get(
                        "media_sequence",
                        eventpoint.get("fragment_sequence", 0),
                    )
                ),
            )
        except (KeyError, TypeError, ValueError):
            return False
        return self._turn_context is turn_context and turn_context.accepts(envelope)

    def record_stale_drop(self, stage: str, reason: str) -> None:
        if self._metrics is not None:
            self._metrics.record_stale_drop(stage, reason)

    def metrics_snapshot(self) -> Optional[dict]:
        """Return the latest turn's content-free baseline measurements."""
        return None if self._metrics is None else self._metrics.snapshot()

    def _emit_turn_metrics(
        self, terminal_reason: str, *, turn_id: Optional[str] = None
    ) -> None:
        events.emit_turn_metrics(self, terminal_reason, turn_id=turn_id)

    def observe_media_timing(
        self,
        *,
        media_debt_seconds: Optional[float] = None,
        av_offset_seconds: Optional[float] = None,
    ) -> None:
        """Record outbound queue and A/V timing without accepting media content."""
        if self._metrics is None:
            return
        if media_debt_seconds is not None:
            self._metrics.observe_media_debt(media_debt_seconds)
        if av_offset_seconds is not None:
            self._metrics.observe_av_offset(av_offset_seconds)

    def observe_audio_pacing(
        self,
        *,
        lag_seconds: float = 0.0,
        rebase_count: int = 0,
        min_release_interval_seconds: Optional[float] = None,
        catch_up_burst_count: int = 0,
    ) -> None:
        if self._metrics is not None:
            self._metrics.observe_audio_pacing(
                lag_seconds=lag_seconds,
                rebase_count=rebase_count,
                min_release_interval_seconds=min_release_interval_seconds,
                catch_up_burst_count=catch_up_burst_count,
            )

    def observe_tts_onset_preroll_ms(self, milliseconds: float) -> None:
        if self._metrics is not None:
            self._metrics.observe_tts_onset_preroll_ms(milliseconds)

    def observe_tts_retry(self, *, after_commit: bool) -> None:
        if self._metrics is not None:
            self._metrics.observe_tts_retry(after_commit=after_commit)

    def mark_stage_start(self, stage: str) -> None:
        if self._metrics is not None:
            self._metrics.mark_stage_start(stage)

    def mark_stage_end(self, stage: str) -> None:
        if self._metrics is not None:
            self._metrics.mark_stage_end(stage)

    def _on_llm_chunk(self, text: str, eventpoint: dict) -> None:
        events.on_llm_chunk(self, text, eventpoint)

    def _start_turn_context(self, turn_id: str, *, origin: str = "visitor") -> None:
        self._conversation_dirty = True
        self._cancel_idle_reset()
        if (
            self._turn_context is None
            or self._turn_context.turn_id != turn_id
            or self._turn_context.generation != self._generation
        ):
            self._turn_context = TurnContext(
                turn_id=turn_id, generation=self._generation
            )
            self._client_request_id = None
            # Capture once at turn acceptance. A later control-panel save only
            # affects the next turn, even while this one is still generating.
            self._rules_snapshot = snapshot_from_config(self.config)
            self._assistant_profile_snapshot = deepcopy(
                getattr(getattr(self.config, "llm", None), "assistant_profile", None)
            )
            self._rag_snapshot = avatar_settings(
                str(getattr(getattr(self.config, "model", None), "avatar_id", "") or "")
            )
            self._weather_snapshot = deepcopy(getattr(self.config, "weather", None))
            self._turn_origin = origin
            self._circuit_refused = (
                origin == "visitor" and not self._circuit_breaker.allows_streaming()
            )
            if self._circuit_refused:
                logger.info(
                    "reply streaming circuit open session=%s: answering with the fixed sentence",
                    self.sessionid,
                )
            with self._fragment_lock:
                self._fragment_texts.clear()
                self._played_fragment_sequences.clear()
                self._ended_fragment_sequences.clear()
                self._played_fragments.clear()
                self._llm_finished = False
        if self._metrics is None or self._metrics.snapshot()["turn_id"] != turn_id:
            self._metrics = TurnMetrics(turn_id, clock=self._metrics_clock)

    def _commit_history(
        self, terminal_reason: str, *, turn_id: Optional[str] = None
    ) -> bool:
        target_turn = turn_id or self._turn_id
        if not target_turn or target_turn in self._history_finalized_turns:
            return False
        events.remember_turn_id(self._history_finalized_turns, target_turn)
        played_text = self.played_assistant_text
        self._emit(
            "turn_committed",
            turn_id=target_turn,
            played_text=played_text,
            reason=str(terminal_reason),
        )
        return commit_session_history(
            self.sessionid,
            target_turn,
            assistant_text=played_text,
            terminal_reason=terminal_reason,
        )

    def _is_conversation_idle(self) -> bool:
        return events.is_conversation_idle(self)

    def _idle_reset_delay(self) -> float:
        return events.idle_reset_delay(self)

    def _full_reset_delay(self) -> float:
        return events.full_reset_delay()

    def _cancel_idle_reset(self) -> None:
        events.cancel_idle_reset(self)

    def _cancel_stage_greeting(self) -> None:
        events.cancel_stage_greeting(self)

    def _schedule_stage_greeting(self) -> None:
        events.schedule_stage_greeting(self)

    def _schedule_idle_reset(self) -> None:
        events.schedule_idle_reset(self)

    def note_interaction(self) -> None:
        """Restart both idle deadlines without changing capture preferences."""
        events.note_interaction(self)

    async def _reset_after_idle(self, delay: float) -> None:
        await events.reset_after_idle(self, delay)

    def reset_conversation(self) -> None:
        """Forget the previous visitor: history, shown board items and stage content."""
        events.reset_conversation(self)

    def _close_gate(self) -> None:
        audio_capture.close_gate(self)

    def _refresh_gate(self) -> None:
        audio_capture.refresh_gate(self)

    def _on_board_event(self, payload: dict) -> None:
        events.on_board_event(self, payload)

    def _on_mode_event(self, turn_id: str, mode) -> None:
        events.on_mode_event(self, turn_id, mode)

    def _emit(
        self, event_type: str, *, turn_id: Optional[str] = None, **payload
    ) -> None:
        events.emit(self, event_type, turn_id=turn_id, **payload)
