# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Questions a visitor may ask next, written after an answer.

One short history-free call. For each question the model first copies the fact
that answers it from the reference material; a small model offers many questions
the material cannot answer, so one whose fact is not in the material is dropped.
"""
from __future__ import annotations

import asyncio
import json
import re
from difflib import SequenceMatcher

from openai import AsyncOpenAI

from nova_contracts.locales import foreign_language, localized
from nova_llm import cloud
from nova_llm.llamacpp_protocol import thinking_request_fields

CANDIDATES = 5
SHOWN = 3
MATERIAL_CHARS = 4000
# Characters and ending of a question that fits one line of the stage, per conversation
# language: small models otherwise slip back into the language of the material.
QUESTION = {
    "en-US": ("[A-Za-z0-9' -]{4,40}", "?"),
    "ja-JP": ("[0-9A-Za-z\u3040-\u30ff\u3400-\u9fff]{3,18}", "か？"),
    "ko-KR": ("[0-9\uac00-\ud7a3 ]{4,24}", "?"),
}
CHINESE_QUESTION = ("[0-9A-Za-z\u3400-\u9fff]{4,14}", "？")
SAME_FACT = .72
COPIED = .8

KANA, HANGUL = "\u3040-\u30ff", "\uac00-\ud7a3"


def _fact(material: str) -> str:
    """A fact stays in the material's script: small models otherwise translate what they should copy."""
    foreign = "".join(script for script in (KANA, HANGUL) if not re.search(f"[{script}]", material))
    return r'"\"" [^"\\\x00-\x1f\[\]{}<>' + foreign + r']{4,60} "\""'


class FollowUpError(ValueError):
    """No usable follow-up questions for this answer."""


def _grammar(locale: str, material: str) -> str:
    body, end = QUESTION.get(locale, CHINESE_QUESTION)
    return "\n".join([
        'root ::= "{\\"items\\":[" ' + ' "," '.join(["item"] * CANDIDATES) + ' "]}"',
        'item ::= "{' + ('\\"fact\\":" fact ",' if material else "") + '\\"question\\":\\"" question "\\"}"',
        f'question ::= {body} "{end}"',
        *([f"fact ::= {_fact(material)}"] if material else [])])


def _messages(config, question, answer, material, asked, locale) -> list[dict]:
    identity = config.llm.assistant_profile
    language = foreign_language(locale)
    example = localized(locale, "有什麼設施適合小孩？", "What is there for kids?",
                        "子供向けの施設はありますか？", "아이들 시설이 있나요?")
    style = (f"一律以 {language} 書寫，六個單字以內" if language else "繁體中文，十個字以內") + "，越短越好，用問號結尾"
    rules = [f"question 是訪客的口吻，{style}，單獨看也懂在問什麼。",
             "五題問的事情都不同，不重問已問過的。",
             "從最接近剛才話題、回答裡還沒說到的事開始。"]
    if material:
        rules.insert(0, "先從資料逐字抄一段事實到 fact，不可改寫；再寫一個用這段事實就能完整回答的 question。"
                        "資料沒寫的事（例如沒寫出的價格、時間、種類）不可以問。")
        rules.append('例：fact「有兒童池、兒童遊戲區」，question「' + example + "」。")
        shape = '{"items":[{"fact":"資料原文","question":"問題"}]}'
    else:
        rules.append("只問你確定答得出來的事。")
        shape = '{"items":[{"question":"問題"}]}'
    system = "\n".join([
        *([f"你是{identity.assistant_name}。"] if identity.assistant_name else []),
        f"訪客剛問完一題。請設計 {CANDIDATES} 個他接下來最可能想問的延伸問題。",
        *(f"{n}. {rule}" for n, rule in enumerate(rules, 1)),
        f"只輸出 JSON，共 {CANDIDATES} 項：{shape}",
        *([f"\n資料：\n{material}"] if material else [])])
    user = f"已問過：{'、'.join(asked) or '無'}\n剛問：{question}\n剛才的回答：{answer}"
    if language:
        user += f"\n[Write every question in {language}.]"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


async def _complete(config, messages: list[dict], grammar: str, max_tokens: int) -> str:
    if cloud.is_cloud(config.llm.provider):
        return await cloud.complete(config.llm, messages, max_tokens, json_output=True)
    extra, options = dict(config.llm.extra_body or {}), {}
    if config.llm.provider == "llamacpp":
        for key in ("reasoning_effort", "think", "keep_alive", "options"):
            extra.pop(key, None)
        extra.update(thinking_request_fields(), grammar=grammar)
    else:
        options["response_format"] = {"type": "json_object"}
    # config.llm URL and key were set together from one allowlisted endpoint.
    async with AsyncOpenAI(api_key=config.llm.api_key or "nova-avatar-local",
                           base_url=config.llm.base_url, timeout=15., max_retries=0) as client:
        response = await client.chat.completions.create(
            model=config.llm.model, messages=messages, stream=False, temperature=.3,
            max_tokens=max_tokens, extra_body=extra or None, **options)
        return response.choices[0].message.content or ""


def _items(raw: str) -> list:
    text = re.sub(r"^\s*```(?:json)?|```\s*$", "", str(raw))
    items = json.loads(text)["items"]
    if not isinstance(items, list):
        raise ValueError("items is not a list")
    return items


def _core(question: str) -> str:
    """The question without what does not change its meaning, to compare two of them."""
    return re.sub(r"[\W_]|請問|嗎|呢", "", question).casefold()


def _copied(fact, text: str) -> float:
    """How much of ``fact`` appears in ``text``, in order."""
    fact, text = re.sub(r"[\W_]", "", str(fact)), re.sub(r"[\W_]", "", text)
    blocks = SequenceMatcher(None, fact, text, autojunk=False).get_matching_blocks()
    return sum(block.size for block in blocks if block.size > 1) / len(fact) if fact else 0.


async def suggest_follow_ups(config, *, question: str, answer: str, material=(), asked=(),
                             locale: str = "zh-TW", complete=None, timeout: float = 15.) -> list[str]:
    """Up to three questions, each answerable from ``material`` when there is any.

    ``complete(config, messages, grammar, max_tokens)`` replaces the model call.
    """
    complete = complete or _complete
    body, end = QUESTION.get(locale, CHINESE_QUESTION)
    allowed = re.compile(body + re.escape(end))
    reference = "\n".join(filter(None, material))[:MATERIAL_CHARS]

    async def attempt() -> list[str]:
        raw = await complete(config, _messages(config, question, answer, reference, asked, locale),
                             _grammar(locale, reference), 640)
        seen, told, kept = {_core(q) for q in (question, *asked)}, [answer], []
        for item in _items(raw):
            candidate, fact = str(item["question"]).strip(), item.get("fact", "")
            if not allowed.fullmatch(candidate) or _core(candidate) in seen:
                continue
            # An answer the visitor just heard, or will hear from another question, is no reason to ask.
            if reference and (_copied(fact, reference) < COPIED
                              or any(_copied(fact, text) > SAME_FACT for text in told)):
                continue
            seen.add(_core(candidate))
            told.append(fact)
            kept.append(candidate)
        return kept[:SHOWN]

    try:
        return await asyncio.wait_for(attempt(), timeout=timeout)
    except Exception as exc:
        raise FollowUpError("延伸詢問產生失敗，已略過本次") from exc
