#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Isolated MeloTTS subprocess worker reading JSON-lines on stdin and writing 16kHz float32 PCM."""
from __future__ import annotations

from collections import OrderedDict
import contextlib
import json
import math
import os
import queue
import re
import sys
import threading
from typing import Any

import numpy as np
from scipy.signal import resample_poly

TARGET_SAMPLE_RATE = 16000
DEFAULT_MAX_LOADED_LANGS = 4

_VOICE_TO_LANG_SPEAKER: dict[str, tuple[str, str]] = {
    "ZH": ("ZH", "ZH"),
    "EN-US": ("EN", "EN-US"),
    "EN-BR": ("EN", "EN-BR"),
    "EN-AU": ("EN", "EN-AU"),
    "EN-Default": ("EN", "EN-Default"),
    "JP": ("JP", "JP"),
    "KR": ("KR", "KR"),
}

_WARMUP_TEXT_BY_LANG: dict[str, str] = {
    "ZH": "你好。",
    "EN": "Hello.",
    "JP": "こんにちは。",
    "KR": "안녕하세요.",
}

_STRONG_SPLIT_RE = re.compile(r"([。！？!?\n]+)")
_MINOR_SPLIT_RE = re.compile(r"([；;：:，,、]+)")
_HAS_SPEAKABLE_RE = re.compile(r"[^\W_]", re.UNICODE)
_LATIN_TOKEN_RE = re.compile(r"[A-Za-z]+(?:[-'][A-Za-z]+)*")
_HAS_ASCII_LETTER_RE = re.compile(r"[A-Za-z]")

_JP_EN_OVERRIDES: dict[str, str] = {
    "wi-fi": "ワイファイ",
    "wifi": "ワイファイ",
    "ok": "オーケー",
    "okay": "オーケー",
    "e-mail": "イーメール",
    "email": "イーメール",
    "iphone": "アイフォーン",
    "ipad": "アイパッド",
    "youtube": "ユーチューブ",
    "chatgpt": "チャットジーピーティー",
    "openai": "オープンエーアイ",
    "github": "ギットハブ",
    "webrtc": "ウェブアールティーシー",
    "melotts": "メロティーティーエス",
    "edgetts": "エッジティーティーエス",
}

_KR_EN_OVERRIDES: dict[str, str] = {
    "wi-fi": "와이파이",
    "wifi": "와이파이",
    "ok": "오케이",
    "okay": "오케이",
    "e-mail": "이메일",
    "email": "이메일",
    "iphone": "아이폰",
    "ipad": "아이패드",
    "youtube": "유튜브",
    "chatgpt": "챗지피티",
    "openai": "오픈에이아이",
    "github": "깃허브",
    "webrtc": "웹알티씨",
    "melotts": "멜로티티에스",
    "edgetts": "엣지티티에스",
}

_JP_LETTER_NAMES: dict[str, str] = {
    "A": "エー", "B": "ビー", "C": "シー", "D": "ディー", "E": "イー",
    "F": "エフ", "G": "ジー", "H": "エイチ", "I": "アイ", "J": "ジェー",
    "K": "ケー", "L": "エル", "M": "エム", "N": "エヌ", "O": "オー",
    "P": "ピー", "Q": "キュー", "R": "アール", "S": "エス", "T": "ティー",
    "U": "ユー", "V": "ブイ", "W": "ダブリュー", "X": "エックス", "Y": "ワイ",
    "Z": "ゼット",
}

_KR_LETTER_NAMES: dict[str, str] = {
    "A": "에이", "B": "비", "C": "씨", "D": "디", "E": "이",
    "F": "에프", "G": "지", "H": "에이치", "I": "아이", "J": "제이",
    "K": "케이", "L": "엘", "M": "엠", "N": "엔", "O": "오",
    "P": "피", "Q": "큐", "R": "알", "S": "에스", "T": "티",
    "U": "유", "V": "브이", "W": "더블유", "X": "엑스", "Y": "와이",
    "Z": "지",
}

_EXPLICIT_ACRONYMS = frozenset(
    {"API", "URL", "FAQ", "VIP", "AI", "UI", "UX", "ID", "IP", "OS", "IOS", "GUI", "CLI"}
)
_COMMON_SHORT_WORDS = frozenset(
    {
        "THE", "AND", "FOR", "YOU", "ARE", "NOT", "YES", "ONE", "TWO", "NEW",
        "ALL", "CAN", "HOW", "NOW", "OUT", "USE", "DAY", "GET", "HAS", "HAD",
        "HER", "HIS", "ITS", "MAY", "OLD", "OUR", "OWN", "SAY", "SHE", "TOO",
        "WAY", "WHO", "WHY", "BIG", "TOP", "APP", "WEB", "NET", "PRO", "MAX",
        "MIN", "END", "HOT", "RUN", "SET", "TRY", "WIN",
    }
)

_ARPABET_VOWELS = frozenset(
    {"AA", "AE", "AH", "AO", "AW", "AY", "EH", "ER", "EY", "IH", "IY", "OW", "OY", "UH", "UW"}
)

_JP_VOWEL_MAP: dict[str, tuple[str, str]] = {
    "AA": ("a", ""),
    "AE": ("a", ""),
    "AH": ("a", ""),
    "AO": ("o", ""),
    "AW": ("a", "ウ"),
    "AY": ("a", "イ"),
    "EH": ("e", ""),
    "ER": ("a", "ー"),
    "EY": ("e", "イ"),
    "IH": ("i", ""),
    "IY": ("i", "ー"),
    "OW": ("o", "ー"),
    "OY": ("o", "イ"),
    "UH": ("u", ""),
    "UW": ("u", "ー"),
}

_JP_CV_TABLE: dict[str | None, dict[str, str]] = {
    None: {"a": "ア", "i": "イ", "u": "ウ", "e": "エ", "o": "オ"},
    "K": {"a": "カ", "i": "キ", "u": "ク", "e": "ケ", "o": "コ"},
    "G": {"a": "ガ", "i": "ギ", "u": "グ", "e": "ゲ", "o": "ゴ"},
    "S": {"a": "サ", "i": "シ", "u": "ス", "e": "セ", "o": "ソ"},
    "Z": {"a": "ザ", "i": "ジ", "u": "ズ", "e": "ゼ", "o": "ゾ"},
    "SH": {"a": "シャ", "i": "シ", "u": "シュ", "e": "シェ", "o": "ショ"},
    "ZH": {"a": "ジャ", "i": "ジ", "u": "ジュ", "e": "ジェ", "o": "ジョ"},
    "CH": {"a": "チャ", "i": "チ", "u": "チュ", "e": "チェ", "o": "チョ"},
    "JH": {"a": "ジャ", "i": "ジ", "u": "ジュ", "e": "ジェ", "o": "ジョ"},
    "T": {"a": "タ", "i": "ティ", "u": "ツ", "e": "テ", "o": "ト"},
    "D": {"a": "ダ", "i": "ディ", "u": "ズ", "e": "デ", "o": "ド"},
    "TH": {"a": "サ", "i": "シ", "u": "ス", "e": "セ", "o": "ソ"},
    "DH": {"a": "ザ", "i": "ジ", "u": "ズ", "e": "ゼ", "o": "ゾ"},
    "N": {"a": "ナ", "i": "ニ", "u": "ヌ", "e": "ネ", "o": "ノ"},
    "P": {"a": "パ", "i": "ピ", "u": "プ", "e": "ペ", "o": "ポ"},
    "B": {"a": "バ", "i": "ビ", "u": "ブ", "e": "ベ", "o": "ボ"},
    "V": {"a": "バ", "i": "ビ", "u": "ブ", "e": "ベ", "o": "ボ"},
    "F": {"a": "ファ", "i": "フィ", "u": "フ", "e": "フェ", "o": "フォ"},
    "M": {"a": "マ", "i": "ミ", "u": "ム", "e": "メ", "o": "モ"},
    "Y": {"a": "ヤ", "i": "イ", "u": "ユ", "e": "エ", "o": "ヨ"},
    "R": {"a": "ラ", "i": "リ", "u": "ル", "e": "レ", "o": "ロ"},
    "L": {"a": "ラ", "i": "リ", "u": "ル", "e": "レ", "o": "ロ"},
    "W": {"a": "ワ", "i": "ウィ", "u": "ウ", "e": "ウェ", "o": "ウォ"},
    "HH": {"a": "ハ", "i": "ヒ", "u": "フ", "e": "ヘ", "o": "ホ"},
}

_JP_CODA_MAP: dict[str, str] = {
    "N": "ン",
    "NG": "ン",
    "M": "ム",
    "K": "ク",
    "G": "グ",
    "T": "ト",
    "D": "ド",
    "P": "プ",
    "B": "ブ",
    "V": "ブ",
    "F": "フ",
    "S": "ス",
    "Z": "ズ",
    "TH": "ス",
    "DH": "ズ",
    "SH": "シュ",
    "ZH": "ジュ",
    "CH": "チ",
    "JH": "ジ",
    "L": "ル",
    "Y": "イ",
    "W": "ウ",
    "HH": "",
}

_KR_CHO_INDEX: dict[str | None, int] = {
    None: 11,  # ㅇ
    "G": 0,    # ㄱ
    "N": 2,    # ㄴ
    "D": 3,    # ㄷ
    "DH": 3,   # ㄷ
    "R": 5,    # ㄹ
    "L": 5,    # ㄹ
    "M": 6,    # ㅁ
    "B": 7,    # ㅂ
    "V": 7,    # ㅂ
    "S": 9,    # ㅅ
    "TH": 9,   # ㅅ
    "SH": 9,   # ㅅ
    "NG": 11,  # ㅇ
    "JH": 12,  # ㅈ
    "Z": 12,   # ㅈ
    "ZH": 12,  # ㅈ
    "CH": 14,  # ㅊ
    "K": 15,   # ㅋ
    "T": 16,   # ㅌ
    "P": 17,   # ㅍ
    "F": 17,   # ㅍ
    "HH": 18,  # ㅎ
}

_KR_JONG_INDEX: dict[str, int] = {
    "N": 4,    # ㄴ
    "L": 8,    # ㄹ
    "M": 16,   # ㅁ
    "NG": 21,  # ㅇ
}

_KR_VOWEL_JUNG: dict[str, tuple[int, str]] = {
    "AA": (0, ""),   # ㅏ
    "AE": (1, ""),   # ㅐ
    "AH": (4, ""),   # ㅓ
    "AO": (8, ""),   # ㅗ
    "AW": (0, "우"), # ㅏ + 우
    "AY": (0, "이"), # ㅏ + 이
    "EH": (5, ""),   # ㅔ
    "ER": (4, ""),   # ㅓ
    "EY": (5, "이"), # ㅔ + 이
    "IH": (20, ""),  # ㅣ
    "IY": (20, ""),  # ㅣ
    "OW": (8, ""),   # ㅗ
    "OY": (8, "이"), # ㅗ + 이
    "UH": (13, ""),  # ㅜ
    "UW": (13, ""),  # ㅜ
}

_KR_W_JUNG: dict[str, tuple[int, str]] = {
    "AA": (9, ""),    # ㅘ
    "AE": (10, ""),   # ㅙ
    "AH": (14, ""),   # ㅝ
    "AO": (8, ""),    # ㅗ
    "AW": (9, "우"),
    "AY": (9, "이"),
    "EH": (15, ""),   # ㅞ
    "ER": (14, ""),   # ㅝ
    "EY": (15, "이"),
    "IH": (16, ""),   # ㅟ
    "IY": (16, ""),   # ㅟ
    "OW": (8, ""),
    "UH": (13, ""),
    "UW": (13, ""),
}

_KR_Y_JUNG: dict[str, int] = {
    "AA": 2,   # ㅑ
    "AE": 3,   # ㅒ
    "AH": 6,   # ㅕ
    "AO": 12,  # ㅛ
    "EH": 7,   # ㅖ
    "ER": 6,   # ㅕ
    "EY": 7,   # ㅖ
    "IH": 20,  # ㅣ
    "IY": 20,  # ㅣ
    "OW": 12,  # ㅛ
    "UH": 17,  # ㅠ
    "UW": 17,  # ㅠ
}

_KR_SH_JUNG: dict[str, int] = {
    "AA": 2,   # 샤
    "AE": 3,   # 섀
    "AH": 6,   # 셔
    "AO": 12,  # 쇼
    "EH": 5,   # 셰/세 -> 셰(7) or ㅔ(5)
    "ER": 6,   # 셔
    "EY": 7,   # 셰
    "IH": 20,  # 시
    "IY": 20,  # 시
    "OW": 12,  # 쇼
    "UH": 17,  # 슈
    "UW": 17,  # 슈
}

_KR_EPENTHETIC: dict[str, tuple[int, int]] = {
    "G": (0, 18),   # 그
    "K": (15, 18),  # 크
    "D": (3, 18),   # 드
    "T": (16, 18),  # 트
    "B": (7, 18),   # 브
    "V": (7, 18),   # 브
    "P": (17, 18),  # 프
    "F": (17, 18),  # 프
    "S": (9, 18),   # 스
    "Z": (12, 18),  # 즈
    "TH": (9, 18),  # 스
    "DH": (3, 18),  # 드
    "SH": (9, 16),  # 쉬
    "ZH": (12, 16), # 쥐
    "CH": (14, 20), # 치
    "JH": (12, 20), # 지
    "R": (5, 18),   # 르
    "L": (5, 18),   # 르
    "M": (6, 18),   # 므
    "N": (2, 18),   # 느
    "NG": (11, 21), # 잉 -> unused since NG uses jong
    "HH": (18, 18), # 흐
}


def _strip_stress(phones: list[str]) -> list[str]:
    return [p.rstrip("012") for p in phones if p and p.strip()]


def _compose_hangul(cho: int, jung: int, jong: int = 0) -> str:
    return chr(0xAC00 + (cho * 21 + jung) * 28 + jong)


def _arpabet_to_katakana(phonemes: list[str]) -> str:
    phones = _strip_stress(phonemes)
    out: list[str] = []
    idx = 0
    prev_was_vowel = False
    while idx < len(phones):
        tok = phones[idx]
        if tok in _ARPABET_VOWELS:
            v_key, tail = _JP_VOWEL_MAP[tok]
            out.append(_JP_CV_TABLE[None][v_key])
            if tail:
                out.append(tail)
            prev_was_vowel = True
            idx += 1
            continue

        next_tok = phones[idx + 1] if idx + 1 < len(phones) else None
        if next_tok in _ARPABET_VOWELS:
            v_key, tail = _JP_VOWEL_MAP[next_tok]
            row = _JP_CV_TABLE.get(tok, _JP_CV_TABLE[None])
            out.append(row.get(v_key, _JP_CV_TABLE[None][v_key]))
            if tail:
                out.append(tail)
            prev_was_vowel = True
            idx += 2
            continue

        if tok == "R":
            out.append("ー" if prev_was_vowel else "ル")
        elif tok == "M" and next_tok in {"B", "P"}:
            out.append("ン")
        else:
            coda = _JP_CODA_MAP.get(tok, "")
            if coda:
                out.append(coda)
        prev_was_vowel = False
        idx += 1
    return "".join(out)


def _arpabet_to_hangul(phonemes: list[str]) -> str:
    phones = _strip_stress(phonemes)
    syllables: list[tuple[int, int, int] | str] = []
    idx = 0
    prev_was_vowel = False

    while idx < len(phones):
        tok = phones[idx]
        if tok in _ARPABET_VOWELS:
            jung, tail = _KR_VOWEL_JUNG[tok]
            syllables.append((11, jung, 0))
            if tail:
                syllables.append(tail)
            prev_was_vowel = True
            idx += 1
            continue

        next_tok = phones[idx + 1] if idx + 1 < len(phones) else None
        if next_tok in _ARPABET_VOWELS:
            if tok == "W":
                jung, tail = _KR_W_JUNG[next_tok]
                syllables.append((11, jung, 0))
            elif tok == "Y":
                jung = _KR_Y_JUNG[next_tok]
                tail = "이" if next_tok in {"AY", "OY", "EY"} else ""
                syllables.append((11, jung, 0))
            elif tok == "SH":
                jung = _KR_SH_JUNG[next_tok]
                tail = "이" if next_tok in {"AY", "OY", "EY"} else ""
                syllables.append((9, jung, 0))
            else:
                cho = _KR_CHO_INDEX.get(tok, 11)
                jung, tail = _KR_VOWEL_JUNG[next_tok]
                syllables.append((cho, jung, 0))
            if tail:
                syllables.append(tail)
            prev_was_vowel = True
            idx += 2
            continue

        if tok == "R" and prev_was_vowel:
            prev_was_vowel = False
            idx += 1
            continue
        if tok in _KR_JONG_INDEX and syllables and isinstance(syllables[-1], tuple) and syllables[-1][2] == 0:
            cho, jung, _ = syllables[-1]
            syllables[-1] = (cho, jung, _KR_JONG_INDEX[tok])
            prev_was_vowel = False
            idx += 1
            continue
        if tok in _KR_EPENTHETIC:
            cho, jung = _KR_EPENTHETIC[tok]
            syllables.append((cho, jung, 0))
        prev_was_vowel = False
        idx += 1

    rendered: list[str] = []
    for item in syllables:
        if isinstance(item, tuple):
            rendered.append(_compose_hangul(*item))
        else:
            rendered.append(item)
    return "".join(rendered)


def _is_acronym(token: str) -> bool:
    letters = re.sub(r"[^A-Za-z]", "", token)
    if not letters:
        return False
    if len(letters) == 1:
        return True
    upper = letters.upper()
    if token.isupper() and upper in _EXPLICIT_ACRONYMS:
        return True
    if token.isupper() and 2 <= len(letters) <= 5 and not any(v in upper for v in "AEIOUY"):
        return True
    if token.isupper() and 2 <= len(letters) <= 3 and upper not in _COMMON_SHORT_WORDS:
        return True
    return False


def transliterate_embedded_english(lang: str, text: str, g2p_fn=None) -> str:
    """Transliterate embedded ASCII English tokens to Katakana (JP) or Hangul (KR)."""
    if lang not in {"JP", "KR"} or not text or not _HAS_ASCII_LETTER_RE.search(text):
        return text

    overrides = _JP_EN_OVERRIDES if lang == "JP" else _KR_EN_OVERRIDES
    letter_names = _JP_LETTER_NAMES if lang == "JP" else _KR_LETTER_NAMES
    converter = _arpabet_to_katakana if lang == "JP" else _arpabet_to_hangul

    def _convert_word(word: str) -> str:
        lower = word.lower()
        if lower in overrides:
            return overrides[lower]
        if "-" in word:
            parts = [_convert_word(part) for part in word.split("-") if part]
            return "".join(parts)
        letters = re.sub(r"[^A-Za-z]", "", word)
        if not letters:
            return ""
        if _is_acronym(word):
            return "".join(letter_names.get(ch.upper(), "") for ch in letters)
        if g2p_fn is not None:
            try:
                raw_phones = [p for p in g2p_fn(word) if p and p.strip()]
                if raw_phones:
                    mapped = converter(raw_phones)
                    if mapped:
                        return mapped
            except Exception:
                pass
        return "".join(letter_names.get(ch.upper(), "") for ch in letters)

    return _LATIN_TOKEN_RE.sub(lambda match: _convert_word(match.group(0)), text)


def _resolve_device() -> str:
    raw = os.environ.get("NOVA_MELOTTS_DEVICE", "auto").strip() or "auto"
    if raw.lower() == "auto":
        try:
            import torch

            return "cuda:0" if torch.cuda.is_available() else "cpu"
        except Exception:
            return "cpu"
    return raw


def _resolve_max_loaded_langs() -> int:
    raw = os.environ.get("NOVA_MELOTTS_MAX_LANGS", str(DEFAULT_MAX_LOADED_LANGS)).strip()
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return DEFAULT_MAX_LOADED_LANGS


def _configure_nltk() -> None:
    try:
        import nltk
    except Exception:
        return
    for pkg, res in (
        ("averaged_perceptron_tagger_eng", "taggers/averaged_perceptron_tagger_eng"),
        ("averaged_perceptron_tagger", "taggers/averaged_perceptron_tagger"),
        ("cmudict", "corpora/cmudict"),
    ):
        try:
            nltk.data.find(res)
        except LookupError:
            with contextlib.redirect_stdout(sys.stderr):
                try:
                    nltk.download(pkg, quiet=True)
                except Exception:
                    pass


def _split_keeping_delimiter(pattern: re.Pattern[str], text: str) -> list[str]:
    parts = pattern.split(text)
    pieces: list[str] = []
    idx = 0
    while idx < len(parts):
        head = parts[idx]
        delim = parts[idx + 1] if idx + 1 < len(parts) else ""
        combined = f"{head}{delim}".strip()
        if combined:
            pieces.append(combined)
        idx += 2
    return pieces


class _MeloEnginePool:
    def __init__(self, device: str = "cpu", max_loaded_langs: int = DEFAULT_MAX_LOADED_LANGS) -> None:
        self._device = device
        self._max_loaded_langs = max(1, int(max_loaded_langs))
        self._models: OrderedDict[str, Any] = OrderedDict()
        self._warmed_langs: set[str] = set()
        self._t2s = None
        self._g2p_en = None

    def _get_g2p_en(self):
        if self._g2p_en is None:
            try:
                from g2p_en import G2p

                with contextlib.redirect_stdout(sys.stderr):
                    self._g2p_en = G2p()
            except Exception:
                self._g2p_en = False
        return self._g2p_en if self._g2p_en else None

    def _evict_if_needed(self) -> None:
        while len(self._models) > self._max_loaded_langs:
            evicted_lang, model = self._models.popitem(last=False)
            self._warmed_langs.discard(evicted_lang)
            del model
            if self._device.startswith("cuda"):
                try:
                    import torch

                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass

    def _get_model(self, lang: str):
        model = self._models.get(lang)
        if model is not None:
            self._models.move_to_end(lang)
            return model
        from melo.api import TTS

        with contextlib.redirect_stdout(sys.stderr):
            model = TTS(language=lang, device=self._device)
        self._models[lang] = model
        self._models.move_to_end(lang)
        self._evict_if_needed()
        return model

    def _normalize_text(self, lang: str, text: str) -> str:
        if lang in ("JP", "KR"):
            return transliterate_embedded_english(lang, text, g2p_fn=self._get_g2p_en())
        if lang != "ZH":
            return text
        if self._t2s is None:
            try:
                from opencc import OpenCC  # type: ignore

                self._t2s = OpenCC("t2s")
            except Exception:
                self._t2s = False
        if self._t2s:
            return self._t2s.convert(text)
        return text

    def split_clauses(self, lang: str, text: str) -> list[str]:
        normalized = self._normalize_text(lang, str(text or "")).strip()
        if not normalized:
            return []
        max_len = 90 if lang == "EN" else 28
        min_len = 24 if lang == "EN" else 8

        raw_sentences = _split_keeping_delimiter(_STRONG_SPLIT_RE, normalized) or [normalized]
        candidates: list[str] = []
        for sentence in raw_sentences:
            if len(sentence) <= max_len:
                candidates.append(sentence)
                continue
            minor_parts = _split_keeping_delimiter(_MINOR_SPLIT_RE, sentence)
            if len(minor_parts) <= 1:
                candidates.append(sentence)
                continue
            buf = ""
            sentence_clauses: list[str] = []
            for part in minor_parts:
                buf = f"{buf} {part}".strip() if (lang == "EN" and buf) else f"{buf}{part}"
                if len(buf) >= min_len:
                    sentence_clauses.append(buf)
                    buf = ""
            if buf:
                if sentence_clauses:
                    sep = " " if lang == "EN" else ""
                    sentence_clauses[-1] = f"{sentence_clauses[-1]}{sep}{buf}"
                else:
                    sentence_clauses.append(buf)
            candidates.extend(sentence_clauses)

        clauses: list[str] = []
        for candidate in candidates:
            cleaned = candidate.strip()
            if cleaned and _HAS_SPEAKABLE_RE.search(cleaned):
                clauses.append(cleaned)
        return clauses

    def _resolve_speaker_id(self, model: Any, speaker: str) -> Any:
        speaker_ids = dict(model.hps.data.spk2id)
        speaker_id = speaker_ids.get(speaker)
        if speaker_id is None:
            speaker_id = next(iter(speaker_ids.values()))
        return speaker_id

    def synthesize_clause(
        self, lang: str, speaker: str, clause_text: str, speed: float, *, normalize: bool = True
    ) -> np.ndarray:
        model = self._get_model(lang)
        speaker_id = self._resolve_speaker_id(model, speaker)
        norm_text = self._normalize_text(lang, clause_text) if normalize else clause_text
        with contextlib.redirect_stdout(sys.stderr):
            audio = model.tts_to_file(
                norm_text,
                speaker_id,
                output_path=None,
                speed=max(0.5, min(2.0, float(speed))),
                quiet=True,
            )
        arr = np.asarray(audio, dtype=np.float32).reshape(-1)
        src_sr = int(getattr(model.hps.data, "sampling_rate", 44100))
        if src_sr != TARGET_SAMPLE_RATE and arr.size > 0:
            divisor = math.gcd(src_sr, TARGET_SAMPLE_RATE)
            arr = resample_poly(arr, TARGET_SAMPLE_RATE // divisor, src_sr // divisor).astype(np.float32)
        return np.clip(arr, -1.0, 1.0)

    def synthesize(self, text: str, voice: str, speed: float) -> np.ndarray:
        lang, speaker = _VOICE_TO_LANG_SPEAKER.get(voice, ("ZH", "ZH"))
        return self.synthesize_clause(lang, speaker, text, speed)

    def prewarm(self, voice: str, text: str | None = None) -> bool:
        """Load the language model and run a short warmup inference; return True if already warm."""
        lang, speaker = _VOICE_TO_LANG_SPEAKER.get(voice, ("ZH", "ZH"))
        if lang in self._warmed_langs and lang in self._models:
            self._models.move_to_end(lang)
            return True
        self._get_model(lang)
        warmup_text = str(text or "").strip() or _WARMUP_TEXT_BY_LANG.get(lang, "你好。")
        self.synthesize_clause(lang, speaker, warmup_text, 1.0)
        self._warmed_langs.add(lang)
        return False


def main() -> int:
    _configure_nltk()
    try:
        import torch

        threads = int(os.environ.get("OMP_NUM_THREADS") or 4)
        if threads > 0:
            torch.set_num_threads(threads)
    except Exception:
        pass
    device = _resolve_device()
    max_langs = _resolve_max_loaded_langs()
    pool = _MeloEnginePool(device=device, max_loaded_langs=max_langs)
    print(f"[melotts_worker] device={device} lru_max={max_langs}", file=sys.stderr, flush=True)
    out_buf = sys.stdout.buffer

    def _send(header: dict[str, Any], payload: bytes = b"") -> None:
        line = (json.dumps(header, ensure_ascii=False) + "\n").encode("utf-8")
        out_buf.write(line)
        if payload:
            out_buf.write(payload)
        out_buf.flush()

    req_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()
    cancel_lock = threading.Lock()
    cancelled_ids: set[str] = set()

    def _is_cancelled(req_id: str) -> bool:
        if not req_id:
            return False
        with cancel_lock:
            return req_id in cancelled_ids

    def _clear_cancelled(req_id: str) -> None:
        if not req_id:
            return
        with cancel_lock:
            cancelled_ids.discard(req_id)

    def _stdin_reader() -> None:
        try:
            for raw_line in sys.stdin:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except Exception as exc:
                    req_queue.put({"_invalid_json": str(exc)})
                    continue
                if not isinstance(req, dict):
                    req_queue.put({"_invalid_json": "request must be a JSON object"})
                    continue
                if str(req.get("cmd") or "") == "cancel":
                    req_id = str(req.get("req_id") or "").strip()
                    if req_id:
                        with cancel_lock:
                            cancelled_ids.add(req_id)
                    continue
                req_queue.put(req)
        finally:
            req_queue.put(None)

    threading.Thread(target=_stdin_reader, name="melotts-stdin", daemon=True).start()

    while True:
        req = req_queue.get()
        if req is None:
            break
        if "_invalid_json" in req:
            _send({"ok": False, "error": f"invalid json: {req['_invalid_json']}"})
            continue
        cmd = str(req.get("cmd") or "synthesize")
        if cmd == "shutdown":
            _send({"ok": True})
            return 0
        if cmd == "ping":
            _send({"ok": True, "device": device})
            continue
        voice = str(req.get("voice") or "ZH").strip()
        if cmd == "prewarm":
            try:
                cached = pool.prewarm(voice, req.get("text"))
                _send({"ok": True, "cached": cached, "device": device})
            except Exception as exc:
                _send({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            continue

        text = str(req.get("text") or "").strip()
        speed = float(req.get("speed") or 1.0)
        if cmd == "synthesize_stream":
            req_id = str(req.get("req_id") or "").strip()
            if not text:
                _clear_cancelled(req_id)
                _send({"ok": True, "type": "done", "req_id": req_id, "cancelled": False})
                continue
            try:
                lang, speaker = _VOICE_TO_LANG_SPEAKER.get(voice, ("ZH", "ZH"))
                clauses = pool.split_clauses(lang, text)
                if not clauses:
                    _clear_cancelled(req_id)
                    _send({"ok": True, "type": "done", "req_id": req_id, "cancelled": False})
                    continue
                was_cancelled = False
                for clause in clauses:
                    if _is_cancelled(req_id):
                        was_cancelled = True
                        break
                    pcm = pool.synthesize_clause(lang, speaker, clause, speed, normalize=False)
                    if _is_cancelled(req_id):
                        was_cancelled = True
                        break
                    if pcm.size > 0:
                        raw_pcm = pcm.astype("<f4", copy=False).tobytes()
                        _send(
                            {
                                "ok": True,
                                "type": "chunk",
                                "req_id": req_id,
                                "sample_rate": TARGET_SAMPLE_RATE,
                                "num_samples": int(pcm.size),
                            },
                            raw_pcm,
                        )
                _clear_cancelled(req_id)
                _send({"ok": True, "type": "done", "req_id": req_id, "cancelled": was_cancelled})
            except Exception as exc:
                _clear_cancelled(req_id)
                _send({"ok": False, "req_id": req_id, "error": f"{type(exc).__name__}: {exc}"})
            continue

        if not text:
            _send({"ok": True, "sample_rate": TARGET_SAMPLE_RATE, "num_samples": 0})
            continue
        try:
            pcm = pool.synthesize(text, voice, speed)
            raw_pcm = pcm.astype("<f4", copy=False).tobytes()
            _send({"ok": True, "sample_rate": TARGET_SAMPLE_RATE, "num_samples": int(pcm.size)}, raw_pcm)
        except Exception as exc:
            _send({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
