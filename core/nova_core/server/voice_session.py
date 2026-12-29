# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""One WebRTC microphone session and its server-owned conversation turns.

The class deliberately exposes only audio/control input and an event sink.  VAD
buffers, turn identity, stale-result protection and STT -> LLM -> TTS ordering
remain private so routes and UI cannot accidentally create competing pipelines.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass, field
from functools import partial
import json
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from typing import Callable, Optional
from uuid import uuid4

import numpy as np
import soundfile as sf
from av.audio.resampler import AudioResampler

from nova_contracts.locales import LOCALES, VOICE_KEYS
from nova_contracts.stt import SttPrepareRequest, SttService, Transcription, TranscriptionOptions
from nova_contracts.tts import TtsService
from nova_core.greetings.controller import IdleGreetingController
from nova_contracts.llm import (
    BoardReceipt,
    ContextCapacityExceeded,
    GreetingReceipt,
    HistoryLimit,
    LlmService,
    Question,
    ReplyRequest,
    RetrievedChunk,
    SessionRef,
    SpokenTurn,
    TurnCommit,
    TurnRef,
    WeatherReport,
    WebEvidence,
    WebEvidenceSelection,
    WebSearchResult,
)
from nova_llm.config_section import reply_rules
from nova_core.profiles.knowledge_scope import avatar_settings
from nova_core.profiles.language import CIRCUIT_OPEN_REPLY
from nova_core.server.board_events import dispatch_board_event
from nova_core.config.stage_ask import active_questions
from nova_core.server.follow_ups import FollowUpOffer, answer_material
from nova_core.server.fragment_ledger import FragmentLedger
from nova_core.server.greeting_playback import GreetingPlayback
from nova_core.server.playback_gate import PlaybackGate
from nova_core.server.recent_keys import RecentKeys
from nova_core.server.turn_metrics_recorder import TurnMetricsRecorder
from nova_core.server.answer_stages import (
    AnswerInputs, Speak, StageContext, run_answer_stages, run_input_stages,
)
from nova_core.server.reply_streaming.circuit_breaker import ReplyCircuitBreaker
from nova_core.server.reply_streaming.llm_reply import conversation_session, stream_reply
from nova_core.server.reply_streaming.metrics import AUDIBLE_PEAK, TurnMetrics
from nova_core.server.reply_streaming.speech import ReplySpeech
from nova_core.server.reply_streaming.turn import TurnContext, TurnEnvelope, TurnState
from nova_core.server.web_evidence import EvidenceCache
from nova_core.utils.logging import logger
from nova_core.utils.stage_timing import observe_stages
from nova_core.vad.service import create_segmenter


EventSink = Callable[[str], None]
TestResultSink = Callable[[dict], object]
OUTPUT_STALL_FRAMES = 50  # one second at the 20 ms audio commit clock
# The main answer waits at most this long for retrieval (ADR 0022). With BGE-M3
# on the CPU llama.cpp server, local knowledge retrieval measured P50 0.11 s / P95
# 0.15 s; the cap is twice the P95 (issue 15).
RETRIEVAL_BUDGET_SECONDS = 0.3


def speech_input_rejection_reason(
    audio: np.ndarray,
    sample_rate: int,
    speech_ms: int,
    transcription: Optional[Transcription],
    settings,
) -> Optional[str]:
    """Return a privacy-safe reason when speech input must not reach the LLM."""
    min_speech_ms = max(0, int(getattr(settings, "min_speech_ms", 0) or 0))
    if min_speech_ms and speech_ms and speech_ms < min_speech_ms:
        return "speech_too_short"

    min_audio_rms = max(0.0, float(getattr(settings, "min_audio_rms", 0.0) or 0.0))
    if min_audio_rms:
        samples = np.asarray(audio, dtype=np.float32)
        rms = float(np.sqrt(np.mean(np.square(samples / 32768.0)))) if samples.size else 0.0
        if rms < min_audio_rms:
            return "audio_too_quiet"

    if transcription is None:
        return None
    if not transcription.text.strip():
        return "empty_transcript"

    confidence = transcription.confidence
    min_confidence = float(getattr(settings, "min_confidence", 0.0) or 0.0)
    if confidence is not None and min_confidence:
        try:
            if float(confidence) < min_confidence:
                return "transcript_low_confidence"
        except (TypeError, ValueError):
            return "transcript_invalid_confidence"
    return None


@dataclass
class HeldAnswer:
    """The main answer generated while routing decides (ADR 0022).

    Its LLM ``worker`` is shielded from cancelling ``answer``, so whoever
    drops the answer waits for the worker before discarding the turn's
    pending history.
    """

    inputs: "asyncio.Task[Optional[AnswerInputs]]"
    answer: "Optional[asyncio.Task[str | Speak | None]]" = None
    worker: "Optional[asyncio.Future]" = None
    # Set once routing keeps the current role; nothing leaves the server before that.
    kept: asyncio.Event = field(default_factory=asyncio.Event)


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
        stt: Optional[SttService] = None,
        llm: Optional[LlmService] = None,
        tts: Optional[TtsService] = None,
    ) -> None:
        self.sessionid = sessionid
        # The process's LLM service: answers, tools and this conversation's memory.
        self._llm = llm
        self.config = deepcopy(config)
        self.config.conversation_snapshot = True
        self.avatar = avatar
        self.avatar.config = self.config
        self._presenter = presenter if presenter in {"console", "stage"} else "console"
        self._event_sink: Optional[EventSink] = None
        self._sequence = 0
        self._role_coordinator = None
        self._role_reset_task = None
        self._presentation = None
        self._turn_origin = "visitor"
        self.greeting_playback = GreetingPlayback(
            tts=lambda: getattr(self.avatar, "tts", None),
            is_idle=self._is_conversation_idle,
            begin_turn=self._begin_greeting_turn,
            speak=lambda text, turn_id: self._speak_fixed("", text, turn_id, self._generation, "greeting"),
            cancel=lambda: self.cancel_greeting(stop_playing=True),
        )
        self._stage_ready = False
        self.greetings = IdleGreetingController(self, clock=clock)
        self._turn_id: Optional[str] = None
        self._generation = 0
        self._capture_requested = True
        # The console's talk button is down. With VAD off only it opens the gate;
        # the stage has no such button.
        self._talk_held = False
        self._gate_open = False
        self._manual_pause = False
        self._closed = False
        from nova_core.server.conversations import defaults
        self._conversation = defaults(self.config)
        self._console_answer_models: dict[str, tuple[str, str]] = {}
        self._voice_overrides = {}
        self._composer_has_draft = False
        self._settings_switching = False
        self._pending_history_limit = None
        self._settings_lock = asyncio.Lock()
        self.bind_conversation()
        self._prepare_error = ""
        self._preparing = False
        self._segmenter = None
        # The process's STT service; ``_stt`` is set once it is prepared.
        self._stt_service = stt
        # The process's TTS service, for warming a voice the conversation switches to.
        self._tts_service = tts
        self._stt: Optional[SttService] = None
        self._track_task: Optional[asyncio.Task] = None
        self._turn_task: Optional[asyncio.Task] = None
        self._tail_task: Optional[asyncio.Task] = None
        self._finalize_task: Optional[asyncio.Task] = None
        # Fire-and-forget work started by control messages; close() cancels it.
        self._background_tasks: set[asyncio.Task] = set()
        self._output_active = False
        self._metrics_clock = clock
        self.metrics = TurnMetricsRecorder(
            clock,
            test_result_sink,
            emit=lambda *args, **kwargs: self._emit(*args, **kwargs),
            played_text=lambda: self.played_assistant_text,
            is_current=lambda turn_id, generation: self._is_current(turn_id, generation),
        )
        self._turn_context: Optional[TurnContext] = None
        self._rules_snapshot = None
        self._assistant_profile_snapshot = None
        self._web_cache = EvidenceCache()
        # The current turn's (id, question) and the question before it, for follow-ups.
        self._asked = ("", "")
        self._previous_question = ""
        self._rag_snapshot = {"enabled": False, "dataset_ids": []}
        # What the stage offers to ask next, and the finished answer it follows from.
        self._follow_ups = FollowUpOffer(
            llm=lambda: self._llm, emit=lambda *args, **kwargs: self._emit(*args, **kwargs))
        self._answered: Optional[tuple[str, dict]] = None
        self._circuit_breaker = ReplyCircuitBreaker(clock=clock)
        # Set per visitor turn: the open breaker ends the turn with a fixed
        # sentence instead of calling the LLM.
        self._circuit_refused = False
        self._fragments = FragmentLedger()
        self._history_finalized_turns = RecentKeys(64)
        self._board_display_receipts = RecentKeys(256)
        self._conversation_dirty = False
        self._idle_reset_task: Optional[asyncio.Task] = None
        # When the running countdown started, and where the next one resumes.
        self._idle_started_at: Optional[float] = None
        self._idle_resume_from: Optional[float] = None
        # The turn of speech still being captured, and the idle state (dirty,
        # countdown start) it goes back to when that sound is discarded.
        self._capture_turn_id: Optional[str] = None
        self._before_speech: Optional[tuple[bool, Optional[float]]] = None
        from nova_core.server.attachments import AttachmentStore
        self.attachments = AttachmentStore()
        self._attachment_busy = 0
        self._composer_editing = False
        self._client_request_id = None
        self._cancelled_text_requests: set[str] = set()
        # Serializes every interrupt source with turn acceptance, so a tail
        # guard can never clear a turn accepted while it was sleeping.
        self._turn_lock = asyncio.Lock()
        # Playback hold: a main answer generated before routing decided.
        # TTS threads wait at the audio boundary (ADR 0022).
        self._gate = PlaybackGate(
            clock=clock,
            current_key=lambda: (self._turn_id, self._generation),
            emit_released=lambda event_type, turn_id, payload: self._emit(
                event_type, turn_id=turn_id, **payload),
            loop=lambda: self._event_loop,
            is_closed=lambda: self._closed,
            record_routing_hold=self._record_routing_hold,
        )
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

    def set_console_answer_model(self, endpoint, model):
        if self.config.llm.endpoint != endpoint:
            self.reset_conversation(return_to_main=False)
        self._console_answer_models[getattr(self.config, "profile_id", "")] = (endpoint, model)
        self.apply_console_answer_model(self.config)

    def apply_console_answer_model(self, config):
        """Apply only the trial selection for the role named by this config."""
        selection = self._console_answer_models.get(getattr(config, "profile_id", ""))
        if selection is not None:
            from nova_llm.config_section import apply_endpoint

            endpoint, model = selection
            apply_endpoint(config.llm, endpoint)
            config.llm.model = model

    def _voice_identity(self) -> tuple[str, str]:
        return (
            getattr(self.config, "profile_id", ""),
            getattr(getattr(self.config, "tts", None), "type", ""),
        )

    def bind_conversation(self):
        from nova_core.server.conversations import configure_avatar
        from nova_tts import config_section as tts_section
        identity = self._voice_identity()
        voices = self._voice_overrides.get(identity)
        if voices is None:
            voices = tts_section.conversation_voices(getattr(self.config, "tts", None))
        self._conversation.update(voices)
        configure_avatar(self.avatar, self._conversation)
        self.config = self.avatar.config
        self.apply_console_answer_model(self.config)

    def _hands_free(self) -> bool:
        """Whether VAD decides when a visitor has finished; otherwise the talk button does."""
        return bool(getattr(self.config.vad, "enabled", True))

    async def prepare(self) -> None:
        """Prewarm Silero and STT before the session may announce listening."""
        # Record the owning loop before any turn exists: idle greetings and
        # other worker-thread callbacks must marshal back onto it.
        self._event_loop = asyncio.get_running_loop()
        if not self._hands_free() and self._presenter == "stage":
            self._preparing = False
            self._close_gate()
            self._emit("state", state="paused")
            return
        self._preparing = True
        self._prepare_error = ""
        self._close_gate()
        self._emit("state", state="preparing")
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(None, self._prepare_sync)
            if self._conversation['locale'] != 'zh-TW':
                from nova_core.server.conversations import warm_voice
                await warm_voice(self.config, self._conversation, self._tts_service)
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
        self.config.vad.type = "silero"
        self._segmenter = create_segmenter(self.config.vad, self.config)
        self._segmenter.vad.ensure_ready()
        if self._stt_service is None:
            raise RuntimeError("no STT service was given to this voice session")
        self._stt_service.prepare(SttPrepareRequest(
            warm=bool(getattr(getattr(self.config, "app", None), "prewarm", True))))
        self._stt = self._stt_service

    def attach_event_sink(self, sink: EventSink) -> None:
        self._event_sink = sink
        self._emit('conversation_settings', **self._conversation)
        if self._prepare_error:
            self._emit("state", state="degraded", error=self._prepare_error)
        else:
            self._refresh_gate()
        if self._role_coordinator is not None:
            self._role_coordinator.notify(self)
        if self._presentation is not None:
            self._presentation.replay(self)

    @property
    def event_sink_ready(self) -> bool:
        """Whether asynchronous text/voice reply events have a destination."""
        return self._event_sink is not None

    def detach_event_sink(self) -> None:
        self._event_sink = None
        self._talk_held = False
        self._stage_ready = False
        self.greetings.reset(stop_playing=True)
        self._close_gate()

    def attach_media_player(self, player) -> None:
        self._media_player = player
        reply_streaming = getattr(self.config, "reply_streaming", None)
        if bool(getattr(reply_streaming, "decoupled_audio_clock", False)):
            try:
                self.avatar.renderer.configure_audio_output(player.audio, asyncio.get_running_loop())
            except RuntimeError:
                logger.debug("audio output fan-out deferred: no running event loop")

    def handle_control(self, raw_message: str) -> None:
        try:
            message = json.loads(raw_message)
        except (TypeError, json.JSONDecodeError):
            return
        kind = message.get("type")
        if kind == 'conversation_settings':
            self._spawn(self._apply_conversation_control(message.get('settings', {})))
            return
        roles = self._role_coordinator
        if kind in {"role_return", "role_stop"} and roles is not None:
            async def control_role():
                try:
                    if kind == "role_return":
                        await roles.return_to_main(self)
                    elif kind == "role_stop":
                        await self.interrupt()
                except Exception:
                    self._emit("role_error", message="目前無法執行角色操作，請等目前輪次結束後再試。")
            self._spawn(control_role())
            return
        if kind == "stage_ready" and self._presenter == "stage":
            self._stage_ready = (message.get('audible') is True and message.get('interaction') is True
                and (message.get('microphone') is True or bool(getattr(self.config.stage, 'composer_enabled', False))))
            self.greetings.refresh()
            return
        if kind == "capture":
            enabled = bool(message.get("enabled"))
            finalize = (
                not enabled
                and bool(message.get("finalize"))
                and self._segmenter is not None
                and self._gate_open
                and self._finalize_task is None
            )
            self._capture_requested = enabled
            self._talk_held = enabled and self._presenter == "console"
            self._manual_pause = bool(message.get("manual_pause", not enabled))
            if finalize:
                # Preserve the current segment until flush runs in the same
                # ordered worker as resampling/VAD.
                self._gate_open = False
                self._emit("state", state="paused")
                self._finalize_task = self._spawn(self._finalize_capture())
                return
            if enabled and (self._stt is None or self._prepare_error) and not self._preparing:
                self._preparing = True
                self._spawn(self.prepare())
            if enabled and self._output_active:
                return
            self._refresh_gate()
        elif kind == "interrupt":
            self._spawn(self.interrupt())
        elif kind == "ask" and self._presenter == "stage":
            self._spawn(self._ask(message.get("text")))
        elif kind == "board_displayed":
            if self._presentation is not None and self._presentation.acknowledge_board(self, message):
                return
            self._acknowledge_board(message, presenter=self._presenter)

    async def _ask(self, text) -> None:
        """A tapped picture or follow-up is the visitor's question.

        Only a question on the stage right now is accepted: typed text has its
        own route, which the administrator can switch off.
        """
        from nova_core.server.state import state

        stage = getattr(state.config or self.config, "stage", None)
        if text not in (*active_questions(stage), *self._follow_ups.questions):
            self._emit("state", state="error", error="unknown_question")
            self._refresh_gate()
            return
        try:
            await self.start_text_turn(text)
        except (ValueError, RuntimeError) as exc:
            logger.info("Stage question refused: %s", exc)
            self._emit("state", state="error", error="question_refused")
            self._refresh_gate()

    def _spawn(self, coroutine) -> asyncio.Task:
        task = asyncio.create_task(coroutine)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    def _acknowledge_board(self, message, *, presenter):
        turn_id = str(message.get("turn_id") or "")
        board_id = str(message.get("board_id") or "")
        item_index = message.get("item_index")
        if message.get("presenter") != presenter or not turn_id or board_id != turn_id:
            return
        if isinstance(item_index, bool):
            return
        try:
            item_index = int(item_index)
        except (TypeError, ValueError):
            return
        receipt_key = (turn_id, board_id, item_index, presenter)
        if receipt_key in self._board_display_receipts:
            return
        if self._llm.acknowledge_board_item(BoardReceipt(
            session_id=self.sessionid,
            turn_id=turn_id,
            board_id=board_id,
            item_index=item_index,
            presenter=presenter,
        )).done:
            self._board_display_receipts.add(receipt_key)

    def start_track(self, track, *, on_lost: Optional[Callable[[], None]] = None) -> None:
        """Consume microphone audio; ``on_lost`` runs if the track fails.

        aiortc keeps buffering a failed track's RTP in an unbounded queue, so
        the owner must close the peer connection and let the page reconnect.
        """
        if self._track_task:
            self._track_task.cancel()
        self._track_task = asyncio.create_task(self._consume_track(track, on_lost))

    async def _apply_conversation_control(self, values: dict) -> None:
        try:
            await self.apply_conversation(values)
        except (ValueError, RuntimeError, TypeError) as exc:
            self._emit('conversation_settings_error', error=str(exc), **self._conversation)

    async def apply_conversation(self, values: dict) -> None:
        from nova_core.server.conversations import validate, check_language_support, configure_avatar, warm_voice
        from nova_tts import config_section as tts_section
        async with self._settings_lock:
            identity = self._voice_identity()
            candidate = await asyncio.to_thread(validate, values, self._conversation, identity[1])
            if self._voice_identity() != identity:
                raise RuntimeError('角色已切換，請重新檢查聲音設定')
            voice_change = any(candidate[key] != self._conversation[key] for key in VOICE_KEYS)
            language_change = any(candidate[key] != self._conversation[key]
                                  for key in ('locale', *VOICE_KEYS))
            if language_change:
                tts_type = getattr(self.config.tts, 'type', '')
                if (tts_type not in tts_section.VOICE_CHOICE_ENGINES
                        and any(candidate[key] != self._conversation[key]
                                for key in VOICE_KEYS)):
                    raise ValueError('voice_controls_require_edge_tts')
                check_language_support(self.config, candidate['locale'])
                capture, paused = self._capture_requested, self._manual_pause
                self._settings_switching = True
                self._emit('conversation_settings_pending')
                self._close_gate()
                try:
                    await self.interrupt()
                    if self._closed:
                        raise RuntimeError('對話已結束')
                    await warm_voice(self.config, candidate, self._tts_service)
                    if tts_type == 'googletts':
                        for locale_key, voice_key in ((code, item.voice_key) for code, item in LOCALES.items()):
                            if locale_key != candidate['locale'] and candidate[voice_key] != self._conversation[voice_key]:
                                await warm_voice(self.config, {**candidate, 'locale': locale_key}, self._tts_service)
                    if self._closed:
                        raise RuntimeError('對話已結束')
                    if self._voice_identity() != identity:
                        raise RuntimeError('角色已切換，請重新檢查聲音設定')
                    # Old media is fenced before changing the per-avatar config.
                    configure_avatar(self.avatar, candidate)
                except Exception as exc:
                    err_code = (
                        str(exc)
                        if str(exc) == 'google_credentials_not_ready'
                        else 'voice_unavailable'
                    )
                    self._emit('conversation_settings_error', error=err_code, **self._conversation)
                    raise
                finally:
                    self._settings_switching = False
                    self._capture_requested, self._manual_pause = capture, paused
                    self._refresh_gate()
            limit = candidate['history_max_messages']
            if self._turn_id is not None or self._turn_task is not None or self._output_active:
                self._pending_history_limit = limit
                candidate['history_max_messages'] = self._conversation['history_max_messages']
            else:
                self._pending_history_limit = None
                self._llm.set_history_limit(HistoryLimit(session_id=self.sessionid, limit=limit))
            if candidate['locale'] != self._conversation['locale']:
                self._follow_ups.withdraw()
            self._conversation = candidate
            if voice_change:
                self._voice_overrides[identity] = {key: candidate[key] for key in VOICE_KEYS}
            configure_avatar(self.avatar, candidate)
            self._emit('conversation_settings', **self._conversation)

    async def _consume_track(self, track, on_lost=None) -> None:
        while not self._closed:
            try:
                frame = await track.recv()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Only the track itself ending or failing to deliver audio is a loss.
                self._track_lost(exc, on_lost)
                return
            received_at = self._metrics_clock()
            # Keep draining paused uplink audio without scheduling work
            # whose PCM the closed capture gate would immediately discard.
            if not self._gate_open or self._segmenter is None or self._closed:
                continue
            try:
                await self._process_frame(frame, received_at)
            except asyncio.CancelledError:
                raise
            except Exception:
                # One bad frame or a failed turn start must not hang up the peer.
                logger.exception("Microphone frame processing failed; continuing")

    async def _process_frame(self, frame, received_at: Optional[float] = None) -> None:
        loop = asyncio.get_running_loop()
        generation = self._generation
        pcm_chunks = await loop.run_in_executor(
            self._voice_executor,
            self._resample_frame_sync,
            frame,
        )
        if generation != self._generation:
            return
        for pcm in pcm_chunks:
            await self.feed_pcm(pcm, received_at=received_at)

    def _track_lost(self, exc: Exception, on_lost) -> None:
        if self._closed:
            return
        logger.warning(f"Microphone track ended: {exc}")
        self._emit("state", state="reconnecting", error="microphone_track_lost")
        self._stage_ready = False
        self.greetings.reset(stop_playing=True)
        self._close_gate()
        if on_lost is not None:
            on_lost()

    def _resample_frame_sync(self, frame) -> list[np.ndarray]:
        return [
            converted.to_ndarray().reshape(-1).astype(np.int16, copy=False)
            for converted in self._resampler.resample(frame)
        ]

    async def feed_pcm(self, pcm: np.ndarray, *, received_at: Optional[float] = None) -> None:
        """Feed mono 16 kHz int16 PCM; intentionally a small testable seam.

        ``received_at`` is when the uplink frame carrying this PCM arrived, on
        the metrics clock; it times the VAD work behind an endpoint.
        """
        if not self._gate_open or self._closed or self._segmenter is None:
            return
        loop = asyncio.get_running_loop()
        generation_at_input = self._generation
        preparing_at_input = self.greetings.preparation is not None or (self.is_greeting and not self.greeting_playback.started)
        was_speaking, is_speaking, segments = await loop.run_in_executor(
            self._voice_executor,
            self._segment_pcm_sync,
            pcm,
        )
        if self._closed or self._generation != generation_at_input:
            return
        # Input accepted before first output keeps priority even when VAD's
        # worker finishes just after the first greeting audio frame commits.
        if not self._gate_open and not (preparing_at_input and self.is_greeting):
            return
        if (not was_speaking and is_speaking) or segments:
            self.greetings.reset(stop_playing=preparing_at_input)
        if not was_speaking and is_speaking:
            self._begin_speech_turn()
            self._capture_turn_id = self._turn_id
            self._emit("state", state="speech_detected")
        if not segments:
            if was_speaking and not is_speaking and self._capture_turn_id is not None:
                # VAD dropped a sound shorter than min_speech_ms, such as a cough.
                self._release_rejected_speech_turn(self._capture_turn_id, self._generation)
            return
        # max_speech_ms and normal endpointing both finalize exactly one turn. With
        # VAD off it was max_speech_ms: listening again takes a new press.
        self._talk_held = False
        if self._turn_id is None:
            self._begin_speech_turn()
        self._capture_turn_id = None
        self._close_gate()
        segment = segments[0]
        self._start_turn_context(self._turn_id)
        self._metrics.mark_speech_end()
        endpoint_wait = getattr(segment, "endpoint_wait_ms", None)
        if endpoint_wait is not None:
            self._metrics.record_stage_duration("vad_endpoint", endpoint_wait / 1000.0)
        speech_tail = getattr(segment, "speech_tail_ms", None)
        if speech_tail is not None:
            self._metrics.record_stage_duration("vad_speech_tail", speech_tail / 1000.0)
        if received_at is not None:
            self._metrics.record_stage_duration(
                "vad_processing", max(0.0, self._metrics_clock() - received_at))
        generation = self._generation
        self._turn_task = asyncio.create_task(
            self._process_turn(
                segment.audio,
                segment.sample_rate,
                self._turn_id,
                generation,
                speech_ms=int(getattr(segment, "speech_ms", 0) or 0),
            )
        )

    async def start_text_turn(self, text: str, *, interrupt: bool = True,
                              _handoff_id: str | None = None,
                              _speak_only: bool = False, attachments=None, request_id=None) -> dict:
        """Start a typed turn through the same reply pipeline as speech."""
        text = str(text or "").strip()
        selected = self.attachments.selection if attachments is None else attachments
        self.attachments.validate_selection(selected)
        if not text and not selected:
            raise ValueError("文字訊息不可為空")
        if self._closed:
            raise RuntimeError("語音工作階段已關閉")
        roles = self._role_coordinator
        continuation = roles.continuations.get(self.sessionid, {}) if roles is not None else {}
        accepted_handoff = (roles is not None and _handoff_id is not None
            and continuation.get("id") == _handoff_id
            and roles.enabled and roles.phase == "ready"
            and roles.current_id == continuation.get('target_profile_id'))

        def require_input_allowed():
            if roles is not None and not accepted_handoff and not roles.input_allowed(self):
                raise RuntimeError("目前角色正在轉場，請稍候")

        require_input_allowed()
        self.greetings.reset()
        if request_id and request_id in self._cancelled_text_requests:
            raise ValueError('cancelled')
        if selected:
            from nova_core.server.attachments import vision_ready
            if not await asyncio.to_thread(vision_ready, self.config):
                raise ValueError('vision_unavailable')
        # A replacement and cancellation may arrive together. Serialize their
        # interrupt/accept steps, and reject stale validation before it can
        # interrupt the replacement's answer.
        async with self._turn_lock:
            if _handoff_id is not None and (not accepted_handoff
                    or roles.continuations.get(self.sessionid) is not continuation):
                raise ValueError('cancelled')
            if request_id and request_id in self._cancelled_text_requests:
                raise ValueError('cancelled')
            require_input_allowed()  # A role switch may have begun while waiting.
            if interrupt and (
                self._turn_id is not None
                or self._turn_task is not None
                or self._output_active
            ):
                await self._interrupt_locked(tail_guard=False)
            if self._turn_id is not None or self._turn_task is not None:
                raise RuntimeError("上一個對話輪次尚未結束")
            require_input_allowed()
            if request_id and request_id in self._cancelled_text_requests:
                raise ValueError('cancelled')
            if _handoff_id is None and roles is not None:
                roles.cancel(self.sessionid)
            self.attachments.select(selected, submitted=True)
            self._turn_id = uuid4().hex
            self._start_turn_context(self._turn_id)
            self._client_request_id = request_id
            # Text and microphone turns own the same single-turn session.
            # Close capture before yielding so VAD cannot replace this turn ID
            # while it is waiting for first audio.
            self._close_gate()
            self._metrics.mark_speech_end()
            generation = self._generation
            turn_id = self._turn_id
            if accepted_handoff:
                continuation['target_turn'] = turn_id
            self._turn_task = asyncio.create_task(
                self._process_text_turn(text, turn_id, generation, speak_only=_speak_only)
            )
            return {
                "turn_id": turn_id,
                "delivery": "events",
            }

    async def cancel_text_request(self, request_id: str) -> None:
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 64:
            raise ValueError('invalid_request')
        if len(self._cancelled_text_requests) >= 128:
            self._cancelled_text_requests.pop()
        self._cancelled_text_requests.add(request_id)
        async with self._turn_lock:
            if request_id == self._client_request_id:
                await self._interrupt_locked()

    def _segment_pcm_sync(self, pcm: np.ndarray):
        if self._segmenter_reset_pending:
            self._segmenter.reset()
            self._segmenter_reset_pending = False
        self._segmenter.ends_on_silence = self._hands_free()
        was_speaking = self._segmenter.is_speaking
        segments = list(self._segmenter.process(pcm))
        return was_speaking, self._segmenter.is_speaking, segments

    async def _finalize_capture(self) -> None:
        loop = asyncio.get_running_loop()
        generation = self._generation
        try:
            segments = await loop.run_in_executor(
                self._voice_executor,
                lambda: list(self._segmenter.flush()),
            )
            self._segmenter_reset_pending = True
            if self._closed or generation != self._generation:
                return
            if not segments:
                if self._capture_turn_id is not None:
                    self._release_rejected_speech_turn(self._capture_turn_id, generation)
                return
            if self._turn_id is None:
                self._begin_speech_turn()
            self._capture_turn_id = None
            self._close_gate()
            self._start_turn_context(self._turn_id)
            self._metrics.mark_speech_end()
            generation = self._generation
            segment = segments[0]
            self._turn_task = asyncio.create_task(
                self._process_turn(
                    segment.audio,
                    segment.sample_rate,
                    self._turn_id,
                    generation,
                    speech_ms=int(getattr(segment, "speech_ms", 0) or 0),
                )
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not self._closed:
                logger.exception("Voice capture finalize failed")
                self._emit("state", state="error", error=str(exc))
        finally:
            if self._finalize_task is asyncio.current_task():
                self._finalize_task = None
            if not self._closed and self._turn_task is None:
                self._refresh_gate()

    async def _process_turn(
        self,
        audio: np.ndarray,
        sample_rate: int,
        turn_id: str,
        generation: int,
        *,
        speech_ms: int = 0,
    ) -> None:
        loop = asyncio.get_running_loop()
        try:
            rejection = speech_input_rejection_reason(
                audio, sample_rate, speech_ms, None, self.config.asr
            )
            if rejection:
                logger.info("Dropped speech turn before ASR reason=%s", rejection)
                self._release_rejected_speech_turn(turn_id, generation)
                return
            self._emit("state", state="stt", turn_id=turn_id)
            wav = BytesIO()
            sf.write(wav, audio, sample_rate, format="WAV", subtype="PCM_16")
            self.mark_stage_start("asr")
            # Detect per turn rather than follow the conversation locale:
            # visitors switch language mid-conversation (Q24).
            result = await loop.run_in_executor(
                None, self._stt.transcribe, wav.getvalue(), TranscriptionOptions(
                    language="auto", conversation_language=LOCALES[self._conversation["locale"]].speech))
            self.mark_stage_end("asr")
            if not self._is_current(turn_id, generation):
                return
            rejection = speech_input_rejection_reason(
                audio, sample_rate, speech_ms, result, self.config.asr
            )
            if rejection:
                logger.info("Dropped speech turn after ASR reason=%s", rejection)
                self._release_rejected_speech_turn(turn_id, generation)
                return
            text = result.text.strip()
            self._before_speech = None
            self._emit("user_transcript", text=text, turn_id=turn_id)
            await self._generate_turn(
                text,
                turn_id,
                generation,
                input_source="speech",
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._handle_turn_error(exc, turn_id, generation)

    def _begin_speech_turn(self) -> None:
        """Open a turn for detected speech, remembering the idle state before it."""
        before = (self._conversation_dirty, self._idle_started_at)
        self._turn_id = uuid4().hex
        self._start_turn_context(self._turn_id)
        self._before_speech = before

    def _discard_speech_turn(self) -> None:
        """Forget discarded speech: it was no interaction, so the idle countdown resumes."""
        self._turn_id = None
        self._turn_task = None
        self._capture_turn_id = None
        if self._before_speech is not None:
            self._conversation_dirty, self._idle_resume_from = self._before_speech
            self._before_speech = None

    def _release_rejected_speech_turn(self, turn_id: str, generation: int) -> None:
        """Release a discarded speech turn and immediately resume listening."""
        if not self._is_current(turn_id, generation):
            return
        self._discard_speech_turn()
        self._refresh_gate()

    async def _process_text_turn(
        self, text: str, turn_id: str, generation: int, *, speak_only: bool = False
    ) -> None:
        try:
            if speak_only:
                self._speak_fixed(text, text, turn_id, generation, "echo")
                return
            await self._generate_turn(
                text,
                turn_id,
                generation,
                input_source="text",
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._handle_turn_error(exc, turn_id, generation)

    async def _generate_turn(
        self,
        text: str,
        turn_id: str,
        generation: int,
        *,
        input_source: str,
    ) -> None:
        loop = asyncio.get_running_loop()
        self._event_loop = loop
        if not self._is_current(turn_id, generation):
            return
        self._follow_ups.withdraw()
        self._emit("board_clear", turn_id=turn_id)
        self._emit("web_search_clear", turn_id=turn_id)
        if self._metrics is not None:
            self._metrics.mark_prompt_accepted()
        self.mark_stage_start("pre_answer")
        if self._circuit_refused:
            # The breaker is open: no retrieval, routing or LLM call. The fixed
            # sentence takes the normal fragment path to playback and commit.
            self._speak_fixed(text, CIRCUIT_OPEN_REPLY, turn_id, generation, input_source)
            return
        roles = self._role_coordinator
        if roles is None or not roles.enabled:
            await self._answer_turn(text, turn_id, generation, input_source, None)
            return
        if not roles.continues(self, turn_id):
            await self._route_concurrently(roles, text, turn_id, generation, input_source)
            return
        # A handoff continuation already carries its plan; no routing call.
        self.mark_stage_start("routing")
        role_plan = await roles.before_generate(self, text, turn_id, generation)
        self.mark_stage_end("routing")
        await self._follow_role_plan(text, turn_id, generation, input_source, role_plan)

    async def _route_concurrently(self, roles, text, turn_id, generation, input_source):
        """Route while the main answer is prepared; play it only if routing keeps it.

        The answer starts after retrieval (bounded) with the plan routing
        returns when it keeps the current role, and its audio is held at the
        TTS boundary. A web search it needs, or a fixed text it ends in, also
        waits for routing. An equal routed plan releases it; any other plan fences
        it by generation and the turn follows the routed plan (ADR 0022).
        Every path that drops the held answer settles its worker and pending
        history.
        """
        speculative_plan = roles.speculative_plan()
        self._gate.hold(turn_id, generation)
        self.mark_stage_start("routing")
        routing = asyncio.create_task(roles.before_generate(self, text, turn_id, generation))
        held = HeldAnswer(inputs=asyncio.create_task(
            self._answer_inputs(text, turn_id, generation)))
        held.answer = asyncio.create_task(self._speculate(
            held, text, turn_id, generation, input_source, speculative_plan))
        try:
            plan = await routing
        except asyncio.CancelledError:
            await self._settle_speculation(turn_id, held)
            raise
        except Exception as exc:
            if not self._is_current(turn_id, generation):
                await self._settle_speculation(turn_id, held)
                raise
            # Fence first: the held worker and its TTS stop only once fenced.
            generation = await self._discard_speculation(turn_id, held)
            self._handle_turn_error(exc, turn_id, generation)
            return
        self.mark_stage_end("routing")
        if not self._is_current(turn_id, generation):
            await self._settle_speculation(turn_id, held)
            return
        if plan.get("cancelled"):
            await self._discard_speculation(turn_id, held)
            return
        if plan == speculative_plan:
            held.kept.set()
            self._gate.release(turn_id, generation)
            try:
                response = await held.answer
            except asyncio.CancelledError:
                await self._settle_speculation(turn_id, held)
                raise
            if isinstance(response, Speak):
                if self._is_current(turn_id, generation):
                    self._speak_fixed(text, response.text, turn_id, generation, input_source)
            elif response is not None:
                self._finish_answer(response, turn_id, generation, input_source)
            return
        routed_inputs: Optional[AnswerInputs] = None
        input_error: Optional[Exception] = None
        if "fixed" not in plan:
            try:
                # Reuse this turn's attachments and retrieval for the new answer.
                routed_inputs = await held.inputs
            except asyncio.CancelledError:
                await self._settle_speculation(turn_id, held)
                raise
            except Exception as exc:
                input_error = exc
        generation = await self._discard_speculation(turn_id, held)
        try:
            if input_error is not None:
                raise input_error
            await self._follow_role_plan(
                text, turn_id, generation, input_source, plan, routed_inputs)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # The caller's generation was fenced with the discarded answer.
            self._handle_turn_error(exc, turn_id, generation)

    async def _speculate(self, held: HeldAnswer, text, turn_id, generation, input_source, plan):
        inputs = await held.inputs
        if inputs is None:
            return None
        outcome = await run_answer_stages(
            StageContext(self, turn_id, generation, role_kept=held.kept), inputs, text, plan)
        if outcome is None or isinstance(outcome, Speak):
            return outcome
        return await self._stream_answer(
            outcome, turn_id, generation, input_source, plan, held=held)

    async def _settle_speculation(self, turn_id: str, held: HeldAnswer) -> None:
        """Stop a held answer, wait out its LLM worker, drop its pending history.

        The worker stops at its next chunk once its turn is fenced; its
        pending history must be gone before the turn's next reply opens one.
        """
        held.inputs.cancel()
        if held.answer is not None:
            held.answer.cancel()
            await asyncio.gather(held.answer, return_exceptions=True)
        if held.worker is not None:
            await asyncio.wait([held.worker])
        self._llm.discard_turn(TurnRef(session_id=self.sessionid, turn_id=turn_id))

    async def _discard_speculation(self, turn_id: str, held: HeldAnswer) -> int:
        """Fence an answer routing did not keep; return the turn's new generation."""
        generation = self._fence_held_answer(turn_id)
        await self._settle_speculation(turn_id, held)
        # A fragment the fenced worker queued meanwhile must not delay the
        # routed reply's TTS.
        self.avatar.flush_talk()
        return generation

    def _fence_held_answer(self, turn_id: str) -> int:
        """Same turn, new generation: everything the held answer queued is stale."""
        self._generation += 1
        self._turn_context = TurnContext(turn_id=turn_id, generation=self._generation)
        self._gate.release(turn_id, None)
        self.avatar.flush_talk()
        if self._media_player is not None:
            self._media_player.discard_stale_media()
        self._fragments.reset()
        if self._metrics is not None:
            self._metrics.discard_answer_stages()
        return self._generation

    async def _follow_role_plan(self, text, turn_id, generation, input_source, role_plan,
                                inputs: Optional[AnswerInputs] = None):
        if not self._is_current(turn_id, generation) or role_plan.get("cancelled"):
            return
        if "fixed" in role_plan:
            self._speak_fixed(text, role_plan["fixed"], turn_id, generation, input_source)
            return
        weather = role_plan.get("weather")
        if weather is not None:
            self._emit("weather_result", turn_id=turn_id, result=weather)
            if weather["status"] != "available":
                explanation = ("目前提供未來七天的天氣預報，請指定這個範圍內的日期。"
                               if weather["status"] == "out_of_range" else
                               "目前暫時無法取得所問的最新天氣資料，請稍後再試。")
                self._speak_fixed(text, explanation, turn_id, generation, input_source)
                return
            # Facts join this role's own Prompt/RAG/rules below. A successful
            # tool result must not bypass the specialist's answer pipeline.
        await self._answer_turn(text, turn_id, generation, input_source, role_plan, inputs)

    async def _answer_turn(self, text, turn_id, generation, input_source, role_plan,
                           inputs: Optional[AnswerInputs] = None):
        if inputs is None:
            inputs = await self._answer_inputs(text, turn_id, generation)
            if inputs is None:
                return
        outcome = await run_answer_stages(
            StageContext(self, turn_id, generation), inputs, text, role_plan)
        if outcome is None:
            return
        if isinstance(outcome, Speak):
            self._speak_fixed(text, outcome.text, turn_id, generation, input_source)
            return
        response = await self._stream_answer(
            outcome, turn_id, generation, input_source, role_plan)
        if response is not None:
            self._finish_answer(response, turn_id, generation, input_source)

    async def _answer_inputs(self, text, turn_id, generation) -> Optional[AnswerInputs]:
        """Attachments and bounded retrieval; ``None`` once the turn is stale."""
        if turn_id != self._asked[0]:  # a handoff retrieves again within one turn
            self._previous_question = self._asked[1]
            self._asked = (turn_id, str(text))
        return await run_input_stages(
            StageContext(self, turn_id, generation, retrieval_budget=RETRIEVAL_BUDGET_SECONDS), text)

    async def _stream_answer(self, inputs: AnswerInputs, turn_id, generation, input_source,
                             role_plan, *, held: Optional[HeldAnswer] = None):
        """Generate the main answer; ``None`` once the turn is stale."""
        loop = asyncio.get_running_loop()
        text, rag_result = inputs.text, inputs.rag_result
        if not self._is_current(turn_id, generation):
            return None
        if rag_result is not None:
            self._emit(
                "rag_retrieval",
                turn_id=turn_id,
                status=rag_result["status"],
                sources=rag_result["sources"],
            )
        self._emit("state", state="llm", turn_id=turn_id)
        self._emit("assistant_response_start", turn_id=turn_id, input_source=input_source)
        turn_context = self._turn_context
        if turn_context is None:
            return None
        if turn_context.state == TurnState.CREATED:
            turn_context.transition(TurnState.LLM_STREAMING)

        self.mark_stage_end("pre_answer")
        self.mark_stage_start("llm_first_token")
        self.mark_stage_start("llm_first_speech")
        self.mark_stage_start("llm_total")
        self.mark_stage_start("first_fragment")

        def chunk_guard(sequence):
            return self._accept_llm_chunk(turn_context, sequence)
        retrieval = ()
        if rag_result and rag_result["status"] == "matched":
            retrieval = tuple(RetrievedChunk.model_validate(source)
                              for source in rag_result["sources"])
        role_context, weather = "", None
        if role_plan:
            role_context = str(role_plan.get("context") or "")
            if role_plan.get("weather") is not None:
                weather = WeatherReport(facts=role_plan["weather"])
        web = None
        # A result without sources reaches here only when the knowledge base answers
        # after a failed web search (see the web-search stage); the reply says so.
        if inputs.web_result:
            web = WebEvidence(
                result=WebSearchResult.model_validate(inputs.web_result),
                selection=(WebEvidenceSelection.model_validate(inputs.web_selection)
                           if inputs.web_selection else None))

        # The core cuts the answer's spoken deltas into playable fragments.
        config = getattr(self.avatar, "config", None) or self.config
        speech = ReplySpeech(
            self.avatar,
            {"turn_id": turn_id, "generation": generation},
            settings=getattr(config, "reply_streaming", None),
            chunk_guard=chunk_guard,
        )
        report_stage = self.metrics.stage_reporter(loop, turn_id, generation)
        rules = self._rules_snapshot
        profile = self._assistant_profile_snapshot

        def _call_llm():
            config, published = self._llm_configs()
            request = ReplyRequest(
                session=conversation_session(config, published, self.sessionid, profile=profile),
                question=Question(text=str(text), parts=tuple(getattr(text, "parts", None) or ())),
                rules=rules or reply_rules(config if getattr(config, "profile_id", "") else published),
                turn_id=turn_id,
                report_mode=True,
                report_board=True,
                incremental_board=True,
                stream_speech=True,
                retrieval=retrieval,
                role_context=role_context,
                weather=weather,
                web=web,
            )
            with observe_stages(report_stage):
                return stream_reply(
                    self._llm, request, speech=speech, chunk_guard=chunk_guard,
                    on_mode=lambda mode: self._on_mode_event(turn_id, mode, generation),
                    on_board=partial(self._on_board_event, generation=generation),
                ).text

        future = loop.run_in_executor(None, _call_llm)
        if held is not None:
            # A held answer may be discarded while its worker still runs; its
            # owner awaits the worker, so cancellation must not orphan it.
            held.worker = future
            response = await asyncio.shield(future)
        else:
            response = await future
        self.mark_stage_end("llm_total")
        if not self._is_current(turn_id, generation):
            return None
        response = str(response).strip()
        material = answer_material(rag_result, inputs.web_result, weather and weather.facts)
        if self._presenter == "stage" and response and material is not None:
            self._answered = (turn_id, {
                "settings": conversation_session(*self._llm_configs(), self.sessionid, profile=profile).settings,
                "locale": self._conversation["locale"], "question": str(text), "answer": response,
                "material": material})
        return response

    def _llm_configs(self):
        """This conversation's configuration and the configuration published with it.

        A conversation fixed to a role or avatar profile is its own
        publication; otherwise the console's published settings apply.
        """
        from nova_core.server.state import state

        config = getattr(self.avatar, "config", None) or state.config
        if getattr(config, "conversation_snapshot", False):
            return config, config
        return config, state.config or config

    def _finish_answer(self, response, turn_id, generation, input_source) -> None:
        if not self._is_current(turn_id, generation):
            return
        self._fragments.llm_finished = True
        self._emit("state", state="tts_ready", turn_id=turn_id)
        if not response:
            self._end_silent_turn(turn_id)
            return
        self._emit(
            "assistant_response_done",
            turn_id=turn_id,
            terminal_reason="completed",
        )
        self._turn_task = None
        if self._answered is not None and self._answered[0] == turn_id:
            # Written while the answer is spoken, so the visitor does not wait for them.
            self._follow_ups.prepare(turn_id, **self._answered[1])
        self._answered = None
        self._end_turn_if_nothing_speakable(turn_id)

    def _record_routing_hold(self, seconds: float) -> None:
        if self._metrics is not None:
            self._metrics.record_stage_duration("routing_hold", seconds)

    def _end_silent_turn(self, turn_id: str) -> None:
        """Finish a turn that will never produce playback audio."""
        self._commit_history("no_audio", turn_id=turn_id)
        self._emit_turn_metrics("no_audio", turn_id=turn_id)
        self._turn_id = None
        self._turn_task = None
        self._refresh_gate()

    def _end_turn_if_nothing_speakable(self, turn_id: str) -> None:
        """A reply whose text was all stripped (or board-only) has no fragment
        whose playback could ever end the turn, so end it now."""
        if self._turn_id != turn_id or self.is_greeting:
            return
        if not self._fragments.is_empty():
            return
        self._end_silent_turn(turn_id)

    def _speak_fixed(self, question, response, turn_id, generation, input_source):
        """Fixed announcements/failures use the real TTS and played-only history."""
        from nova_core.profiles.language import fixed_text
        response = fixed_text(response, self._conversation["locale"])
        self.mark_stage_end("pre_answer")
        if not self.is_greeting:
            config, published = self._llm_configs()
            self._llm.begin_turn(SpokenTurn(
                session=conversation_session(config, published, self.sessionid),
                question=str(question), turn_id=turn_id))
        if self._turn_context is not None and self._turn_context.state == TurnState.CREATED:
            self._turn_context.transition(TurnState.LLM_STREAMING)
        self._emit("assistant_response_start", turn_id=turn_id, input_source=input_source)
        self._emit("assistant_response_delta", turn_id=turn_id, sequence=0, text_delta=response)
        self.avatar.put_msg_txt(response, {
            "turn_id": turn_id, "generation": generation, "fragment_sequence": 0})
        self._fragments.llm_finished = True
        self._turn_task = None
        self._emit("state", state="tts_ready", turn_id=turn_id)
        self._emit("assistant_response_done", turn_id=turn_id, terminal_reason="completed")
        self._end_turn_if_nothing_speakable(turn_id)

    def on_output_video_frame(self, eventpoint):
        if self._role_coordinator is not None:
            self._role_coordinator.video_committed(self.sessionid, eventpoint)

    def _handle_turn_error(
        self, exc: Exception, turn_id: str, generation: int
    ) -> None:
        if not self._is_current(turn_id, generation):
            return
        if self._role_coordinator is not None:
            self._role_coordinator.cancel(self.sessionid)
        from nova_core.server.attachments import AttachmentError
        if isinstance(exc, AttachmentError):
            if self._turn_context is not None:
                self._turn_context.fail('attachment_error')
            self._history_finalized_turns.add(turn_id)
            self._emit('state', state='error', error=str(exc), turn_id=turn_id)
            self._emit_turn_metrics('attachment_error', turn_id=turn_id)
            self._turn_id = None
            self._turn_task = None
            self._refresh_gate()
            return
        if isinstance(exc, ContextCapacityExceeded):
            self._history_finalized_turns.add(turn_id)
            self._emit('state', state='error', error='context_capacity', turn_id=turn_id)
            self._turn_id = None
            self._turn_task = None
            self._refresh_gate()
            return
        if self._turn_context is not None:
            self._turn_context.fail("pipeline_error")
        if self._counts_toward_circuit():
            if self._circuit_breaker.record_pipeline_error():
                logger.warning(
                    "reply streaming circuit opened session=%s reason=pipeline_error",
                    self.sessionid,
                )
        self._commit_history("pipeline_error", turn_id=turn_id)
        self._emit_turn_metrics("pipeline_error", turn_id=turn_id)
        self._discard_failed_media()
        logger.error("Voice turn failed reason=pipeline_error type=%s message=%s", type(exc).__name__, exc)
        from nova_llm.adapter import CloudModelError
        from nova_core.server.state import state
        extra = {}
        if isinstance(exc, CloudModelError) and state.session_roles.get(self.sessionid) == "console":
            extra = {"error_code": "cloud_model_error", "error_message": str(exc)}
        self._emit("state", state="error", error="pipeline_error", turn_id=turn_id, **extra)
        self._turn_id = None
        self._turn_task = None
        self._refresh_gate()

    def on_output_audio(self, active: bool, peak: Optional[float] = None) -> None:
        """Called from the outbound WebRTC audio track for frame-accurate gating.

        ``peak`` is the frame's int16 peak; without it an active frame counts
        as audible.
        """
        if self._closed:
            return
        if active:
            self._silent_output_frames = 0
            self._tts_pending_silent_frames = 0
            if self._metrics is not None:
                had_first_audio = self._metrics.snapshot().get("first_audio_seconds") is not None
                self._metrics.mark_first_audio()
                self._metrics.mark_stage_end("avatar_to_webrtc_commit")
                self._metrics.mark_stage_end("webrtc_audio_commit")
                self._metrics.mark_stage_start("webrtc_audible_onset")
                if peak is None or peak > AUDIBLE_PEAK:
                    self._metrics.mark_stage_end("webrtc_audible_onset")
                    self._metrics.mark_first_audible()
                if not had_first_audio:
                    logger.info(
                        "first active audio committed turn=%s stages=%s",
                        self._turn_id,
                        self._metrics.snapshot().get("stage_seconds", {}),
                    )
            if not self._output_active:
                self._output_active = True
                if self.is_greeting:
                    self.greeting_playback.started = True
                    self.greetings.report("playing")
                self._close_gate()
                self._emit("speaking_start", turn_id=self._turn_id)
                self._emit("state", state="avatar_speaking", turn_id=self._turn_id)
            return
        if self._metrics is not None:
            self._metrics.mark_output_stopped()
        if not self._output_active and self._gate.is_held():
            # Silence while routing decides is the hold, not a stalled TTS.
            self._silent_output_frames = 0
            self._tts_pending_silent_frames = 0
            return
        if not self._output_active:
            if self._fragments.has_unended():
                if self._tts_has_pending_work():
                    self._tts_pending_silent_frames += 1
                    max_tts_stall = max(
                        OUTPUT_STALL_FRAMES * 4,
                        self._inter_fragment_stall_frames * 2,
                    )
                    if self._tts_pending_silent_frames >= max_tts_stall:
                        logger.warning(
                            "Initial output stalled awaiting TTS pending work (silent=%d/%d)",
                            self._tts_pending_silent_frames,
                            max_tts_stall,
                        )
                        self._fail_playback_turn()
                    else:
                        self._silent_output_frames = 0
                    return
                self._silent_output_frames += 1
                if self._silent_output_frames >= OUTPUT_STALL_FRAMES:
                    self._fail_playback_turn()
            return
        renderer = self.avatar.renderer
        if not renderer.direct_audio_enabled and renderer.is_speaking():
            self._silent_output_frames = 0
            return
        self._silent_output_frames += 1
        if self._silent_output_frames < 3:
            return
        if not self._fragments.all_ended():
            if self._tts_has_pending_work():
                self._tts_pending_silent_frames += 1
                max_tts_stall = max(
                    OUTPUT_STALL_FRAMES * 4,
                    self._inter_fragment_stall_frames * 2,
                )
                if self._tts_pending_silent_frames >= max_tts_stall:
                    logger.warning(
                        "Output stalled awaiting TTS pending work (silent=%d/%d llm_finished=%s)",
                        self._tts_pending_silent_frames,
                        max_tts_stall,
                        self._fragments.llm_finished,
                    )
                    self._fail_playback_turn()
                else:
                    self._silent_output_frames = 0
                return
            stall_limit = (
                self._inter_fragment_stall_frames
                if not self._fragments.llm_finished
                else OUTPUT_STALL_FRAMES
            )
            if self._silent_output_frames >= stall_limit:
                self._fail_playback_turn()
            return
        self._output_active = False
        self._silent_output_frames = 0
        self._tts_pending_silent_frames = 0
        self._emit("speaking_end", turn_id=self._turn_id)
        if self._tail_task:
            self._tail_task.cancel()
        self._tail_task = asyncio.create_task(self._finish_tail_guard())

    def register_fragment(self, text: str, eventpoint: dict) -> bool:
        """Register private fragment text before TTS; never expose it early."""
        if not self.accepts_media(eventpoint, "fragment_register"):
            self.record_stale_drop("fragment_register", "stale_generation")
            return False
        try:
            sequence = int(eventpoint["fragment_sequence"])
        except (KeyError, TypeError, ValueError):
            return False
        self._fragments.register(sequence, text)
        self.mark_stage_end("first_fragment")
        self.mark_stage_start("tts_first_encoded")
        self.mark_stage_start("tts_pcm_available")
        self.mark_stage_start("tts_first_pcm")
        self.mark_stage_start("musetalk_first_batch")
        self.mark_stage_start("musetalk_inference_first_result")
        self.mark_stage_start("avatar_pasteback_done")
        self.mark_stage_start("webrtc_audio_enqueue")
        self.mark_stage_start("webrtc_video_enqueue")
        self.mark_stage_start("avatar_to_webrtc_commit")
        self.mark_stage_start("webrtc_audio_commit")
        return True

    def on_fragment_synthesis_failed(
        self,
        eventpoint: dict,
        reason: str,
    ) -> None:
        """Marshal a TTS-worker failure onto the session event loop."""
        failed_event = dict(eventpoint or {})
        if not self.accepts_media(failed_event, "fragment_synthesis_failure"):
            self.record_stale_drop(
                "fragment_synthesis_failure",
                "stale_generation",
            )
            return
        loop = self._event_loop
        if loop is None or not loop.is_running():
            # Handling inline would touch loop-bound state (the data channel)
            # from the TTS thread; without a loop there is nobody to notify.
            logger.warning(
                "TTS fragment failure dropped without event loop turn=%s reason=%s",
                failed_event.get("turn_id"),
                reason,
            )
            return
        try:
            loop.call_soon_threadsafe(
                self._handle_fragment_synthesis_failure,
                failed_event,
                str(reason),
            )
        except RuntimeError:
            logger.warning("TTS fragment failure dropped: event loop closed")

    def _handle_fragment_synthesis_failure(
        self,
        eventpoint: dict,
        reason: str,
    ) -> None:
        if not self.accepts_media(eventpoint, "fragment_synthesis_failure"):
            self.record_stale_drop(
                "fragment_synthesis_failure",
                "stale_generation",
            )
            return
        try:
            sequence = int(eventpoint["fragment_sequence"])
        except (KeyError, TypeError, ValueError):
            return
        if not self._fragments.has_registered(sequence):
            return
        if self._fragments.is_ended(sequence):
            return
        logger.warning(
            "TTS fragment failed turn=%s generation=%s fragment=%s reason=%s",
            eventpoint.get("turn_id"),
            eventpoint.get("generation"),
            sequence,
            reason,
        )
        self._fail_playback_turn(reason_prefix="tts_error")

    def fragment_playback_committed(self, eventpoint: dict) -> bool:
        """True after a non-silent WebRTC frame for this fragment has been sent."""
        try:
            sequence = int(eventpoint["fragment_sequence"])
        except (KeyError, TypeError, ValueError):
            return False
        return self._fragments.is_committed(sequence)

    def fragment_playback_ended(self, eventpoint: dict) -> bool:
        if not self.accepts_media(eventpoint, "fragment_playback_end"):
            return True
        try:
            sequence = int(eventpoint["fragment_sequence"])
        except (KeyError, TypeError, ValueError):
            return True
        return self._fragments.is_ended(sequence)

    def on_output_audio_frame(self, eventpoint: dict, active: bool) -> None:
        """Commit subtitle/text only after a current non-silent audio frame."""
        if not isinstance(eventpoint, dict) or not self.accepts_media(
            eventpoint,
            "playback_text_commit",
        ):
            return
        try:
            sequence = int(eventpoint["fragment_sequence"])
        except (KeyError, TypeError, ValueError):
            return

        committed_text, ended = self._fragments.mark_played(
            sequence,
            active=active,
            end=bool(eventpoint.get("fragment_end")),
        )

        if committed_text is not None:
            if self.is_greeting:
                self.greetings.previous = self.greeting_playback.text
            self._emit(
                "assistant_fragment",
                text=committed_text,
                turn_id=str(eventpoint["turn_id"]),
                fragment_sequence=sequence,
            )
        if ended:
            self._emit(
                "assistant_fragment_end",
                turn_id=str(eventpoint["turn_id"]),
                fragment_sequence=sequence,
            )

    @property
    def played_assistant_text(self) -> str:
        return self._fragments.played_text

    def _tts_has_pending_work(self) -> bool:
        tts = getattr(self.avatar, "tts", None)
        has_pending_work = getattr(tts, "has_pending_work", None)
        return bool(has_pending_work()) if callable(has_pending_work) else False

    def _discard_failed_media(self) -> None:
        self._generation += 1
        self.avatar.flush_talk()
        if self._media_player is not None:
            self._media_player.discard_stale_media()
        self._output_active = False
        self._silent_output_frames = 0
        self._tts_pending_silent_frames = 0

    def _fail_playback_turn(
        self,
        *,
        reason_prefix: str = "playback_error",
    ) -> None:
        turn_id = self._turn_id
        if not turn_id:
            return
        if self._role_coordinator is not None:
            self._role_coordinator.cancel(self.sessionid)
        reason = (
            f"{reason_prefix}_after_commit"
            if self.played_assistant_text
            else f"{reason_prefix}_before_commit"
        )
        if self._turn_context is not None and not self._turn_context.terminal:
            self._turn_context.fail(reason)
        if self._counts_toward_circuit():
            if self._circuit_breaker.record_pipeline_error():
                logger.warning(
                    "reply streaming circuit opened session=%s reason=%s",
                    self.sessionid,
                    reason,
                )
        self._commit_history(reason, turn_id=turn_id)
        self._emit_turn_metrics(reason, turn_id=turn_id)
        self._discard_failed_media()
        if self._turn_task is not None:
            self._turn_task.cancel()
        self._emit("turn_cancelled", turn_id=turn_id, reason=reason)
        self._emit("state", state="error", error=reason, turn_id=turn_id)
        self._turn_id = None
        self._turn_task = None
        if self._turn_origin == "greeting":
            self._turn_origin = "visitor"
            self.greeting_playback.restore_voice()
            self.greetings.finished(error="招呼語音播放失敗，已略過本次")
        self._refresh_gate()

    def _counts_toward_circuit(self) -> bool:
        """Only visitor turns that tried the LLM judge the pipeline. A greeting
        ignores the breaker, and the fixed sentence a refused turn plays is not
        a streaming attempt, so neither counts."""
        return self._turn_origin != "greeting" and not self._circuit_refused

    async def _finish_tail_guard(self) -> None:
        completed_turn = self._turn_id
        was_greeting = self.is_greeting
        self._emit("state", state="tail_guard", turn_id=self._turn_id)
        self._commit_history("completed")
        self._emit_turn_metrics("completed")
        if self._counts_toward_circuit():
            self._circuit_breaker.record_turn_success()
        await asyncio.sleep(0.3)
        self._turn_id = None
        if was_greeting:
            self.greeting_playback.restore_voice()
            self._turn_origin = "visitor"
            self.greetings.finished()
        elif self._role_coordinator is not None:
            await self._role_coordinator.after_playback(self, completed_turn)
        self._refresh_gate()

    async def interrupt(self) -> None:
        """Cancel the old turn, flush all queued speech, then reopen after a tail guard."""
        async with self._turn_lock:
            await self._interrupt_locked()

    async def _interrupt_locked(self, *, tail_guard: bool = True) -> None:
        """Interrupt body; the caller must hold ``_turn_lock``.

        ``tail_guard=False`` is for a replacement turn that closes capture
        itself right away: the 0.3 s guard would only delay its first audio.
        """
        self.greetings.reset()
        interrupted_turn_id = self._turn_id
        if self._role_coordinator is not None:
            self._role_coordinator.cancel(self.sessionid)
        if self._metrics is not None:
            self._metrics.mark_interrupt()
        if self._turn_context is not None:
            self._turn_context.cancel("interrupt")
        self._commit_history("interrupt")
        self._generation += 1
        generation = self._generation
        self._close_gate()
        if self._turn_task:
            self._turn_task.cancel()
            self._turn_task = None
        if self._tail_task:
            self._tail_task.cancel()
        self.avatar.flush_talk()
        if self._media_player is not None:
            self._media_player.discard_stale_media()
        self._output_active = False
        if self._metrics is not None:
            self._metrics.mark_output_stopped()
        self._emit("turn_cancelled", turn_id=self._turn_id)
        self._emit("state", state="tail_guard", turn_id=self._turn_id)
        if tail_guard:
            await asyncio.sleep(0.3)
        if self._generation != generation:
            # Another fence (failure, greeting, handoff, close) owns the
            # session now; reopening here would clobber its turn.
            if interrupted_turn_id:
                self._emit_turn_metrics("interrupt", turn_id=interrupted_turn_id)
            return
        self._turn_id = None
        self.greeting_playback.restore_voice()
        self._manual_pause = False
        self._capture_requested = True
        self._refresh_gate()
        self._emit_turn_metrics("interrupt", turn_id=interrupted_turn_id)

    async def close(self) -> None:
        if self._role_reset_task is not None:
            self._role_reset_task.cancel()
            await asyncio.gather(self._role_reset_task, return_exceptions=True)
            self._role_reset_task = None
        if self._role_coordinator is not None:
            self._role_coordinator.cancel(self.sessionid)
        self.greetings.close()
        self._follow_ups.close()
        self._cancel_idle_reset()
        self._commit_history("disconnect")
        self._emit_turn_metrics("disconnect")
        self._closed = True
        self.attachments.close()
        self._web_cache.clear()
        if self._turn_context is not None:
            self._turn_context.cancel("disconnect")
        self._generation += 1
        self._close_gate()
        for task in (
            self._track_task,
            self._turn_task,
            self._tail_task,
            self._finalize_task,
            *self._background_tasks,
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
        """Validate one turn-aware media item at a cross-thread boundary.

        At ``avatar_audio_enqueue`` a held answer's TTS thread first waits
        for the routing decision, so its audio is synthesized but not sent.
        """
        if stage == "avatar_audio_enqueue" and isinstance(eventpoint, dict):
            self._gate.await_release(eventpoint)
        if isinstance(eventpoint, dict) and "avatar_epoch" in eventpoint:
            if self._closed or eventpoint["avatar_epoch"] != self.avatar.renderer.asset_epoch:
                return False
            if not eventpoint.get("turn_id"):
                return True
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
        self.metrics.record_stale_drop(stage, reason)

    def metrics_snapshot(self) -> Optional[dict]:
        """Return the latest turn's content-free baseline measurements."""
        return self.metrics.snapshot()

    def _emit_turn_metrics(
        self,
        terminal_reason: str,
        *,
        turn_id: Optional[str] = None,
    ) -> None:
        self.metrics.emit_turn(terminal_reason, turn_id=turn_id or self._turn_id)

    def observe_media_timing(
        self,
        *,
        media_debt_seconds: Optional[float] = None,
        av_offset_seconds: Optional[float] = None,
    ) -> None:
        self.metrics.observe_media_timing(
            media_debt_seconds=media_debt_seconds,
            av_offset_seconds=av_offset_seconds,
        )

    def observe_audio_pacing(
        self,
        *,
        lag_seconds: float = 0.0,
        rebase_count: int = 0,
        min_release_interval_seconds: Optional[float] = None,
        catch_up_burst_count: int = 0,
    ) -> None:
        self.metrics.observe_audio_pacing(
            lag_seconds=lag_seconds,
            rebase_count=rebase_count,
            min_release_interval_seconds=min_release_interval_seconds,
            catch_up_burst_count=catch_up_burst_count,
        )

    def observe_tts_onset_preroll_ms(self, milliseconds: float) -> None:
        self.metrics.observe_tts_onset_preroll_ms(milliseconds)

    def observe_tts_retry(self, *, after_commit: bool) -> None:
        self.metrics.observe_tts_retry(after_commit=after_commit)

    def mark_stage_start(self, stage: str) -> None:
        self.metrics.mark_stage_start(stage)

    def mark_stage_end(self, stage: str) -> None:
        self.metrics.mark_stage_end(stage)

    @property
    def _metrics(self) -> Optional[TurnMetrics]:
        return self.metrics.current

    def _on_llm_chunk(self, text: str, eventpoint: dict) -> None:
        """Forward generated text to the event loop without blocking LLM work."""
        if not text or self._closed:
            return
        turn_id = str(eventpoint.get("turn_id") or self._turn_id or "")
        generation = eventpoint.get("generation")
        if not turn_id or generation is None or not self._is_current(turn_id, int(generation)):
            return
        self._silent_output_frames = 0
        sequence = int(eventpoint.get("llm_sequence", 0))
        loop = self._event_loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(
            partial(
                self._emit_if_current,
                int(generation),
                "assistant_response_delta",
                turn_id=turn_id,
                sequence=sequence,
                text_delta=text,
            )
        )

    def _emit_if_current(self, generation: int, event_type: str, *, turn_id: str,
                         **payload) -> None:
        """Loop-side delivery of worker output; a fence may have run since."""
        if self._is_current(turn_id, generation):
            self._emit(event_type, turn_id=turn_id, **payload)

    def _start_turn_context(self, turn_id: str, *, origin="visitor") -> None:
        self._turn_origin = origin
        if origin == "visitor":
            self.greeting_playback.cancel_trial()
            self._conversation_dirty = True
            self._idle_resume_from = None
            self._cancel_idle_reset()
        if (
            self._turn_context is None
            or self._turn_context.turn_id != turn_id
            or self._turn_context.generation != self._generation
        ):
            self._turn_context = TurnContext(
                turn_id=turn_id,
                generation=self._generation,
            )
            self._client_request_id = None
            # Capture once at turn acceptance. A later control-panel save only
            # affects the next conversation, preserving the current scene.
            published = self.config
            if not getattr(self.config, 'conversation_snapshot', False):
                from nova_core.server.state import state
                published = state.config or self.config
            self._rules_snapshot = reply_rules(published)
            self._assistant_profile_snapshot = deepcopy(
                getattr(getattr(published, 'llm', None), 'assistant_profile', None)
            )
            self._rag_snapshot = getattr(self.config, "profile_rag", None) or avatar_settings(
                str(getattr(getattr(self.config, "model", None), "avatar_id", "") or "")
            )
            # A greeting never asks the breaker: it neither waits for the LLM
            # nor judges it.
            self._circuit_refused = (
                origin != "greeting" and not self._circuit_breaker.allows_streaming()
            )
            if self._circuit_refused:
                logger.info(
                    "reply streaming circuit open session=%s: answering with the fixed sentence",
                    self.sessionid,
                )
            self._fragments.reset()
        self.metrics.begin(turn_id)

    def _commit_history(
        self,
        terminal_reason: str,
        *,
        turn_id: Optional[str] = None,
    ) -> bool:
        target_turn = turn_id or self._turn_id
        if not target_turn or target_turn in self._history_finalized_turns:
            return False
        self._history_finalized_turns.add(target_turn)
        played_text = self.played_assistant_text
        self._emit(
            "turn_committed",
            turn_id=target_turn,
            played_text=played_text,
            reason=str(terminal_reason),
        )
        if self.is_greeting:
            if played_text:
                self._llm.remember_greeting(GreetingReceipt(
                    session_id=self.sessionid, text=played_text,
                    profile_id=getattr(self.config, "profile_id", "")))
            return bool(played_text)
        return self._llm.commit_turn(TurnCommit(
            session_id=self.sessionid,
            turn_id=target_turn,
            assistant_text=played_text,
            terminal_reason=terminal_reason,
        )).done

    @property
    def llm(self):
        return self._llm

    @property
    def presenter(self) -> str:
        return self._presenter

    @property
    def role_coordinator(self):
        return self._role_coordinator

    @property
    def greeting_started(self) -> bool:
        return self.greeting_playback.started

    def emit(self, event_type: str, **payload) -> None:
        self._emit(event_type, **payload)

    @property
    def is_greeting(self) -> bool:
        return self._turn_origin == "greeting" and self._turn_id is not None

    def greeting_conditions(self):
        roles = self._role_coordinator
        active = (self._presenter == "stage" and not self._closed
                  and self._stage_ready and self._event_sink is not None
                  and self.config.stage.idle_greeting_enabled
                  and not self._manual_pause and not self._prepare_error and not self._preparing
                  and (roles is None or roles.current_id == roles.main_id))
        idle = (self._is_conversation_idle()
                and (roles is None or roles.all_idle())
                and (roles is None or roles.phase in {"ready", "disabled"}))
        records = self._llm.has_session_records(SessionRef(session_id=self.sessionid)).present
        clear = (not self._conversation_dirty and not self.greeting_playback.returning
                 and not records and not self.attachments.snapshot()['files']
                 and not self._composer_has_draft)
        return bool(active), bool(idle), bool(clear)

    def start_greeting(self, text: str, *, playback_config=None) -> str:
        return self.greeting_playback.start(text, playback_config=playback_config)

    def _begin_greeting_turn(self) -> str:
        self._turn_id = uuid4().hex
        self._start_turn_context(self._turn_id, origin="greeting")
        return self._turn_id

    def cancel_greeting_trial(self):
        self.greeting_playback.cancel_trial()

    def cancel_greeting(self, *, stop_playing=False) -> None:
        if not self.is_greeting or self.greeting_playback.started and not stop_playing:
            return
        turn_id = self._turn_id
        self._commit_history("cancelled")
        if self._turn_context is not None:
            self._turn_context.cancel("greeting_cancelled")
        self._generation += 1
        if self._tail_task:
            self._tail_task.cancel()
            self._tail_task = None
        self.avatar.flush_talk()
        if self._media_player is not None:
            self._media_player.discard_stale_media()
        self._turn_id = None
        self._turn_origin = "visitor"
        self._output_active = False
        self.greeting_playback.restore_voice()
        self._emit("turn_cancelled", turn_id=turn_id, reason="greeting_cancelled")
        self._refresh_gate(refresh_greetings=False)

    def has_active_turn(self) -> bool:
        """Whether speech is being heard, answered or played right now."""
        return bool(
            self._turn_id is not None
            or self._turn_task is not None
            or self._finalize_task is not None
            or self._output_active
        )

    def _is_conversation_idle(self) -> bool:
        return (
            not self._closed
            and not self._settings_switching
            and not self.has_active_turn()
            and not self._attachment_busy
        )

    def _idle_reset_delay(self) -> float:
        stage = getattr(self.config, "stage", None)
        try:
            return float(getattr(stage, "idle_reset_seconds", 10))
        except (TypeError, ValueError):
            return 10.0

    def _full_reset_delay(self) -> float:
        return self._idle_reset_delay()

    def _cancel_idle_reset(self) -> None:
        task = self._idle_reset_task
        self._idle_reset_task = None
        self._idle_started_at = None
        if task is not None and not task.done():
            task.cancel()

    def _schedule_idle_reset(self) -> None:
        """Count down independently for each idle console or stage conversation.

        The countdown starts when no turn is running and restarts after any
        new interaction or turn ends. Discarded speech is no interaction: the
        countdown it paused resumes from its original start.
        """
        if self._role_coordinator is not None and not self._role_coordinator.input_allowed(self):
            self._cancel_idle_reset()
            return
        if (
            not self._conversation_dirty
            or not self._is_conversation_idle()
        ):
            return
        delay = self._idle_reset_delay()
        if delay <= 0:
            return
        task = self._idle_reset_task
        if task is not None and not task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        started = self._idle_resume_from if self._idle_resume_from is not None else loop.time()
        self._idle_resume_from = None
        self._idle_started_at = started
        self._idle_reset_task = loop.create_task(self._reset_after_idle(delay, loop.time() - started))

    def note_interaction(self) -> None:
        """Restart visitor deadlines; actual input also invalidates greeting preparation."""
        self.greetings.reset(stop_playing=True)
        self._conversation_dirty = True
        self._before_speech = None
        self._idle_resume_from = None
        self._cancel_idle_reset()
        self._schedule_idle_reset()

    async def _reset_after_idle(self, delay: float, elapsed: float = 0.0) -> None:
        try:
            full_delay = self._full_reset_delay()
            short_delay = min(float(getattr(self.config.stage, "clear_display_seconds", 15)), full_delay)
            await asyncio.sleep(max(0.0, short_delay - elapsed))
            if self._conversation_dirty and self._is_conversation_idle():
                self._emit('board_clear')
                self._emit('answer_clear')
            await asyncio.sleep(max(0.0, full_delay - max(short_delay, elapsed)))
        except asyncio.CancelledError:
            return
        self._idle_reset_task = None
        if self._role_coordinator is not None and not self._role_coordinator.input_allowed(self):
            return
        if not self._conversation_dirty or not self._is_conversation_idle():
            return
        self.reset_conversation()

    def reset_conversation(self, *, return_to_main=True) -> None:
        """Forget this source's visitor content, preserving locale and capture preferences."""
        self._llm.clear_history(SessionRef(session_id=self.sessionid))
        self._web_cache.clear()
        self._follow_ups.reset()
        self._asked, self._previous_question = ("", ""), ""
        self.attachments.clear()
        self._composer_editing = False
        self._composer_has_draft = False
        self._board_display_receipts.clear()
        self._conversation_dirty = False
        self.greetings.reset()
        self._emit("board_clear")
        self._emit("answer_clear")
        self._emit("conversation_reset")
        if self._role_coordinator is not None:
            self._role_coordinator.confirmed.pop(self.sessionid, None)
            if return_to_main:
                self._role_coordinator.visitor_reset(self)
        self.greetings.refresh()
        logger.info("Visitor conversation reset session=%s", self.sessionid)

    def _close_gate(self) -> None:
        self._cancel_idle_reset()
        self._gate_open = False
        self._segmenter_reset_pending = True

    def _refresh_gate(self, *, refresh_greetings=True) -> None:
        if (self._pending_history_limit is not None and self._turn_id is None
                and self._turn_task is None and not self._output_active):
            limit = self._pending_history_limit
            self._pending_history_limit = None
            self._conversation['history_max_messages'] = limit
            self._llm.set_history_limit(HistoryLimit(session_id=self.sessionid, limit=limit))
            from nova_core.server.conversations import configure_avatar
            configure_avatar(self.avatar, self._conversation)
        was_open = self._gate_open
        capturing = self._capture_turn_id is not None and self._turn_id == self._capture_turn_id
        allowed = (
            not self._closed
            and not self._settings_switching
            and (self._role_coordinator is None or self._role_coordinator.input_allowed(self))
            and (self._hands_free() or self._talk_held)
            and not self._preparing
            and not self._prepare_error
            and self._event_sink is not None
            and self._capture_requested
            and not self._manual_pause
            and not self._composer_editing
            and not self.greeting_playback.returning
            and not self._output_active
            and self._turn_task is None
            and self._finalize_task is None
            and (self._turn_id is None or capturing
                 or self.is_greeting and not self.greeting_playback.started)
        )
        if capturing:
            if allowed and was_open:
                return  # The visitor is mid-sentence and nothing closes the gate.
            if self._finalize_task is None:
                # The segmenter loses the unfinished speech with the gate.
                self._discard_speech_turn()
        self._gate_open = allowed
        if allowed and not was_open:
            self._segmenter_reset_pending = True
        if allowed and self._metrics is not None:
            self._metrics.mark_listening_resumed()
        self._emit("state", state="listening" if allowed else "paused")
        self._schedule_idle_reset()
        if refresh_greetings:
            self.greetings.refresh()

    def _on_board_event(self, payload: dict, generation: Optional[int] = None) -> None:
        if not isinstance(payload, dict):
            return
        payload_turn = payload.get("turn_id") or self._turn_id
        if generation is None:
            generation = self._generation
        if not payload_turn or not self._is_current(str(payload_turn), generation):
            return
        loop = self._event_loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._dispatch_board_event_if_current,
                                      str(payload_turn), generation, payload)
        else:
            dispatch_board_event(payload, self._turn_id, self._emit)

    def _dispatch_board_event_if_current(self, turn_id: str, generation: int,
                                         payload: dict) -> None:
        if self._is_current(turn_id, generation):
            dispatch_board_event(payload, self._turn_id, self._emit)

    def _on_mode_event(self, turn_id: str, mode, generation: Optional[int] = None) -> None:
        """Forward parser-confirmed mode from the worker thread safely."""
        if generation is None:
            generation = self._generation
        if not self._is_current(str(turn_id), generation):
            return
        value = getattr(mode, "value", str(mode))
        loop = self._event_loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(
                partial(
                    self._emit_if_current,
                    generation,
                    "assistant_response_mode",
                    turn_id=str(turn_id),
                    mode=value,
                )
            )
        else:
            self._emit("assistant_response_mode", turn_id=turn_id, mode=value)

    def _emit(self, event_type: str, *, turn_id: Optional[str] = None, **payload) -> None:
        if self._gate.defer(event_type, turn_id, payload):
            return
        event = {
            "type": event_type,
            "turn_id": turn_id if turn_id is not None else self._turn_id,
            **payload,
        }
        if getattr(self.config, "profile_id", ""):
            event["profile_id"] = self.config.profile_id
        if self._presentation is not None:
            self._presentation.publish(self, event)
        else:
            self._send_event(event)

    def _send_event(self, event):
        if self._event_sink is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        loop = self._event_loop
        if loop is not None and running is not loop and loop.is_running():
            # The data channel is bound to the session loop; never send on it
            # from a TTS/LLM worker thread (or a worker's private loop).
            try:
                loop.call_soon_threadsafe(self._send_event, event)
            except RuntimeError:
                logger.warning("Voice event dropped: event loop closed")
            return
        self._sequence += 1
        try:
            self._event_sink(json.dumps({**event, "seq": self._sequence}, ensure_ascii=False))
        except Exception as exc:
            if running is None or (loop is not None and running is not loop):
                # A failure off the session loop says nothing about the
                # channel itself; keep it open for later loop-side events.
                logger.warning(f"Voice event dropped outside the event loop: {exc}")
                return
            logger.warning(f"Voice event channel failed closed: {exc}")
            self._event_sink = None
            self._close_gate()
