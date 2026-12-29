# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Outbound audio commit, fragment playback barrier, and tail-guard lifecycle."""
from __future__ import annotations

import asyncio

from src.utils.logging import logger

OUTPUT_STALL_FRAMES = 50  # one second at the 20 ms audio commit clock


def on_output_audio(session, active: bool) -> None:
    """Handle outbound WebRTC audio track activity for frame-accurate gating."""
    if session._closed:
        return
    if active:
        session._silent_output_frames = 0
        session._tts_pending_silent_frames = 0
        if session._metrics is not None:
            had_first_audio = session._metrics.snapshot().get("first_audio_seconds") is not None
            session._metrics.mark_first_audio()
            session._metrics.mark_stage_end("avatar_to_webrtc_commit")
            session._metrics.mark_stage_end("webrtc_audio_commit")
            if not had_first_audio:
                logger.info(
                    "first active audio committed turn=%s stages=%s",
                    session._turn_id,
                    session._metrics.snapshot().get("stage_seconds", {}),
                )
        if not session._output_active:
            session._output_active = True
            session._close_gate()
            session._emit("speaking_start", turn_id=session._turn_id)
            session._emit("state", state="avatar_speaking", turn_id=session._turn_id)
        return
    if session._metrics is not None:
        session._metrics.mark_output_stopped()
    if not session._output_active:
        if session._has_unended_fragments():
            if session._tts_has_pending_work():
                session._tts_pending_silent_frames += 1
                max_tts_stall = max(
                    OUTPUT_STALL_FRAMES * 4,
                    session._inter_fragment_stall_frames * 2,
                )
                if session._tts_pending_silent_frames >= max_tts_stall:
                    logger.warning(
                        "Initial output stalled awaiting TTS pending work (silent=%d/%d)",
                        session._tts_pending_silent_frames,
                        max_tts_stall,
                    )
                    session._fail_playback_turn()
                else:
                    session._silent_output_frames = 0
                return
            session._silent_output_frames += 1
            if session._silent_output_frames >= OUTPUT_STALL_FRAMES:
                session._fail_playback_turn()
        return
    is_still_rendering = getattr(session.avatar, "is_speaking", None)
    direct_audio_enabled = bool(getattr(session.avatar, "direct_audio_enabled", False))
    if not direct_audio_enabled and callable(is_still_rendering) and is_still_rendering():
        session._silent_output_frames = 0
        return
    session._silent_output_frames += 1
    if session._silent_output_frames < 3:
        return
    if not session._all_registered_fragments_ended():
        if session._tts_has_pending_work():
            session._tts_pending_silent_frames += 1
            max_tts_stall = max(
                OUTPUT_STALL_FRAMES * 4,
                session._inter_fragment_stall_frames * 2,
            )
            if session._tts_pending_silent_frames >= max_tts_stall:
                logger.warning(
                    "Output stalled awaiting TTS pending work (silent=%d/%d llm_finished=%s)",
                    session._tts_pending_silent_frames,
                    max_tts_stall,
                    session._llm_finished,
                )
                session._fail_playback_turn()
            else:
                session._silent_output_frames = 0
            return
        stall_limit = (
            session._inter_fragment_stall_frames
            if not session._llm_finished
            else OUTPUT_STALL_FRAMES
        )
        if session._silent_output_frames >= stall_limit:
            session._fail_playback_turn()
        return
    session._output_active = False
    session._silent_output_frames = 0
    session._tts_pending_silent_frames = 0
    session._emit("speaking_end", turn_id=session._turn_id)
    if session._tail_task:
        session._tail_task.cancel()
    session._tail_task = asyncio.create_task(session._finish_tail_guard())


def register_fragment(session, text: str, eventpoint: dict) -> bool:
    """Register private fragment text before TTS; never expose it early."""
    if not session.accepts_media(eventpoint, "fragment_register"):
        session.record_stale_drop("fragment_register", "stale_generation")
        return False
    try:
        sequence = int(eventpoint["fragment_sequence"])
    except (KeyError, TypeError, ValueError):
        return False
    with session._fragment_lock:
        session._fragment_texts.setdefault(sequence, str(text))
    session.mark_stage_end("first_fragment")
    for stage in (
        "tts_first_encoded",
        "tts_pcm_available",
        "tts_first_pcm",
        "musetalk_first_batch",
        "musetalk_inference_first_result",
        "avatar_pasteback_done",
        "webrtc_audio_enqueue",
        "webrtc_video_enqueue",
        "avatar_to_webrtc_commit",
        "webrtc_audio_commit",
    ):
        session.mark_stage_start(stage)
    return True


def on_fragment_synthesis_failed(session, eventpoint: dict, reason: str) -> None:
    """Marshal a TTS-worker failure onto the session event loop."""
    failed_event = dict(eventpoint or {})
    if not session.accepts_media(failed_event, "fragment_synthesis_failure"):
        session.record_stale_drop("fragment_synthesis_failure", "stale_generation")
        return
    loop = session._event_loop
    if loop is not None and loop.is_running():
        loop.call_soon_threadsafe(
            session._handle_fragment_synthesis_failure,
            failed_event,
            str(reason),
        )
        return
    session._handle_fragment_synthesis_failure(failed_event, str(reason))


def handle_fragment_synthesis_failure(session, eventpoint: dict, reason: str) -> None:
    """Fail the current playback turn when an active fragment synthesis fails."""
    if not session.accepts_media(eventpoint, "fragment_synthesis_failure"):
        session.record_stale_drop("fragment_synthesis_failure", "stale_generation")
        return
    try:
        sequence = int(eventpoint["fragment_sequence"])
    except (KeyError, TypeError, ValueError):
        return
    with session._fragment_lock:
        if sequence not in session._fragment_texts or sequence in session._ended_fragment_sequences:
            return
    logger.warning(
        "TTS fragment failed turn=%s generation=%s fragment=%s reason=%s",
        eventpoint.get("turn_id"),
        eventpoint.get("generation"),
        sequence,
        reason,
    )
    session._fail_playback_turn(reason_prefix="tts_error")


def fragment_playback_committed(session, eventpoint: dict) -> bool:
    """True after a non-silent WebRTC frame for this current fragment has been sent."""
    if not isinstance(eventpoint, dict) or not session.accepts_media(
        eventpoint, "fragment_playback_commit"
    ):
        return False
    try:
        sequence = int(eventpoint["fragment_sequence"])
    except (KeyError, TypeError, ValueError):
        return False
    with session._fragment_lock:
        return sequence in session._played_fragment_sequences


def fragment_playback_ended(session, eventpoint: dict) -> bool:
    """True when the fragment ended or belongs to a stale generation."""
    if not session.accepts_media(eventpoint, "fragment_playback_end"):
        return True
    try:
        sequence = int(eventpoint["fragment_sequence"])
    except (KeyError, TypeError, ValueError):
        return True
    with session._fragment_lock:
        return sequence in session._ended_fragment_sequences


def on_output_audio_frame(session, eventpoint: dict, active: bool) -> None:
    """Commit subtitle/text only after a current non-silent audio frame."""
    if not isinstance(eventpoint, dict) or not session.accepts_media(
        eventpoint, "playback_text_commit"
    ):
        return
    try:
        sequence = int(eventpoint["fragment_sequence"])
    except (KeyError, TypeError, ValueError):
        return

    committed_text = None
    ended = False
    with session._fragment_lock:
        if active and sequence not in session._played_fragment_sequences:
            text = session._fragment_texts.get(sequence)
            if text is not None:
                session._played_fragment_sequences.add(sequence)
                session._played_fragments.append(text)
                committed_text = text
        if (
            eventpoint.get("fragment_end")
            and sequence in session._played_fragment_sequences
            and sequence not in session._ended_fragment_sequences
        ):
            session._ended_fragment_sequences.add(sequence)
            ended = True

    if committed_text is not None:
        session._emit(
            "assistant_fragment",
            text=committed_text,
            turn_id=str(eventpoint["turn_id"]),
            fragment_sequence=sequence,
        )
    if ended:
        session._emit(
            "assistant_fragment_end",
            turn_id=str(eventpoint["turn_id"]),
            fragment_sequence=sequence,
        )


def played_assistant_text(session) -> str:
    """Join only fragments that have actually been committed to audio output."""
    with session._fragment_lock:
        from src.llm.text_normalizer import join_spoken_fragments

        return join_spoken_fragments(session._played_fragments)


def all_registered_fragments_ended(session) -> bool:
    with session._fragment_lock:
        registered = set(session._fragment_texts)
        if not registered:
            return True
        return session._llm_finished and registered.issubset(session._ended_fragment_sequences)


def has_unended_fragments(session) -> bool:
    with session._fragment_lock:
        return (
            session._llm_finished
            and bool(session._fragment_texts)
            and not set(session._fragment_texts).issubset(session._ended_fragment_sequences)
        )


def tts_has_pending_work(session) -> bool:
    tts = getattr(session.avatar, "tts", None)
    has_pending_work = getattr(tts, "has_pending_work", None)
    return bool(has_pending_work()) if callable(has_pending_work) else False


def fail_playback_turn(
    session, *, reason_prefix: str = "playback_error", error_code: str | None = None
) -> None:
    """Abort a stalled or failed playback turn, commit played history, and reopen gate."""
    turn_id = session._turn_id
    if not turn_id:
        return
    reason = (
        f"{reason_prefix}_after_commit"
        if session.played_assistant_text
        else f"{reason_prefix}_before_commit"
    )
    if session._turn_context is not None and not session._turn_context.terminal:
        session._turn_context.fail(reason)
    if session._counts_toward_circuit():
        if session._circuit_breaker.record_pipeline_error():
            logger.warning(
                "reply streaming circuit opened session=%s reason=%s",
                session.sessionid,
                reason,
            )
    session._commit_history(reason, turn_id=turn_id)
    session._emit_turn_metrics(reason, turn_id=turn_id)
    session._generation += 1
    session.avatar.flush_talk()
    if session._media_player is not None:
        session._media_player.discard_stale_media()
    session._output_active = False
    session._silent_output_frames = 0
    session._tts_pending_silent_frames = 0
    cancel_extra = {"error_code": error_code} if error_code else {}
    session._emit("turn_cancelled", turn_id=turn_id, reason=reason, **cancel_extra)
    session._emit("state", state="error", error=(error_code or reason), turn_id=turn_id)
    try:
        current_task = asyncio.current_task()
    except RuntimeError:
        current_task = None
    for attr in ("_turn_task", "_tail_task"):
        task = getattr(session, attr, None)
        if task is not None and task is not current_task and not task.done():
            task.cancel()
        if attr == "_turn_task" or hasattr(session, attr):
            setattr(session, attr, None)
    session._turn_id = None
    session._refresh_gate()


async def finish_tail_guard(session) -> None:
    """Commit completed turn, wait for tail guard, and reopen microphone gate."""
    turn_id = session._turn_id
    generation = session._generation
    session._emit("state", state="tail_guard", turn_id=turn_id)
    session._commit_history("completed", turn_id=turn_id)
    session._emit_turn_metrics("completed", turn_id=turn_id)
    if session._counts_toward_circuit():
        session._circuit_breaker.record_turn_success()
    await asyncio.sleep(0.3)
    if (
        session._generation == generation
        and session._turn_id == turn_id
        and not session._closed
    ):
        session._turn_id = None
        session._refresh_gate()
