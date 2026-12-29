# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Stage: a visitor at the stage is not told how to operate the machine."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Optional

from nova_contracts.locales import localized
from nova_core.server.answer_stages.context import AnswerInputs, Speak, StageContext
from nova_core.utils.logging import logger

# A passage with something to type at the machine is written for whoever runs it.
_COMMAND = re.compile(r"\bCtrl\s*\+|\b(?:bash|sudo|systemctl)\s+\S", re.I)


async def visitor_scope_stage(ctx: StageContext, inputs: AnswerInputs, question: str,
                              role_plan: Optional[dict]) -> "AnswerInputs | Speak | None":
    """Withhold operating instructions; a question about nothing else goes to the staff.

    The console keeps every passage: there the operator is the one asking.
    """
    sources = (inputs.rag_result or {}).get("sources") or []
    allowed = [source for source in sources if not _COMMAND.search(str(source.get("content") or ""))]
    if not ctx.for_visitor or len(allowed) == len(sources):
        return inputs
    best = sources[0]
    if best not in allowed and best.get("confident", True):
        logger.info("Operating question at the stage referred to the staff")
        ctx.forget_question()
        return Speak(localized(
            ctx.locale, "這部分由現場人員負責，請洽詢現場人員。",
            "The on-site staff take care of that. Please ask them.",
            "そちらは会場スタッフが担当しています。スタッフにお尋ねください。",
            "그 부분은 현장 직원이 담당합니다. 직원에게 문의해 주세요."))
    return replace(inputs, rag_result={
        **inputs.rag_result, "status": "matched" if allowed else "empty", "sources": allowed})
