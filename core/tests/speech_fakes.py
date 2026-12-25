# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Answer the way the core does, from one engine: ``stream_reply`` reads its reply."""

from types import SimpleNamespace
from uuid import uuid4

from nova_core.server.reply_streaming.llm_reply import stream_reply
from nova_core.server.reply_streaming.speech import ReplySpeech
from nova_llm.reply_events import review_fragment
from nova_llm.rules import snapshot_from_config

_CALLBACK_KEYS = ("on_board", "on_mode", "rules_snapshot", "incremental_board")


def engine_answer(llm, message, *, speech=None, datainfo=None, chunk_guard=None,
                  reply_mode=None, rag_context="", commit=True):
    """Answer with the engine ``llm`` alone; its history is committed unless ``commit`` is false."""
    info = dict(datainfo or {})
    on_mode, on_board = info.get("on_mode"), info.get("on_board")
    turn_id = str(info.get("turn_id") or uuid4().hex)
    begin_history = getattr(llm, "begin_history_turn", None)
    transaction = begin_history(message, turn_id=turn_id) if begin_history else None

    def reply(_request):
        return llm.reply_events(
            message,
            turn_id=turn_id,
            rules_snapshot=info.get("rules_snapshot") or snapshot_from_config(llm.config),
            history_transaction=transaction,
            reply_mode=reply_mode,
            report_mode=on_mode is not None,
            report_board=on_board is not None,
            incremental_board=bool(info.get("incremental_board")),
            stream_speech=speech is not None,
            rag_context=rag_context,
        )

    service = SimpleNamespace(
        reply=reply,
        review_fragment=lambda request: review_fragment(request.context, request.state, request.fragment))
    outcome = stream_reply(service, SimpleNamespace(turn_id=turn_id), speech=speech,
                           chunk_guard=chunk_guard, on_mode=on_mode, on_board=on_board)
    if transaction is not None and commit:
        llm.commit_history_turn(
            transaction, assistant_text="" if outcome.fenced else outcome.text,
            terminal_reason="cancelled" if outcome.fenced else "completed")
    return outcome.text


def spoken_answer(llm, message, avatar=None, *, stream=True, datainfo=None,
                  chunk_guard=None, **kwargs):
    """Play the answer on ``avatar`` (when streaming) and return the spoken text.

    Mirrors ``VoiceTurnSession``: a sink exists when something is played or
    web speech must be bounded at fragment boundaries.
    """
    target = avatar if stream else None
    speech = None
    if target is not None or getattr(message, "web_evidence", False):
        envelope = {
            key: value for key, value in dict(datainfo or {}).items()
            if key not in _CALLBACK_KEYS
        }
        speech = ReplySpeech(
            target, envelope,
            settings=getattr(llm.config, "reply_streaming", None),
            chunk_guard=chunk_guard,
        )
    return engine_answer(
        llm, message, speech=speech, datainfo=datainfo, chunk_guard=chunk_guard, **kwargs,
    )
