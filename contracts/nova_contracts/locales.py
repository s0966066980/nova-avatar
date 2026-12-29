# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The conversation languages (對話語系) every layer agrees on."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ConversationLocale:
    code: str
    speech: str  # the recognizer's language code
    voice_key: str  # the conversation setting naming this language's voice
    tts_field: str  # the same voice in a profile's ``tts`` section
    label: str  # shown to the administrator
    english_name: str  # used in prompts


DEFAULT_LOCALE = "zh-TW"
LOCALES = {item.code: item for item in (
    ConversationLocale("zh-TW", "zh", "voice_zh_tw", "ref_file", "台灣華語", "Traditional Chinese"),
    ConversationLocale("en-US", "en", "voice_en_us", "voice_en_us", "美式英語", "English"),
    ConversationLocale("ja-JP", "ja", "voice_ja_jp", "voice_ja_jp", "日語", "Japanese"),
    ConversationLocale("ko-KR", "ko", "voice_ko_kr", "voice_ko_kr", "韓語", "Korean"),
)}
VOICE_KEYS = tuple(item.voice_key for item in LOCALES.values())


def localized(locale: str, zh: str, en: str, ja: str, ko: str) -> str:
    """The text for ``locale``; Chinese for anything that is not a conversation language."""
    return {"en-US": en, "ja-JP": ja, "ko-KR": ko}.get(locale, zh)


def foreign_language(locale: str) -> str:
    """The English name of a conversation language other than Chinese, for prompts; else ''."""
    return LOCALES[locale].english_name if locale in LOCALES and locale != DEFAULT_LOCALE else ""


def answer_language_hint(locale: str) -> str:
    """The last words of a request in another language than Chinese; else ''.

    Written in that language: after Chinese reference material a small model
    otherwise answers in Chinese, or even in a third language.
    """
    return localized(
        locale, "", "[Session language: English. Answer in English, including every board title and item.]",
        "[会話の言語：日本語] 参考資料が中国語でも、話す文もボードの題名と内容も、すべて自然な日本語に訳して答えてください。",
        "[대화 언어: 한국어] 참고 자료가 중국어라도 말하는 문장과 보드의 제목, 내용을 모두 자연스러운 한국어로 옮겨 답하세요.")


__all__ = ["DEFAULT_LOCALE", "LOCALES", "VOICE_KEYS", "ConversationLocale", "answer_language_hint", "foreign_language", "localized"]
