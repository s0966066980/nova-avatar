# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Backend-owned, request-only instructions; str() retains the original question."""
import re

# "What can you do?", as typed or as transcribed in simplified characters.
_ASKS_ABILITY = re.compile("[你您](?:可以|能夠|能|會|会|知道|懂)(?:[幫帮替為为]我)?(?:做|提供|回答|介紹|介绍)?"
                           "(?:哪些|(?:什麼|什么|甚麼)(?![時时]))")


class RequestQuestion(str):
    def __new__(cls, question, instructions):
        value = super().__new__(cls, str(question))
        value.request_instructions = instructions
        if hasattr(question, 'parts'):
            value.parts = list(question.parts)
        return value


def with_reference_rule(question, today, closed=None, *, foreign=False):
    """Say beside the question how to use the passages found for it.

    A small model reads the passages long before the question: it then praises a
    pool that a notice in the same passage says is closed, or drops a digit of a phone number.
    ``closed`` is the ``(subject, last day)`` of a closure in force today. The notice itself stays among
    the passages: its text comes from outside and must not read as an instruction. ``foreign`` words it in English:
    a Chinese note beside the question pulls the answer of another language into Chinese.
    """
    if foreign:
        rule = (
            f'[System note: today is {today}. Never mention this note]\n'
            'The first spoken sentence gives the answer itself (name, time, price or place), taken from the reference '
            'material and translated. Copy phone numbers, times and prices in digits.\n'
            'Each board item is one short translated fact that answers the question; list every match the material names.')
        if closed:
            rule += (f'\n[Status today] {closed[0]} is CLOSED until {closed[1]} (see the notice in the reference '
                     'material). The first spoken sentence and the first board item say so; normal hours come after.')
    else:
        note = '使用參考資料回答時，不要在回答中提到這段附註]'
        if _ASKS_ABILITY.search(question):
            # Otherwise a small model answers "from the material you provided", more so when told not to.
            # Only here: beside other questions this wording draws in unrelated facts.
            note = '不要在回答中提到這段附註]\n訪客問你能做什麼時，直接說出你能介紹的主題。'
        rule = (
            f'[系統附註：今天是 {today}。{note}\n'
            '口語第一句就說出答案本身（名稱、時間、價格或地點），不要只說「資訊如下」或形容很美、很方便。\n'
            '電話、時刻、價格與門牌一律用阿拉伯數字照抄，例如 06-1234567、07:30，不要改寫成國字。\n'
            '看板先寫直接回答問題的項目，與問題無關的不要列；問有哪些時，把參考資料裡提到的都列出來。\n'
            '看板每項只寫一句三十字以內的事實。問題提到兩件事（例如甲和乙），看板就要有甲的項目，也要有乙的項目。')
        if closed:
            rule += (f'\n[今天的狀態] 「{closed[0]}」不開放，到 {closed[1]} 為止（見參考資料的公告）。\n'
                     '口語第一句必須先說目前不開放、到哪一天為止（只說結束日期）；'
                     '用看板時，第一項也寫這件事，之後才寫平常的時間。')
    return RequestQuestion(question, rule)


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
