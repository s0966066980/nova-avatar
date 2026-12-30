# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Single-turn execution pipeline: ASR gate, pre-answer stages, LLM streaming, and error handling."""
from __future__ import annotations

import asyncio
from functools import partial
from io import BytesIO
from typing import Optional

import numpy as np
import soundfile as sf

from src.knowledge.config import retrieval_budget_seconds
from src.knowledge.schemas import RetrievalRequest
from src.knowledge.service import get_knowledge_service, retrieval_prompt
from src.knowledge.settings import resolve_refusal_message
from src.llm.service import llm_response, prepare_spoken_history, session_history
from src.server.reply_streaming.circuit_breaker import circuit_open_reply
from src.server.reply_streaming.turn import TurnState
from src.server.voice import register_dep, resolve_dep
from src.server.voice.audio_capture import speech_input_rejection_reason  # noqa: F401
from src.utils.logging import logger
from src.weather import (
    WeatherQuery,
    fixed_text,
    is_fast_pure_weather,
    resolve_weather_plan,
    weather_prompt,
    weather_service,
)

for _name, _obj in (
    ("get_knowledge_service", get_knowledge_service),
    ("llm_response", llm_response),
    ("prepare_spoken_history", prepare_spoken_history),
    ("resolve_weather_plan", resolve_weather_plan),
    ("session_history", session_history),
    ("weather_service", weather_service),
):
    register_dep(_name, _obj)


def normalize_retrieval_result(raw) -> dict:
    """Normalize dict or Pydantic retrieval responses into a plain dict."""
    if isinstance(raw, dict):
        return {
            "status": str(raw.get("status") or "empty"),
            "sources": list(raw.get("sources") or []),
        }
    dumped = raw.model_dump(mode="json")
    return {
        "status": str(dumped.get("status") or "empty"),
        "sources": list(dumped.get("sources") or []),
    }


async def process_speech_turn(
    session,
    audio: np.ndarray,
    sample_rate: int,
    turn_id: str,
    generation: int,
    *,
    speech_ms: int = 0,
) -> None:
    """Run pre-ASR gate, STT transcription, post-ASR gate, and turn generation."""
    loop = asyncio.get_running_loop()
    try:
        rejection = speech_input_rejection_reason(
            audio, sample_rate, speech_ms, None, session.config.asr
        )
        if rejection:
            logger.info("Dropped speech turn before ASR reason=%s", rejection)
            release_rejected_speech_turn(session, turn_id, generation, reason=rejection)
            return
        session._emit("state", state="stt", turn_id=turn_id)
        session.mark_stage_start("asr")
        asr_lang = None
        use_lang = getattr(session._asr, "supports_language_options", False) is True
        if use_lang:
            from src.server.conversations import resolve_asr_language

            asr_lang = resolve_asr_language(
                session.config,
                session._conversation.get("locale")
                if isinstance(session._conversation, dict)
                else None,
            )
        if callable(getattr(session._asr, "transcribe_pcm", None)):
            fn = (
                partial(session._asr.transcribe_pcm, audio, sample_rate, language=asr_lang)
                if use_lang
                else partial(session._asr.transcribe_pcm, audio, sample_rate)
            )
            result = await loop.run_in_executor(None, fn)
        else:
            wav = BytesIO()
            sf.write(wav, audio, sample_rate, format="WAV", subtype="PCM_16")
            fn = (
                partial(session._asr.transcribe, wav.getvalue(), language=asr_lang)
                if use_lang
                else partial(session._asr.transcribe, wav.getvalue())
            )
            result = await loop.run_in_executor(None, fn)
        session.mark_stage_end("asr")
        if not session._is_current(turn_id, generation):
            return
        rejection = speech_input_rejection_reason(
            audio, sample_rate, speech_ms, result, session.config.asr
        )
        if rejection:
            logger.info("Dropped speech turn after ASR reason=%s", rejection)
            release_rejected_speech_turn(session, turn_id, generation, reason=rejection)
            return
        text = str(result.get("text", "")).strip()
        session._emit("user_transcript", text=text, turn_id=turn_id)
        await generate_turn(session, text, turn_id, generation, input_source="speech")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        handle_turn_error(session, exc, turn_id, generation)


def release_rejected_speech_turn(
    session, turn_id: str, generation: int, *, reason: Optional[str] = None
) -> None:
    """Release a discarded speech turn and immediately resume listening."""
    if not session._is_current(turn_id, generation):
        return
    if reason:
        session._emit("speech_rejected", reason=reason, turn_id=turn_id)
    if session._turn_context is not None and not session._turn_context.terminal:
        session._turn_context.cancel(reason or "speech_rejected")
    session._turn_id = None
    session._turn_task = None
    session._refresh_gate()


async def process_text_turn(session, text: str, turn_id: str, generation: int) -> None:
    """Run turn generation for a typed console/stage turn."""
    try:
        await generate_turn(session, text, turn_id, generation, input_source="text")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        handle_turn_error(session, exc, turn_id, generation)


async def resolve_weather_plan_stage(session, raw_question: str) -> dict:
    """Resolve weather routing/clarification plan on a worker thread."""
    session.mark_stage_start("routing")
    try:
        plan_fn = resolve_dep("resolve_weather_plan", resolve_weather_plan)
        history_fn = resolve_dep("session_history", session_history)
        return await asyncio.to_thread(
            plan_fn,
            session.config,
            raw_question,
            history_fn(session.sessionid),
            session._weather_confirmed,
            weather_override=session._weather_snapshot,
            locale_override=session._conversation.get("locale", "zh-TW"),
        )
    finally:
        session.mark_stage_end("routing")


async def prepare_attachments_stage(
    session,
    question: str,
    resolved,
    turn_id: str,
    generation: int,
    loop: asyncio.AbstractEventLoop,
):
    """Run vision attachment analysis and report per-item progress."""
    from src.server.attachments import vision_ready

    if not await asyncio.to_thread(vision_ready, session.config):
        raise ValueError("vision_unavailable")
    if not session._is_current(turn_id, generation):
        return None
    session._emit(
        "attachment_status",
        turn_id=turn_id,
        state="reading",
        total=sum(len(p) for _, p in resolved),
    )

    def progress(index, total, source):
        loop.call_soon_threadsafe(
            lambda: session._emit(
                "attachment_status",
                turn_id=turn_id,
                state="analyzing",
                index=index,
                total=total,
                source=source,
            )
            if session._is_current(turn_id, generation)
            else None
        )

    return await asyncio.to_thread(
        session.attachments.prepare_question,
        question,
        resolved,
        session.avatar.config if getattr(session.avatar, "config", None) else session.config,
        progress,
        lambda: session._is_current(turn_id, generation),
    )


async def retrieve_knowledge_stage(session, question: str, rag_selection: dict) -> dict:
    """Retrieve knowledge snippets within the configured retrieval timeout budget."""
    session.mark_stage_start("retrieval")
    budget = retrieval_budget_seconds()
    try:
        knowledge_svc = resolve_dep("get_knowledge_service", get_knowledge_service)()
        raw_result = await asyncio.wait_for(
            knowledge_svc.retrieve(
                RetrievalRequest(
                    question=question,
                    dataset_ids=tuple(rag_selection["dataset_ids"]),
                    document_ids=tuple(rag_selection.get("document_ids") or ()),
                )
            ),
            timeout=budget,
        )
        return normalize_retrieval_result(raw_result)
    except asyncio.TimeoutError:
        logger.warning("Knowledge retrieval timed out after %.2fs", budget)
        return {"status": "unavailable", "sources": []}
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("Knowledge retrieval unavailable: %s", type(exc).__name__)
        return {"status": "unavailable", "sources": []}
    finally:
        session.mark_stage_end("retrieval")


def start_retrieval_stage(session, *, turn_id: str, question: str, rag_selection: dict) -> asyncio.Task:
    session._emit("state", state="retrieving", turn_id=turn_id)
    return asyncio.create_task(retrieve_knowledge_stage(session, question, rag_selection))


async def cancel_tasks(*tasks: Optional[asyncio.Task]) -> None:
    """Cancel any still-pending asyncio tasks and await their completion."""
    pending = [task for task in tasks if task is not None and not task.done()]
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def generate_turn(
    session,
    text: str,
    turn_id: str,
    generation: int,
    *,
    input_source: str,
) -> None:
    """Execute pre-answer routing/RAG/attachments and stream the LLM reply."""
    loop = asyncio.get_running_loop()
    session._event_loop = loop
    if not session._is_current(turn_id, generation):
        return
    session._emit("board_clear", turn_id=turn_id)
    if session._circuit_refused:
        reply = circuit_open_reply(session._conversation.get("locale", "zh-TW"))
        speak_fixed(session, text, reply, turn_id, generation, input_source)
        return
    raw_question = text
    rag_selection = session._rag_snapshot
    rag_enabled = bool(rag_selection["enabled"] and rag_selection["dataset_ids"])
    strict_grounding = bool(rag_selection.get("strict_grounding", True))
    resolved = session.attachments.validate_selection(session.attachments.selection)

    session.mark_stage_start("pre_answer")
    routing_task: Optional[asyncio.Task] = None
    attachments_task: Optional[asyncio.Task] = None
    retrieval_task: Optional[asyncio.Task] = None
    weather_task: Optional[asyncio.Task] = None
    rag_result = None
    weather_result = None
    try:
        routing_task = asyncio.create_task(resolve_weather_plan_stage(session, raw_question))
        if resolved:
            attachments_task = asyncio.create_task(
                prepare_attachments_stage(session, raw_question, resolved, turn_id, generation, loop)
            )
        elif rag_enabled and not is_fast_pure_weather(
            session.config, raw_question, session._weather_confirmed, weather_override=session._weather_snapshot
        ):
            retrieval_task = start_retrieval_stage(session, turn_id=turn_id, question=raw_question, rag_selection=rag_selection)

        weather_plan = await routing_task
        if not session._is_current(turn_id, generation):
            return
        if weather_plan.get("route") == "clarify":
            await cancel_tasks(attachments_task, retrieval_task)
            session.mark_stage_end("pre_answer")
            speak_fixed(session, raw_question, str(weather_plan.get("clarification") or ""), turn_id, generation, input_source)
            return

        if weather_plan.get("route") == "specialist":
            session._weather_confirmed = {
                "county": str(weather_plan.get("county") or ""),
                "town": str(weather_plan.get("town") or ""),
                "kind": str(weather_plan.get("kind") or "forecast"),
                "start_date": str(weather_plan.get("start_date") or ""),
                "end_date": str(weather_plan.get("end_date") or ""),
            }
            weather_svc = resolve_dep("weather_service", weather_service)
            weather_task = asyncio.create_task(
                weather_svc.query(WeatherQuery(**session._weather_confirmed))
            )

        if attachments_task is not None:
            prepared_text = await attachments_task
            if prepared_text is None or not session._is_current(turn_id, generation):
                return
            text = prepared_text
            if rag_enabled:
                retrieval_task = start_retrieval_stage(
                    session, turn_id=turn_id, question=text, rag_selection=rag_selection
                )

        weather_active = (
            bool(weather_plan.get("pure_weather"))
            or weather_plan.get("route") in {"specialist", "clarify"}
            or bool(weather_plan.get("context"))
        )
        if bool(weather_plan.get("pure_weather")) and not resolved:
            await cancel_tasks(retrieval_task)
            retrieval_task = None
        elif rag_enabled:
            if retrieval_task is None:
                retrieval_task = start_retrieval_stage(
                    session, turn_id=turn_id, question=text, rag_selection=rag_selection
                )
            rag_result = await retrieval_task
            if not session._is_current(turn_id, generation):
                return
            strict_refusal = bool(
                strict_grounding
                and not resolved
                and not weather_active
                and rag_result["status"] in {"empty", "unavailable"}
            )
            session._emit("rag_retrieval", turn_id=turn_id, status=rag_result["status"], sources=rag_result["sources"], strict_refusal=strict_refusal)
            if strict_refusal:
                await cancel_tasks(weather_task)
                session.mark_stage_end("pre_answer")
                refusal = resolve_refusal_message(rag_selection, session._conversation.get("locale", "zh-TW"))
                speak_fixed(session, raw_question, refusal, turn_id, generation, input_source)
                return

        if weather_task is not None:
            weather_result = await weather_task
            if not session._is_current(turn_id, generation):
                return
            session._emit(
                "weather_lookup", turn_id=turn_id, status=weather_result["status"],
                county=weather_result.get("county", ""), town=weather_result.get("town", ""),
                kind=weather_result.get("kind", ""), cached=bool(weather_result.get("cached", False)),
                query_seconds=float(weather_result.get("query_seconds", 0.0)),
            )
    finally:
        await cancel_tasks(routing_task, attachments_task, retrieval_task, weather_task)

    session.mark_stage_end("pre_answer")
    session._emit("state", state="llm", turn_id=turn_id)
    session._emit("assistant_response_start", turn_id=turn_id, input_source=input_source)
    turn_context = session._turn_context
    if turn_context is None:
        return
    if turn_context.state == TurnState.CREATED:
        turn_context.transition(TurnState.LLM_STREAMING)

    for stage in ("llm_first_token", "llm_first_speech", "llm_total", "first_fragment"):
        session.mark_stage_start(stage)

    kwargs = {
        "stream_to_avatar": True,
        "defer_history_commit": True,
        "chunk_guard": lambda sequence: session._accept_llm_chunk(turn_context, sequence),
        "datainfo": {
            "turn_id": turn_id,
            "generation": generation,
            "on_board": session._on_board_event,
        },
    }
    rag_contexts: list[str] = []
    if rag_result and rag_result["status"] == "matched":
        rag_contexts.append(retrieval_prompt(rag_result["sources"], strict_grounding=strict_grounding))
    if weather_result is not None:
        rag_contexts.append(weather_prompt(weather_result))
    elif weather_plan.get("context"):
        rag_contexts.append(str(weather_plan["context"]))
    if rag_contexts:
        kwargs["rag_context"] = "\n\n".join(rag_contexts)
    try:
        session.avatar._reply_rules_snapshot = session._rules_snapshot
        session.avatar._assistant_profile_snapshot = session._assistant_profile_snapshot
        session.avatar._reply_mode_callback = lambda mode: session._on_mode_event(turn_id, mode)
        session.avatar._incremental_board = True
    except Exception:
        pass

    llm_fn = resolve_dep("llm_response", llm_response)
    response = await loop.run_in_executor(None, lambda: llm_fn(text, session.avatar, **kwargs))
    session.mark_stage_end("llm_total")
    if not session._is_current(turn_id, generation):
        return
    response = str(response).strip()
    session._llm_finished = True
    session._emit("state", state="tts_ready", turn_id=turn_id)
    if not response:
        session._commit_history("no_audio", turn_id=turn_id)
        session._emit_turn_metrics("no_audio", turn_id=turn_id)
        session._turn_id = None
        session._turn_task = None
        session._refresh_gate()
        return
    session._emit("assistant_response_done", turn_id=turn_id, terminal_reason="completed")
    session._turn_task = None


def speak_fixed(
    session,
    question: str,
    response: str,
    turn_id: str,
    generation: int,
    input_source: str,
) -> None:
    """Send a fixed clarification response through TTS and played-only history."""
    response = fixed_text(response, session._conversation.get("locale", "zh-TW"))
    resolve_dep("prepare_spoken_history", prepare_spoken_history)(question, session.avatar, turn_id)
    if session._turn_context is not None and session._turn_context.state == TurnState.CREATED:
        session._turn_context.transition(TurnState.LLM_STREAMING)
    session._emit("assistant_response_start", turn_id=turn_id, input_source=input_source)
    session._emit("assistant_response_delta", turn_id=turn_id, sequence=0, text_delta=response)
    session.avatar.put_msg_txt(
        response,
        {"turn_id": turn_id, "generation": generation, "fragment_sequence": 0},
    )
    session._llm_finished = True
    session._turn_task = None
    session._emit("state", state="tts_ready", turn_id=turn_id)
    session._emit("assistant_response_done", turn_id=turn_id, terminal_reason="completed")


def handle_turn_error(session, exc: Exception, turn_id: str, generation: int) -> None:
    """Classify turn errors, update breaker/history/metrics, and reopen gate."""
    if not session._is_current(turn_id, generation):
        return
    from src.llm.cloud_presets import CloudLLMError
    from src.llm.context_usage import ContextCapacityError
    from src.server.attachments import AttachmentError
    from src.server.voice.events import remember_turn_id

    if isinstance(exc, CloudLLMError):
        if session._turn_context is not None:
            session._turn_context.fail(exc.error_code)
        session._commit_history(exc.error_code, turn_id=turn_id)
        session._emit_turn_metrics(exc.error_code, turn_id=turn_id)
        logger.error("Voice turn failed reason=%s", exc.error_code)
        session._emit("state", state="error", error=exc.error_code, error_message=exc.user_message, turn_id=turn_id)
    elif isinstance(exc, AttachmentError):
        if session._turn_context is not None:
            session._turn_context.fail("attachment_error")
        remember_turn_id(session._history_finalized_turns, turn_id)
        session._emit("state", state="error", error=str(exc), turn_id=turn_id)
        session._emit_turn_metrics("attachment_error", turn_id=turn_id)
    elif isinstance(exc, ContextCapacityError):
        if session._turn_context is not None:
            session._turn_context.fail("context_capacity")
        remember_turn_id(session._history_finalized_turns, turn_id)
        session._emit("state", state="error", error="context_capacity", turn_id=turn_id)
        session._emit_turn_metrics("context_capacity", turn_id=turn_id)
    else:
        if session._turn_context is not None:
            session._turn_context.fail("pipeline_error")
        if session._counts_toward_circuit():
            if session._circuit_breaker.record_pipeline_error():
                logger.warning(
                    "reply streaming circuit opened session=%s reason=pipeline_error",
                    session.sessionid,
                )
        session._commit_history("pipeline_error", turn_id=turn_id)
        session._emit_turn_metrics("pipeline_error", turn_id=turn_id)
        logger.error("Voice turn failed reason=pipeline_error type=%s", type(exc).__name__)
        session._emit("state", state="error", error="pipeline_error", turn_id=turn_id)

    session._turn_id = None
    session._turn_task = None
    session._refresh_gate()
