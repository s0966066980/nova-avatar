# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Shared bilingual lexicon builder and phonemizer helpers for Matcha-TTS."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

PAD_ID = 0
_ASCII_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_DIGIT_RE = re.compile(r"[0-9]+")
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_CJK_DUNHAO_RE = re.compile(r"(?<=[\u4e00-\u9fff])\s*、\s*(?=[\u4e00-\u9fff])")
_ASCII_OR_ZH_RE = re.compile(
    r"[A-Za-z]+(?:'[A-Za-z]+)?|[0-9]+|[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+|[,.;:!?，。；：！？—…]"
)
_LEXICON_MAX_LEN_CACHE: dict[tuple[int, int, str], int] = {}

# Synced with src/tts/engines/matcha.py so training and inference share identical wording.
_SIMPLIFIED_LEXICON_REPLACEMENTS: dict[str, str] = {
    "軟體": "软件",
    "硬體": "硬件",
    "記憶體": "内存",
    "網路": "网络",
    "伺服器": "服务器",
    "資料庫": "数据库",
    "滑鼠": "鼠标",
    "螢幕": "屏幕",
}

_PUNCTUATION_MAP = {
    "，": ",",
    "。": ".",
    "！": "!",
    "？": "?",
    "；": ";",
    "：": ":",
}

# Verified US-English IPA entries for single letters and Nova Avatar / Jetson
# domain terms whose phonemes all exist in dengcunqin/matcha_tts_zh_en_20251010/tokens.txt.
EXTRA_TECH_LEXICON: dict[str, tuple[str, ...]] = {
    "a": ("A",),
    "b": ("b", "ˈ", "i"),
    "c": ("s", "ˈ", "i"),
    "d": ("d", "ˈ", "i"),
    "e": ("ˈ", "i"),
    "f": ("ˈ", "ɛ", "f"),
    "g": ("ʤ", "ˈ", "i"),
    "h": ("ˈ", "A", "ʧ"),
    "i": ("ˈ", "I"),
    "j": ("ʤ", "ˈ", "A"),
    "k": ("k", "ˈ", "A"),
    "l": ("ˈ", "ɛ", "l"),
    "m": ("ˈ", "ɛ", "m"),
    "n": ("ˈ", "ɛ", "n"),
    "o": ("ˈ", "O"),
    "p": ("p", "ˈ", "i"),
    "q": ("k", "j", "ˈ", "u"),
    "r": ("ˈ", "ɑ", "ɹ"),
    "s": ("ˈ", "ɛ", "s"),
    "t": ("t", "ˈ", "i"),
    "u": ("j", "ˈ", "u"),
    "v": ("v", "ˈ", "i"),
    "w": ("d", "ˈ", "ʌ", "b", "ᵊ", "l", "j", "u"),
    "x": ("ˈ", "ɛ", "k", "s"),
    "y": ("w", "ˈ", "I"),
    "z": ("z", "ˈ", "i"),
    "ai": ("ˈ", "A", "ˌ", "I"),
    "api": ("ˈ", "A", "p", "ˈ", "i"),
    "asr": ("ˈ", "A", "ˈ", "ɛ", "s", "ˈ", "ɑ", "ɹ"),
    "tts": ("t", "ˈ", "i", "t", "ˈ", "i", "ˈ", "ɛ", "s"),
    "llm": ("ˈ", "ɛ", "l", "ˈ", "ɛ", "l", "ˈ", "ɛ", "m"),
    "cpu": ("s", "ˈ", "i", "p", "ˈ", "i", "j", "ˈ", "u"),
    "gpu": ("ʤ", "ˈ", "i", "p", "ˈ", "i", "j", "ˈ", "u"),
    "onnx": ("ˈ", "ɔ", "n", "ˌ", "ɛ", "k", "s"),
    "jetson": ("ʤ", "ˈ", "ɛ", "t", "s", "ə", "n"),
    "orin": ("ˈ", "ɔ", "ɹ", "ɪ", "n"),
    "musetalk": ("m", "j", "ˈ", "u", "z", "t", "ˈ", "ɔ", "k"),
    "matcha": ("m", "ˈ", "ɑ", "ʧ", "ə"),
    "whisper": ("w", "ˈ", "ɪ", "s", "p", "ɚ"),
    "webrtc": ("w", "ˈ", "ɛ", "b", "ˈ", "ɑ", "ɹ", "t", "ˈ", "i", "s", "ˈ", "i"),
    "rag": ("ɹ", "ˈ", "æ", "ɡ"),
    "gemma": ("ʤ", "ˈ", "ɛ", "m", "ə"),
    "nova": ("n", "ˈ", "O", "v", "ə"),
    "avatar": ("ˈ", "æ", "v", "ə", "t", "ˌ", "ɑ", "ɹ"),
    "fps": ("ˈ", "ɛ", "f", "p", "ˈ", "i", "ˈ", "ɛ", "s"),
    "vad": ("v", "ˈ", "æ", "d"),
}


def load_tokens(tokens_path: Path) -> dict[str, int]:
    """Load `token id` pairs from sherpa-onnx tokens.txt (1..2190)."""
    mapping: dict[str, int] = {}
    for line in tokens_path.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        tok, idx_str = line.rsplit(" ", 1)
        mapping[tok] = int(idx_str)
    return mapping


def _parse_lexicon_file(path: Path) -> Iterable[tuple[str, list[str]]]:
    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            parts = raw_line.strip().split()
            if len(parts) >= 2:
                yield parts[0], parts[1:]


def load_lexicon_dict(lexicon_path: Path) -> dict[str, list[str]]:
    entries: dict[str, list[str]] = {}
    for word, phons in _parse_lexicon_file(lexicon_path):
        entries.setdefault(word, phons)
    return entries


def build_merged_lexicon(
    zh_lexicon_path: Path,
    tokens_path: Path,
    *,
    en_lexicon_path: Path | None = None,
    out_path: Path | None = None,
) -> dict[str, list[str]]:
    """Merge Chinese pinyin lexicon, US-English IPA lexicon, and tech terms."""
    valid_tokens = set(load_tokens(tokens_path).keys())
    merged: dict[str, list[str]] = {}

    sources: list[Iterable[tuple[str, list[str]]]] = [_parse_lexicon_file(zh_lexicon_path)]
    if en_lexicon_path is not None and en_lexicon_path.is_file():
        sources.append(_parse_lexicon_file(en_lexicon_path))

    for source in sources:
        for word, phons in source:
            if word not in merged and all(p in valid_tokens for p in phons):
                merged[word] = list(phons)

    for word, phons in EXTRA_TECH_LEXICON.items():
        if all(p in valid_tokens for p in phons):
            merged.setdefault(word, list(phons))

    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as handle:
            for word, phons in merged.items():
                handle.write(f"{word} {' '.join(phons)}\n")

    return merged


def _build_t2s():
    try:
        from opencc import OpenCC
    except ImportError:
        return None
    return OpenCC("t2s")


def normalize_lexicon_text(text: str, *, converter=None) -> str:
    """Normalize Traditional Chinese vocabulary and CJK dunhao to match Matcha inference."""
    cleaned = text
    for src, dst in _SIMPLIFIED_LEXICON_REPLACEMENTS.items():
        if src in cleaned:
            cleaned = cleaned.replace(src, dst)
    if converter is None:
        converter = _build_t2s()
    if converter is not None:
        cleaned = converter.convert(cleaned)
    return _CJK_DUNHAO_RE.sub("", cleaned)


def compute_max_cjk_word_len(word_lexicon: dict[str, list[str]]) -> int:
    """Return the longest CJK headword length in word_lexicon (matching sherpa-onnx greedy lookup)."""
    if not word_lexicon:
        return 1
    if len(word_lexicon) > 512:
        first_key = next(iter(word_lexicon))
        cache_key = (id(word_lexicon), len(word_lexicon), first_key)
        cached = _LEXICON_MAX_LEN_CACHE.get(cache_key)
        if cached is not None:
            return cached
        best = max(
            (len(w) for w in word_lexicon if any("\u3400" <= ch <= "\ufaff" for ch in w)),
            default=1,
        )
        if len(_LEXICON_MAX_LEN_CACHE) >= 8:
            _LEXICON_MAX_LEN_CACHE.clear()
        _LEXICON_MAX_LEN_CACHE[cache_key] = best
        return best
    return max(
        (len(w) for w in word_lexicon if any("\u3400" <= ch <= "\ufaff" for ch in w)),
        default=1,
    )


def _record_oov(oov: list[str], seen: set[str], token: str) -> None:
    if token not in seen:
        seen.add(token)
        oov.append(token)


def phonemize_with_oov(
    text: str,
    word_lexicon: dict[str, list[str]],
    tok_to_id: dict[str, int] | None = None,
    *,
    converter=None,
    max_word_len: int | None = None,
) -> tuple[list[int], list[str]]:
    """Convert bilingual text into phoneme IDs while also reporting any OOV tokens."""
    converted = normalize_lexicon_text(text, converter=converter)
    cjk_max_len = (
        int(max_word_len)
        if max_word_len is not None and int(max_word_len) > 0
        else compute_max_cjk_word_len(word_lexicon)
    )

    phonemes: list[str] = []
    oov: list[str] = []
    seen_oov: set[str] = set()
    space_tok = " " if (tok_to_id is not None and " " in tok_to_id) else None

    for chunk in _ASCII_OR_ZH_RE.findall(converted):
        mapped_punct = _PUNCTUATION_MAP.get(chunk, chunk)
        if chunk in _PUNCTUATION_MAP or (
            len(chunk) == 1 and chunk in ",.;:!?—…"
        ):
            if tok_to_id is None or mapped_punct in tok_to_id:
                phonemes.append(mapped_punct)
            continue
        if _DIGIT_RE.fullmatch(chunk):
            if chunk in word_lexicon:
                phons = word_lexicon[chunk]
                if tok_to_id is not None and not all(p in tok_to_id for p in phons):
                    _record_oov(oov, seen_oov, chunk)
                else:
                    phonemes.extend(phons)
            else:
                _record_oov(oov, seen_oov, chunk)
            continue
        if _ASCII_WORD_RE.fullmatch(chunk):
            parts = [p for p in _CAMEL_BOUNDARY_RE.split(chunk) if p]
            for piece in (parts if len(parts) > 1 else [chunk]):
                low = piece.lower()
                if phonemes and space_tok is not None and phonemes[-1] != space_tok:
                    phonemes.append(space_tok)
                if low in word_lexicon:
                    phons = word_lexicon[low]
                    if tok_to_id is not None and not all(p in tok_to_id for p in phons):
                        _record_oov(oov, seen_oov, piece)
                    else:
                        phonemes.extend(phons)
                elif all(c in word_lexicon for c in low):
                    piece_phons = [p for ch in low for p in word_lexicon[ch]]
                    if tok_to_id is not None and not all(p in tok_to_id for p in piece_phons):
                        _record_oov(oov, seen_oov, piece)
                    else:
                        phonemes.extend(piece_phons)
                else:
                    _record_oov(oov, seen_oov, piece)
            continue
        # Greedy longest match over CJK substring using dynamic lexicon max length
        i = 0
        n = len(chunk)
        while i < n:
            matched = False
            for end in range(min(n, i + cjk_max_len), i, -1):
                sub = chunk[i:end]
                if sub in word_lexicon:
                    phons = word_lexicon[sub]
                    if tok_to_id is not None and not all(p in tok_to_id for p in phons):
                        _record_oov(oov, seen_oov, sub)
                    else:
                        phonemes.extend(phons)
                    i = end
                    matched = True
                    break
            if not matched:
                _record_oov(oov, seen_oov, chunk[i])
                i += 1

    if tok_to_id is None or not phonemes:
        return [], oov
    return [tok_to_id[p] for p in phonemes if p in tok_to_id], oov


def find_oov_tokens(
    text: str,
    word_lexicon: dict[str, list[str]],
    tok_to_id: dict[str, int] | None = None,
    *,
    converter=None,
    max_word_len: int | None = None,
) -> list[str]:
    """Return unique OOV CJK chars, unmapped ASCII pieces, or raw digits in encounter order."""
    _, oov = phonemize_with_oov(
        text,
        word_lexicon,
        tok_to_id,
        converter=converter,
        max_word_len=max_word_len,
    )
    return oov


def text_to_phoneme_ids(
    text: str,
    word_lexicon: dict[str, list[str]],
    tok_to_id: dict[str, int],
    *,
    converter=None,
    max_word_len: int | None = None,
) -> list[int]:
    """Convert bilingual text into 1-indexed Matcha phoneme token IDs matching sherpa-onnx."""
    ids, _ = phonemize_with_oov(
        text,
        word_lexicon,
        tok_to_id,
        converter=converter,
        max_word_len=max_word_len,
    )
    return ids
