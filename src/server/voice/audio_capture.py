# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""WebRTC uplink audio capture, resampling, Silero VAD gating, and segmentation."""
from __future__ import annotations

import asyncio
from typing import Optional
from uuid import uuid4

import numpy as np

from src.asr.factory import get_asr_engine
from src.knowledge.service import get_knowledge_service
from src.knowledge.settings import avatar_settings
from src.server.voice import register_dep, resolve_dep
from src.utils.logging import logger
from src.vad.service import create_segmenter

register_dep("get_knowledge_service", get_knowledge_service)


async def warm_knowledge_embedding(session) -> None:
    """Prewarm the knowledge embedding server when the active avatar uses RAG."""
    avatar_id = str(getattr(getattr(session.config, "model", None), "avatar_id", "") or "")
    if not avatar_id:
        return
    try:
        rag_cfg = await asyncio.to_thread(avatar_settings, avatar_id)
        if rag_cfg.get("enabled") and rag_cfg.get("dataset_ids"):
            knowledge_svc = resolve_dep("get_knowledge_service", get_knowledge_service)()
            await asyncio.to_thread(knowledge_svc.ensure_embedding_server)
    except Exception as exc:
        logger.warning("Knowledge embedding warm-up skipped: %s", type(exc).__name__)


def prepare_sync(session) -> None:
    """Initialize Silero VAD segmenter and ASR engine synchronously."""
    session.config.asr.mode = "server"
    session.config.vad.type = "silero"
    session._segmenter = create_segmenter(session.config.vad, session.config)
    session._segmenter.vad.ensure_ready()
    session._asr = get_asr_engine(
        session.config.asr.type,
        model_size=session.config.asr.model_size,
        config=session.config,
    )
    from src.server.conversations import resolve_asr_language

    initial_locale = (
        session._conversation.get("locale")
        if isinstance(session._conversation, dict)
        else None
    )
    session._asr.set_language(resolve_asr_language(session.config, initial_locale))
    session._asr.ensure_ready()


async def consume_track(session, track) -> None:
    """Drain uplink WebRTC audio frames and feed resampled PCM when gate is open."""
    try:
        while not session._closed:
            frame = await track.recv()
            # Keep draining the uplink while capture is paused, but do
            # not schedule resampling work whose PCM feed_pcm discards.
            # This avoids 50 unused executor round trips per second on
            # the same event loop that releases reply RTP packets.
            if not session._gate_open or session._segmenter is None or session._closed:
                continue
            loop = asyncio.get_running_loop()
            generation = session._generation
            results = await loop.run_in_executor(
                session._voice_executor,
                resample_and_segment_sync,
                session,
                frame,
            )
            if generation != session._generation:
                continue
            for was_speaking, is_speaking, segments in results:
                await _handle_segment_result(
                    session, generation, was_speaking, is_speaking, segments
                )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        if not session._closed:
            logger.warning(f"Microphone track ended: {exc}")
            session._emit("state", state="reconnecting", error="microphone_track_lost")
            session._close_gate()


def resample_frame_sync(session, frame) -> list[np.ndarray]:
    """Resample one incoming audio frame to 16 kHz mono int16 PCM chunks."""
    return [
        converted.to_ndarray().reshape(-1).astype(np.int16, copy=False)
        for converted in session._resampler.resample(frame)
    ]


def segment_pcm_sync(session, pcm: np.ndarray):
    """Run Silero VAD segmentation on a 16 kHz mono int16 PCM chunk."""
    if session._segmenter_reset_pending:
        session._segmenter.reset()
        session._segmenter_reset_pending = False
    session._segmenter.ends_on_silence = (
        session._hands_free() if hasattr(session, "_hands_free") else True
    )
    was_speaking = session._segmenter.is_speaking
    segments = list(session._segmenter.process(pcm))
    return was_speaking, session._segmenter.is_speaking, segments


def resample_and_segment_sync(session, frame):
    """Resample one frame and run Silero VAD in a single executor hop."""
    results = []
    for pcm in resample_frame_sync(session, frame):
        results.append(session._segment_pcm_sync(pcm))
    return results


def _clear_aborted_speech_turn(session) -> None:
    if session._turn_context is not None and not session._turn_context.terminal:
        session._turn_context.cancel("speech_too_short")
    session._turn_id = None
    session._refresh_gate()


async def _handle_segment_result(
    session, generation: int, was_speaking: bool, is_speaking: bool, segments
) -> None:
    if session._closed or generation != session._generation or not session._gate_open:
        return
    if not was_speaking and is_speaking:
        session._turn_id = uuid4().hex
        session._start_turn_context(session._turn_id)
        session._emit("state", state="speech_detected")
    if not segments:
        # Noise/cough exceeded speech_start_ms then dropped below min_speech_ms:
        # release the speculative turn slot so gate and idle reset stay live.
        if was_speaking and not is_speaking and session._turn_task is None and session._turn_id is not None:
            _clear_aborted_speech_turn(session)
        return
    # max_speech_ms and normal endpointing both finalize exactly one turn.
    session._close_gate()
    segment = segments[0]
    if session._turn_id is None:
        session._turn_id = uuid4().hex
    session._start_turn_context(session._turn_id)
    session._metrics.mark_speech_end()
    endpoint_wait = getattr(segment, "endpoint_wait_ms", None)
    if endpoint_wait is not None:
        session._metrics.record_stage_duration("vad_endpoint", endpoint_wait / 1000.0)
    generation = session._generation
    session._turn_task = asyncio.create_task(
        session._process_turn(
            segment.audio,
            segment.sample_rate,
            session._turn_id,
            generation,
            speech_ms=int(getattr(segment, "speech_ms", 0) or 0),
        )
    )


async def feed_pcm(session, pcm: np.ndarray) -> None:
    """Feed mono 16 kHz int16 PCM into Silero VAD and start a turn on endpoint."""
    if not session._gate_open or session._closed or session._segmenter is None:
        return
    loop = asyncio.get_running_loop()
    generation = session._generation
    was_speaking, is_speaking, segments = await loop.run_in_executor(
        session._voice_executor,
        session._segment_pcm_sync,
        pcm,
    )
    await _handle_segment_result(
        session, generation, was_speaking, is_speaking, segments
    )


async def finalize_capture(session) -> None:
    """Flush buffered VAD speech when capture is paused with finalize=True."""
    loop = asyncio.get_running_loop()
    generation = session._generation
    try:
        segments = await loop.run_in_executor(
            session._voice_executor,
            lambda: list(session._segmenter.flush()),
        )
        session._segmenter_reset_pending = True
        if session._closed or generation != session._generation:
            return
        if not segments:
            if session._turn_task is None and session._turn_id is not None:
                if session._turn_context is not None and not session._turn_context.terminal:
                    session._turn_context.cancel("speech_too_short")
                session._turn_id = None
            return
        session._close_gate()
        if session._turn_id is None:
            session._turn_id = uuid4().hex
        session._start_turn_context(session._turn_id)
        session._metrics.mark_speech_end()
        generation = session._generation
        segment = segments[0]
        session._turn_task = asyncio.create_task(
            session._process_turn(
                segment.audio,
                segment.sample_rate,
                session._turn_id,
                generation,
                speech_ms=int(getattr(segment, "speech_ms", 0) or 0),
            )
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        if not session._closed:
            logger.exception("Voice capture finalize failed")
            session._emit("state", state="error", error=str(exc))
    finally:
        session._finalize_task = None
        if not session._closed and session._turn_task is None:
            session._refresh_gate()


def speech_input_rejection_reason(
    audio: np.ndarray,
    sample_rate: int,
    speech_ms: int,
    transcription: Optional[dict],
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

    if not transcription:
        return None
    text = str(transcription.get("text", "")).strip()
    if not text:
        return "empty_transcript"

    confidence = transcription.get("confidence", transcription.get("avg_confidence"))
    min_confidence = float(getattr(settings, "min_confidence", 0.0) or 0.0)
    if confidence is not None and min_confidence:
        try:
            if float(confidence) < min_confidence:
                return "transcript_low_confidence"
        except (TypeError, ValueError):
            return "transcript_invalid_confidence"
    return None


def close_gate(session) -> None:
    """Close the microphone VAD gate and cancel any pending idle reset."""
    session._cancel_idle_reset()
    session._gate_open = False
    session._segmenter_reset_pending = True


def refresh_gate(session) -> None:
    """Recompute microphone VAD gate state and apply deferred history limits."""
    if (
        session._pending_history_limit is not None
        and session._turn_id is None
        and session._turn_task is None
        and not session._output_active
    ):
        from src.llm.service import set_session_history_limit
        from src.server.conversations import configure_avatar

        limit = session._pending_history_limit
        session._pending_history_limit = None
        session._conversation["history_max_messages"] = limit
        set_session_history_limit(session.sessionid, limit)
        configure_avatar(session.avatar, session._conversation)
    was_open = session._gate_open
    allowed = (
        not session._closed
        and not session._settings_switching
        and (
            (session._hands_free() or session._talk_held)
            if hasattr(session, "_hands_free")
            else bool(getattr(session.config.vad, "enabled", True))
        )
        and not session._prepare_error
        and not session._preparing
        and session._event_sink is not None
        and session._capture_requested
        and not session._manual_pause
        and not session._composer_editing
        and not session._output_active
        and session._turn_task is None
        and session._finalize_task is None
        and session._turn_id is None
    )
    session._gate_open = allowed
    if allowed and not was_open:
        session._segmenter_reset_pending = True
    if allowed and session._metrics is not None:
        session._metrics.mark_listening_resumed()
    session._emit("state", state="listening" if allowed else "paused")
    session._schedule_idle_reset()
