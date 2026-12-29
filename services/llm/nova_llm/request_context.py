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
    # The question comes again after it, or small talk is answered by reciting the Rule.
    rule = ('[系統附註：看板啟用規則。只用來選擇模式，不要在回答中提到]\n' + activation.strip()
            + '\n[訪客說的話]\n' + str(question))
    instructions = [rule, getattr(question, 'request_instructions', '')]
    value = RequestQuestion(question, '\n\n'.join(filter(None, instructions)))
    value.web_evidence = getattr(question, 'web_evidence', False)
    return value


def board_follow_up(question, spoken):
    """Ask for the board that the spoken simple answer to ``question`` left out."""
    asked = ('[本輪指定]\n本輪已選定 BOARD。你剛才已口述：「' + spoken.strip() + '」\n'
             '現在把這個回答的具體項目逐項寫進看板；沒有依據的內容不要編造。')
    value = RequestQuestion(question, '\n\n'.join(filter(None, [getattr(question, 'request_instructions', ''), asked])))
    value.board_only = True
    return value
