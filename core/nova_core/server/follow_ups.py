# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""延伸詢問：the questions a stage offers after an answer, written while it is being spoken."""
from __future__ import annotations

import asyncio
import json
import re
from collections import deque
from collections.abc import Callable
from typing import Optional

from nova_contracts.common import ServiceError
from nova_contracts.llm import FollowUpRequest, LlmService
from nova_core.utils.logging import logger

ASKED_KEPT = 6
# Installation steps may be asked about, but the next questions would be how to run the machine.
_SCRIPT = re.compile(r"\w\.sh\b")


def answer_material(rag_result, web_result, weather) -> Optional[tuple[str, ...]]:
    """What an answer relied on; ``None`` when the knowledge base had nothing to say.

    A passage that barely matched may be about something else: enough to try an
    answer with, not to suggest questions from.

    Without any source to look in (no knowledge base) the answer came from the
    model itself, and so may the next questions: that is an empty tuple.
    """
    material = [str(source.get("content") or "") for source in (rag_result or {}).get("sources") or ()
                if rag_result["status"] == "matched" and source.get("confident", True)
                and not _SCRIPT.search(str(source.get("content") or ""))]
    material += [str(source.get("text") or source.get("snippet") or "")
                 for source in (web_result or {}).get("sources") or ()]
    if weather:
        material.append(json.dumps(weather, ensure_ascii=False, default=str))
    material = tuple(filter(None, material))
    return None if rag_result is not None and not material else material


class FollowUpOffer:
    """The questions on offer in one stage conversation; at most one request runs."""

    def __init__(self, *, llm: Callable[[], Optional[LlmService]], emit: Callable[..., None]) -> None:
        self._llm = llm
        self._emit = emit
        self._task: Optional[asyncio.Task] = None
        self._asked: deque[str] = deque(maxlen=ASKED_KEPT)
        self.questions: tuple[str, ...] = ()

    def prepare(self, turn_id: str, *, settings, locale: str, question: str, answer: str,
                material: tuple[str, ...]) -> None:
        request = FollowUpRequest(settings=settings, locale=locale, question=question, answer=answer,
                                  material=material, asked=tuple(self._asked))
        self._asked.append(question)
        self._cancel()
        self._task = asyncio.create_task(self._suggest(turn_id, request))

    async def _suggest(self, turn_id: str, request: FollowUpRequest) -> None:
        try:
            self.questions = (await self._llm().suggest_follow_ups(request)).questions
        except ServiceError as exc:
            logger.warning("Follow-up questions skipped turn=%s: %s", turn_id, exc)
            return
        if self.questions:
            self._emit("follow_ups", turn_id=turn_id, questions=list(self.questions))

    def _cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def withdraw(self) -> None:
        """A new question makes the ones on offer stale."""
        self._cancel()
        if self.questions:
            self.questions = ()
            self._emit("follow_ups", questions=[])

    def reset(self) -> None:
        """Forget the visitor."""
        self.withdraw()
        self._asked.clear()

    def close(self) -> None:
        self._cancel()
