# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Backend-owned, request-only instructions; str() retains the original question."""

class RequestQuestion(str):
    def __new__(cls, question, instructions):
        value = super().__new__(cls, str(question))
        value.request_instructions = instructions
        if hasattr(question, 'parts'):
            value.parts = list(question.parts)
        return value


def with_activation_rule(question, activation):
    """Repeat the saved activation Rule beside the question.

    In the system prompt alone, history and retrieved text sit between the Rule
    and the question, and a small model then often skips the board.
    """
    # Before any web evidence: after it, the Rule is read far from the question.
    instructions = ['[看板啟用規則]\n' + activation.strip(), getattr(question, 'request_instructions', '')]
    value = RequestQuestion(question, '\n\n'.join(filter(None, instructions)))
    value.web_evidence = getattr(question, 'web_evidence', False)
    return value
