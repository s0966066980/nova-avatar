# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Model-independent wire format. Editable Rules own mode and content policy."""

import re

from nova_contracts.locales import DEFAULT_LOCALE, localized


def guard_board_summary(text: str, *, locale: str = DEFAULT_LOCALE) -> str:
    """Reject spoken enumeration without classifying the user's question.

    This only runs after the model has chosen BOARD. One complete sentence is
    enough to check ordinal/step lists before they reach TTS or conversation
    history, without waiting for the board JSON.
    """
    sequence = re.search(
        r"(?:首先|先).*(?:其次|接著|然後|再).*(?:最後|最終)"
        r"|\bfirst\b.*\b(?:then|second)\b.*\b(?:finally|last)\b"
        r"|(?:まず|最初に).*(?:次に|続いて|その後).*(?:最後に|最終的に)"
        r"|(?:먼저|우선).*(?:다음|그런 다음|이어서).*(?:마지막|끝으로)",
        text, re.IGNORECASE,
    )
    ordinal_count = len(re.findall(r"第[一二三四五六七八九十\d]+(?:個|項|點|步)", text))
    named_list = re.search(
        r"[二三四五六七八九十兩\d]+(?:個|大)?(?:關鍵|核心)?(?:步驟|階段|項目|重點)(?:是|為|包括|包含)"
        r"|\b(?:steps|stages|items)\s+(?:are|include)\b", text, re.IGNORECASE,
    )
    if sequence or named_list or ordinal_count >= 2:
        return localized(
            locale, "具體內容已整理在看板，請參考各項說明與必要的注意事項。",
            "The details are organized on the board; please refer to the displayed items.",
            "詳しい内容はボードにまとめましたので、各項目をご覧ください。",
            "자세한 내용은 보드에 정리했으니 각 항목을 참고해 주세요.")
    return text


_NO_BOARD_REQUEST = re.compile(
    r"(?:不要|不用|不必|不需要|無需|別)[^，。！？,.!?]{0,6}看板|\b(?:no|without|don't|do not)\b[^,.!?]{0,20}\bboard\b"
    r"|(?:ボード|看板)(?:は|を)?(?:不要|なし|使わ|いらない)|보드\s*(?:없이|말고|필요\s*없)",
    re.IGNORECASE)
_BOARD_DENIED = re.compile(
    r"(?:不|沒|無法|無需)[^，。！？]{0,6}看板|\b(?:no|not|without)\b[^.!?]{0,20}\bboard\b"
    r"|(?:ボード|看板)[^。！？]{0,8}(?:ない|ません|なし)|보드[^.!?]{0,8}(?:없|않|못)", re.IGNORECASE)
_BOARD_PROMISE = re.compile(
    r"(?:用|在|到|於|成|看|照|閱|考|查看)(?:下方|以下|這個|這份)?(?:的)?看板"
    r"|(?:如下|整理(?:給[您你]看?|一下)|以下(?:是)?(?:這)?(?:幾|[一二三四五六七八九十兩\d]+)個[^，。！？]{0,8})[。！]?$"
    r"|\b(?:on|see|check|using|to) the board\b"
    r"|(?:ボード|看板)(?:に|を|で)|보드(?:에|를|에서)", re.IGNORECASE)
_RECITED_STEPS = re.compile(r"首先.*(?:其次|接著|然後)|まず.*(?:次に|続いて)|먼저.*(?:다음|이어서)", re.DOTALL)


def simple_answer_needs_board(question: str, spoken: str) -> bool:
    """Whether a finished SIMPLE answer points at a missing board or recites a list.

    The model names its mode before it writes the answer, so it can choose SIMPLE
    and then announce a board. Only its own words are judged, never the topic.
    """
    if not spoken.strip() or _NO_BOARD_REQUEST.search(question) or _BOARD_DENIED.search(spoken):
        return False
    return bool(_BOARD_PROMISE.search(spoken.strip()) or _RECITED_STEPS.search(spoken)
                or guard_board_summary(spoken) != spoken)


# The first playable fragment waits for a complete sentence (ADR 0007), so a
# short opening sentence is what lets speech start early (issue 08). Board
# speech is exempt (user decision 2026-10-30): it follows the saved speech
# Rule, and BOARD-only prompts omit this block.
FIRST_SENTENCE_MAX_CHARS = 15
FIRST_SENTENCE_PROMPT = f"""【口語第一句】
[[SPEECH]] 必須以一句 {FIRST_SENTENCE_MAX_CHARS} 字以內、可單獨聽懂的完整短句開頭，直接說出結論，並以「。」「！」或「？」結束。
第一句不要用逗號接成長句；補充說明放在後面的句子。看板模式的口語摘要不受這條限制，依口語回答規則。
"""
# English counts words, as the first-fragment exception does (issue 08b).
FIRST_SENTENCE_MAX_WORDS = 12
FIRST_SENTENCE_PROMPT_EN = f"""[First spoken sentence]
[[SPEECH]] must open with one complete short sentence of at most {FIRST_SENTENCE_MAX_WORDS} words that makes sense on its own, states the conclusion directly, and ends with ".", "!" or "?".
Do not chain the first sentence into a long one with commas; put further detail in later sentences. The spoken summary in board mode is not bound by this rule; it follows the speech rules.
"""


def first_sentence_prompt(locale: str) -> str:
    """The first-sentence rule in the unit the session's language is counted in."""
    # Japanese sentences run longer than Chinese ones; Korean counts words, like English.
    return localized(locale, FIRST_SENTENCE_PROMPT, FIRST_SENTENCE_PROMPT_EN,
                     FIRST_SENTENCE_PROMPT.replace(f"{FIRST_SENTENCE_MAX_CHARS} 字", "25 字"), FIRST_SENTENCE_PROMPT_EN)

AUTO_BOARD_SCHEMA_PROMPT = """For BOARD, BOARD_JSON has this required schema in words:
the top level has title (string) and items (array).
Each object in items has title (string) and content (string).
Only title and items are permitted at the top level.
Every displayed item must be inside items and must use title and content.
Do not use JSON keys named steps, step, description, spoken_summary, or board_json.
Do not use Markdown fences or any alternate JSON shape."""

CHANNEL_SPLIT_PROMPT = """【口語與看板分工】
前面若要求避免列表、序號、特殊符號、控制字數，或話題複雜時先簡短總結，那些要求只約束 [[SPEECH]] 口語。
角色與限制 Prompt 決定身份、能力與回答範圍；可編輯的看板啟用規則決定模式。
固定格式只決定傳輸結構，不覆蓋你設定的看板啟用條件。
搭配看板時，口語只說主要結論與必要前提，不逐項列舉、朗讀或複製看板細節。
BOARD 的口語只用一句整體結論，以完整句號結束；展開說明全部放看板。
看板模式的口語也不能把項目標題串成一句清單；不要念出每個步驟名稱或比較點。
正確口語範例：「先確保系統能安全穩定運作，具體檢查項目已整理在看板。」
錯誤口語範例：「三個步驟是檢查環境、設定服務、測試功能。」
看板項目的標題與具體說明只放在 [[BOARD_JSON]]；只有 [[SPEECH]] 會被朗讀。
口語不要用「首先、其次、最後」等方式把步驟念完，也不要逐一解說所有比較對象。
看板項目數嚴格依使用者要求與上限；要求三項就只產生三項，不另外增加提醒、總結或第四項。
"""

AUTO_MODE_PROMPT = """【固定回覆格式】
先依「看板啟用規則」判斷問題是否需要看板：符合啟用規則就選 BOARD，否則選 SIMPLE。
選擇一次模式後，整輪不得改變模式。
BOARD 的完整格式：
[[MODE:BOARD]]
[[SPEECH]]
一句有實質結論的口語摘要。
[[BOARD_JSON]]
{"title":"主題","items":[{"title":"項目標題","content":"具體內容"}]}
[[END]]

SIMPLE 的完整格式（結束後不可再輸出看板）：
[[MODE:SIMPLE]]
[[SPEECH]]
自然、簡短的回答。
[[END]]

以上是格式示例，請用本輪實際答案替換內容。
第一行只能是選定的模式標記；先口語，再看板，最後必須輸出 [[END]]。
不可先標 SIMPLE 再附加看板，不加前言、Markdown、其他函式或解說格式的文字。
看板資料格式不是回答內容；標記與 JSON 是傳輸資料，不是工具呼叫。
不可把思考、工具標記、JSON 或格式說明放入口語。
""" + AUTO_BOARD_SCHEMA_PROMPT


# What the grammar below lets speech, board speech and board strings contain.
_TEXT_CLASSES = (r"[^\n\r\[\]{}<>`#*|]", r"[^\n\r\[\]{}<>`#*|:：、。！？.!?]", r'[^"\\\x00-\x1f\[\]{}]')
_HAN = r"\u3400-\u9fff"
_KANA = r"\u3041-\u3096\u30a1-\u30fa\u30fc"
# Accented Latin, Cyrillic, Arabic, Indic, Thai and so on, without × and ÷.
_OTHER_SCRIPTS = r"\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u10ff\u1200-\u1fff\ua000-\uabff"
# Common characters and punctuation of Chinese that modern Japanese does not use.
_CHINESE_ONLY = (
    "，；“”您你們嗎呢吧啊這哪沒麼啟將會對從實應點圖檔顯裝說為與讓兩來發號當處單傳轉變關讀寫國學體數據權證"
    "这们吗么启对从实应图档显说还为让两发处单传转变关读权证创备动务统环级码请运过进时间开门问题现场业产电构"
)
_COMMAND = r'[^"\\\x00-\x1f\[\]{}\x7f-\U0010ffff]{1,80}'  # an item may be only a command or an address
_JAPANESE_HAN_RUN = 10  # Han characters without kana in between; longer is Chinese


def _japanese(name: str, most: str = "") -> str:
    return f"gap-{name} ([{_KANA}] gap-{name}){{1,{most}}}"


# Well above what the prompt asks for: a stop for a runaway, not a layout rule.
BOARD_TEXT_MAX_CHARS = 160


def auto_reply_grammar(system_prompt: str, *, max_items: int, board_only: bool = False,
                       locale: str = DEFAULT_LOCALE) -> str | None:
    """Constrain AUTO syntax for llama.cpp.

    Providers without GBNF support still receive the identical system prompt.
    Grammar constrains structure, while the model follows Rules for meaning.
    Board strings exclude brackets: a forgotten closing quote would otherwise turn
    the rest of the envelope into item text up to the token limit.
    After Chinese reference material a small model otherwise answers a foreign
    visitor in Chinese or a third language, whatever the prompt says:
    English text has no Han characters, Korean text is limited to Hangul and Latin
    letters, and Japanese sentences must keep using kana. Speech opens in that script too: opened with a product
    name, it goes on to copy the reference text and gets stuck.
    """
    if AUTO_MODE_PROMPT not in system_prompt:
        return None
    count = max(1, min(12, int(max_items))) - 1
    # Endless item text would use up the token limit before the envelope closes.
    grammar = f'root ::= {"board" if board_only else "(simple | board)"}\n' + r'''simple ::= "[[MODE:SIMPLE]]\n[[SPEECH]]\n" speech "\n[[END]]"
board ::= "[[MODE:BOARD]]\n[[SPEECH]]\n" board-speech "\n[[BOARD_JSON]]\n" board-json "\n[[END]]"
speech ::= [^\n\r\[\]{}<>`#*|]+
board-speech ::= [^\n\r\[\]{}<>`#*|:：、。！？.!?]+ [。！？.!?]
board-json ::= "{" ws "\"title\":" ws json-string "," ws "\"items\":" ws "[" item ("," ws item){0,COUNT} "]" ws "}"
item ::= "{" ws "\"title\":" ws json-string "," ws "\"content\":" ws json-string ws "}"
json-string ::= "\"" json-char{1,LENGTH} "\""
json-char ::= [^"\\\x00-\x1f\[\]{}] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F]{4})
ws ::= [ \t\n]{0,2}
'''.replace('COUNT', str(count)).replace('LENGTH', str(BOARD_TEXT_MAX_CHARS))
    if locale == "en-US":
        for allowed in _TEXT_CLASSES:
            grammar = grammar.replace(allowed, f"{allowed[:-1]}{_KANA}{_HAN}\\uac00-\\ud7a3，；“”]")
    elif locale == "ko-KR":
        for allowed in _TEXT_CLASSES:
            grammar = grammar.replace(allowed, f"{allowed[:-1]}{_OTHER_SCRIPTS}{_KANA}{_HAN}，；“”]")
        for rule in ("\nspeech ::= ", "\nboard-speech ::= "):
            grammar = grammar.replace(rule, rule + r"[\uac00-\ud7a3] ")
        # A full stop ends a sentence only after Hangul, not inside "2.5D".
        grammar = grammar.replace("]+ [。！？.!?]", r"]* [\uac00-\ud7a3] [.!?]")
    elif locale == "ja-JP":
        speech, board_speech, json_char = _TEXT_CLASSES
        grammar = grammar.replace(f"speech ::= {speech}+", "speech ::= " + _japanese("s"), 1)
        grammar = grammar.replace(f"{board_speech}+ [。！？.!?]", _japanese("b") + " [。！？!?]")
        grammar = grammar.replace('ws json-string ws "}"', f'ws "\\"" ({_COMMAND} | {_japanese("j", "24")}) "\\"" ws "}}"')
        grammar = grammar.replace(json_char, f"{json_char[:-1]}{_OTHER_SCRIPTS}{_CHINESE_ONLY}\\uac00-\\ud7a3]")
        grammar += f"han ::= [^\\x00-\\u33ff\\ua000-\\U0010ffff{_CHINESE_ONLY}]\n"
        for name, allowed in zip("sbj", _TEXT_CLASSES):
            other = f"{allowed[:-1]}{_OTHER_SCRIPTS}，；“”\\uac00-\\ud7a3{_KANA}{_HAN}]*"
            if name == "j":  # board text is bounded, or it repeats one phrase up to the token limit
                other = other[:-1] + "{0,16}"
            grammar += f"gap-{name} ::= {other} (han {other}){{0,{_JAPANESE_HAN_RUN}}}\n"
        for rule in ("\nspeech ::= ", "\nboard-speech ::= "):
            grammar = grammar.replace(rule, rule + f"([{_KANA}] | han) ")
        # Titles may open with a name only when Japanese follows at once ("HBMとDDR").
        grammar = grammar.replace(rf'json-string ::= "\"" json-char{{1,{BOARD_TEXT_MAX_CHARS}}}',
                                  rf'json-string ::= "\"" ([A-Za-z0-9 ./+-]{{0,24}} [{_KANA}] | han) json-char{{0,{BOARD_TEXT_MAX_CHARS}}}')
    return grammar
