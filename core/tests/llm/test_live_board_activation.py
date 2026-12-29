# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Opt-in measurement of how often the configured real model opens the board.

Run with NOVA_AVATAR_LIVE_LLM_CONTRACT=1 and ``-m gpu -s``. It uses the default
Rules, whatever the console saved, and stops each reply once its mode is known.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from itertools import count
import os

import pytest

from nova_contracts.llm import (
    Question, ReplyModeChosen, ReplyRequest, ReplyRules, RetrievedChunk, SpokenTurn, TurnCommit,
    WebEvidence, WebSearchResult, WebSource,
)
from nova_core.config.loader import load_config
from nova_llm.adapter import InProcessLlmService
from nova_llm.config_section import llm_session
from nova_llm.rules import default_rules

pytestmark = [
    pytest.mark.conversation, pytest.mark.live, pytest.mark.gpu,
    pytest.mark.skipif(os.getenv("NOVA_AVATAR_LIVE_LLM_CONTRACT") != "1",
                       reason="set NOVA_AVATAR_LIVE_LLM_CONTRACT=1 to query the configured model"),
]

BOARD_QUESTIONS = (
    "說明安裝的三個步驟", "請分析台灣的歷史", "怎麼申請護照", "如何準備面試", "台北有什麼好玩的",
    "減重有哪些方法", "租房子要注意什麼", "泡一杯手沖咖啡要怎麼做", "電動車跟油車差在哪",
    "推薦幾個台南小吃", "你可以幫我做什麼", "地震的時候該怎麼辦", "怎麼學好英文",
    "介紹一下人工智慧的應用", "感冒了怎麼辦", "介紹台灣的夜市", "你們有什麼服務",
    "用看板告訴我怎麼存錢", "列出五種水果的好處", "護照要怎麼辦理", "想辦護照，流程是什麼",
    "申請護照需要哪些東西", "咖啡跟茶差在哪裡", "感冒的時候要怎麼照顧自己", "學英文有什麼方法",
    "去台南要吃什麼", "台灣有哪些有名的夜市", "搬家前要準備什麼", "怎麼選筆電", "你有哪些功能",
    "第一次露營要注意什麼", "比較一下高鐵和台鐵", "早餐可以吃什麼比較健康", "怎麼煮白飯",
)
SIMPLE_QUESTIONS = (
    "你好", "謝謝你", "你叫什麼名字", "台灣最高的山是哪一座", "一公里等於幾公尺", "今天心情真好",
    "不要用看板，告訴我怎麼泡茶", "台灣的首都在哪裡", "現在幾月", "玉山有多高", "台積電哪年成立",
    "開放時間是幾點", "可以再說一次嗎", "你會說英文嗎", "台北在台灣的北部嗎", "好的我知道了",
    "一年有幾天", "你覺得我今天穿這樣好看嗎", "咖啡和茶哪個比較好",
)
SIMPLE_HISTORY = (
    ("你好", "你好！很高興見到你，有什麼我可以幫忙的嗎？"),
    ("台灣最高的山是哪一座", "台灣最高的山是玉山，海拔3952公尺。"),
    ("我最近有點累", "辛苦了，記得多休息。早點睡覺、多喝水，也可以出門走走放鬆心情。"),
)
BOARD_HISTORY = (
    ("如何存錢", "存錢要先掌握收支並養成固定習慣，具體做法已整理在看板。"),
    ("出國要準備什麼", "出國前先確認證件與行程安排，詳細項目已整理在看板。"),
    ("怎麼養貓", "養貓要先準備安全舒適的環境，具體內容已整理在看板。"),
)
KNOWLEDGE = (
    RetrievedChunk(document_name="展場簡介.md", content=(
        "本展場位於一樓大廳，開放時間為上午九點至下午五點，提供導覽、諮詢與設備借用服務。")),
    RetrievedChunk(document_name="常見問題.md", content=(
        "訪客可於服務台領取導覽手冊，團體參觀請提前三天預約。")),
)
# history, retrieval, whether the web answered, lowest accepted share of boards
SITUATIONS = {
    "no history": ((), (), False, 0.85),
    "after boards": (BOARD_HISTORY, (), False, 0.85),
    "knowledge": ((), KNOWLEDGE, False, 0.85),
    "knowledge after simple replies": (SIMPLE_HISTORY, KNOWLEDGE, False, 0.85),
    "web": ((), (), True, 0.70),
}


def _web(question: str) -> WebEvidence:
    return WebEvidence(result=WebSearchResult(status="snippets", query=question, sources=(
        WebSource(id="1", title=question, url="https://example.com",
                  snippet=question + "的相關整理，包含重點說明與注意事項。"),)))


def test_the_board_opens_consistently_across_situations():
    config = load_config("config/config.yaml")
    rules = ReplyRules(revision=1, **default_rules())
    service = InProcessLlmService()
    session_ids = count(1)
    cases = [(name, wants_board, question, next(session_ids)) for name in SITUATIONS
             for wants_board, questions in ((True, BOARD_QUESTIONS), (False, SIMPLE_QUESTIONS))
             for question in questions]

    def opens_board(case) -> bool:
        name, _, question, session_id = case
        history, retrieval, web, _ = SITUATIONS[name]
        session = llm_session(config, session_id)
        for index, (asked, answered) in enumerate(history):
            turn = f"{session_id}-{index}"
            service.begin_turn(SpokenTurn(session=session, question=asked, turn_id=turn))
            service.commit_turn(TurnCommit(session_id=session_id, turn_id=turn,
                                           assistant_text=answered, terminal_reason="completed"))
        events = service.reply(ReplyRequest(
            session=session, question=Question(text=question), rules=rules, turn_id=f"{session_id}-q",
            report_mode=True, report_board=True, retrieval=retrieval,
            web=_web(question) if web else None))
        try:
            return next(event.mode for event in events if isinstance(event, ReplyModeChosen)) == "board"
        finally:
            events.close()

    opens_board((*cases[0][:3], next(session_ids)))  # starts the owned llama-server once, before the threads
    with ThreadPoolExecutor(4) as pool:
        results = list(zip(cases, pool.map(opens_board, cases)))

    low, unwanted = [], []
    for name, (_, _, _, minimum) in SITUATIONS.items():
        boards = [opened for case, opened in results if case[0] == name and case[1]]
        wrong = [case[2] for case, opened in results if case[0] == name and not case[1] and opened]
        print(f"{name}: board {sum(boards)}/{len(boards)}, unwanted {wrong}")
        if sum(boards) < minimum * len(boards):
            low.append(name)
        unwanted += wrong
    assert not low
    assert len(unwanted) <= 0.05 * len(SITUATIONS) * len(SIMPLE_QUESTIONS), unwanted
