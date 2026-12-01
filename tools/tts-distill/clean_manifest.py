#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Clean distilled Matcha-TTS manifest: filter QA/duration/FPP/OOV outliers and rebuild phoneme IDs."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

_DISTILL_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _DISTILL_DIR.parents[1]
if str(_DISTILL_DIR) not in sys.path:
    sys.path.insert(0, str(_DISTILL_DIR))

from audio_qc import trim_silence
from lexicon_utils import (
    build_merged_lexicon,
    compute_max_cjk_word_len,
    load_tokens,
    phonemize_with_oov,
)

MEL_FRAMES_PER_SECOND = 16000.0 / 256.0
_COMMA_SPLIT_RE = re.compile(r"[，,]")
_PUNCT_STRIP_RE = re.compile(r"[\s,.;:!?，。；：！？—…\"'()（）“”]")


def _resolve_wav_path(raw_wav: str, *, manifest_dir: Path) -> Path | None:
    candidate = Path(raw_wav)
    if candidate.is_file():
        return candidate
    if not candidate.is_absolute():
        for base in (manifest_dir, _REPO_ROOT):
            alt = base / candidate
            if alt.is_file():
                return alt
    return None


def find_silence_valleys(
    wav: np.ndarray,
    sr: int = 16000,
    *,
    min_pause_ms: float = 80.0,
    valley_rms_ratio: float = 0.12,
) -> list[tuple[int, int]]:
    """Return internal `(start_sample, end_sample)` low-energy silence valleys in mono audio."""
    samples = np.asarray(wav, dtype=np.float32).reshape(-1)
    win = max(1, int(round(sr * 0.02)))
    hop = max(1, int(round(sr * 0.01)))
    if samples.size < win * 3:
        return []

    n_frames = 1 + (samples.size - win) // hop
    rms = np.empty(n_frames, dtype=np.float32)
    for i in range(n_frames):
        seg = samples[i * hop : i * hop + win]
        rms[i] = float(np.sqrt(np.mean(seg * seg)))

    active = rms[rms > 1e-4]
    if active.size == 0:
        return []
    thresh = max(1e-4, float(np.median(active)) * valley_rms_ratio)
    is_low = rms < thresh
    min_frames = max(1, int(round(min_pause_ms / 10.0)))

    valleys: list[tuple[int, int]] = []
    idx = 0
    while idx < n_frames:
        if not is_low[idx]:
            idx += 1
            continue
        start_f = idx
        while idx < n_frames and is_low[idx]:
            idx += 1
        end_f = idx
        # Ignore leading or trailing silence; only internal pauses split clauses.
        if start_f == 0 or end_f == n_frames:
            continue
        if (end_f - start_f) >= min_frames:
            valleys.append((start_f * hop, min(samples.size, end_f * hop + win // 2)))
    return valleys


def extract_short_clauses(
    row: dict[str, Any],
    *,
    wav_path: Path,
    clause_wav_dir: Path,
    word_lexicon: dict[str, list[str]],
    tok_to_id: dict[str, int],
    max_word_len: int,
    parent_fpp: float,
    min_fpp: float,
    max_fpp: float,
    min_clause_chars: int = 5,
    max_clause_chars: int = 12,
    min_clause_duration: float = 0.5,
    max_clause_duration: float = 4.5,
    min_pause_ms: float = 80.0,
    converter=None,
) -> list[dict[str, Any]]:
    """Safely slice 5-12 char short clauses at clear silence valleys matching comma boundaries."""
    text = str(row.get("text", "")).strip()
    raw_clauses = [part.strip() for part in _COMMA_SPLIT_RE.split(text) if part.strip()]
    if not (2 <= len(raw_clauses) <= 4):
        return []

    clause_phonemes: list[list[int]] = []
    for clause in raw_clauses:
        pids, oov = phonemize_with_oov(
            clause,
            word_lexicon,
            tok_to_id,
            converter=converter,
            max_word_len=max_word_len,
        )
        if oov or not pids:
            return []
        clause_phonemes.append(pids)

    wav_np, sr = sf.read(str(wav_path), dtype="float32")
    if wav_np.ndim > 1:
        wav_np = wav_np.mean(axis=1)
    if sr != 16000 or wav_np.size == 0:
        return []

    valleys = find_silence_valleys(wav_np, sr, min_pause_ms=min_pause_ms)
    num_splits = len(raw_clauses) - 1
    if len(valleys) < num_splits:
        return []

    valley_mids = [(s + e) // 2 for s, e in valleys]
    total_phons = sum(len(p) for p in clause_phonemes)
    if total_phons <= 0:
        return []

    tolerance = max(int(0.35 * sr), int(0.22 * wav_np.size))
    chosen_mids: list[int] = []
    cum_phons = 0
    prev_mid = 0
    for split_idx in range(num_splits):
        cum_phons += len(clause_phonemes[split_idx])
        expected = int(round((cum_phons / total_phons) * wav_np.size))
        candidates = [
            mid
            for mid in valley_mids
            if mid > prev_mid and abs(mid - expected) <= tolerance
        ]
        if not candidates:
            return []
        best_mid = min(candidates, key=lambda m: abs(m - expected))
        chosen_mids.append(best_mid)
        prev_mid = best_mid

    boundaries = [0, *chosen_mids, wav_np.size]
    uid = str(row["id"])
    created: list[dict[str, Any]] = []
    clause_wav_dir.mkdir(parents=True, exist_ok=True)

    for idx, (clause_text, pids) in enumerate(zip(raw_clauses, clause_phonemes)):
        content_len = len(_PUNCT_STRIP_RE.sub("", clause_text))
        if not (min_clause_chars <= content_len <= max_clause_chars):
            continue

        seg = trim_silence(wav_np[boundaries[idx] : boundaries[idx + 1]], sr)
        dur = float(seg.size) / float(sr)
        if not (min_clause_duration <= dur <= max_clause_duration):
            continue

        clause_fpp = (dur * MEL_FRAMES_PER_SECOND) / len(pids)
        if clause_fpp < min_fpp or clause_fpp > max_fpp:
            continue
        if not (0.65 * parent_fpp <= clause_fpp <= 1.45 * parent_fpp):
            continue

        clause_id = f"{uid}_c{idx}"
        out_wav = clause_wav_dir / f"{clause_id}.wav"
        sf.write(
            str(out_wav),
            (np.clip(seg, -1.0, 1.0) * 32767.0).astype(np.int16),
            sr,
            subtype="PCM_16",
        )
        created.append(
            {
                "id": clause_id,
                "parent_id": uid,
                "is_short_clause": True,
                "text": clause_text,
                "language": row.get("language", "zh-TW"),
                "wav": str(out_wav),
                "duration": round(dur, 3),
                "asr_text": clause_text,
                "asr_sim": row.get("asr_sim", 1.0),
                "phoneme_ids": pids,
            }
        )

    return created


def clean_manifest_file(
    *,
    manifest_in: Path,
    manifest_out: Path,
    word_lexicon: dict[str, list[str]],
    tok_to_id: dict[str, int],
    min_asr_sim: float = 0.85,
    min_duration: float = 0.6,
    max_duration: float = 12.0,
    min_fpp: float = 1.5,
    max_fpp: float = 20.0,
    add_short_clauses: bool = False,
    clause_wav_dir: Path | None = None,
    min_clause_chars: int = 5,
    max_clause_chars: int = 12,
    min_pause_ms: float = 80.0,
    max_short_clauses: int = 0,
    converter=None,
) -> dict[str, int]:
    """Filter manifest records, rebuild phoneme_ids with current lexicon_utils, and write manifest_out."""
    max_word_len = compute_max_cjk_word_len(word_lexicon)
    effective_clause_dir = (
        clause_wav_dir
        if clause_wav_dir is not None
        else manifest_out.parent / "wav16k_clauses"
    )
    stats: dict[str, int] = {
        "total": 0,
        "kept": 0,
        "short_clauses_added": 0,
        "dropped_missing_wav": 0,
        "dropped_asr_sim": 0,
        "dropped_duration": 0,
        "dropped_oov": 0,
        "dropped_empty_phonemes": 0,
        "dropped_fpp": 0,
    }
    cleaned_rows: list[dict[str, Any]] = []

    for raw_line in manifest_in.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        stats["total"] += 1
        row = json.loads(raw_line)

        asr_sim = float(row.get("asr_sim", 1.0))
        if asr_sim < min_asr_sim:
            stats["dropped_asr_sim"] += 1
            continue

        wav_path = _resolve_wav_path(str(row.get("wav", "")), manifest_dir=manifest_in.parent)
        if wav_path is None:
            stats["dropped_missing_wav"] += 1
            continue

        try:
            info = sf.info(str(wav_path))
            duration = float(info.duration)
        except Exception:
            duration = float(row.get("duration", 0.0) or 0.0)

        if duration < min_duration or duration > max_duration:
            stats["dropped_duration"] += 1
            continue

        text = str(row.get("text", "")).strip()
        phoneme_ids, oov = phonemize_with_oov(
            text,
            word_lexicon,
            tok_to_id,
            converter=converter,
            max_word_len=max_word_len,
        )
        if oov:
            stats["dropped_oov"] += 1
            continue
        if not phoneme_ids:
            stats["dropped_empty_phonemes"] += 1
            continue

        fpp = (duration * MEL_FRAMES_PER_SECOND) / len(phoneme_ids)
        if fpp < min_fpp or fpp > max_fpp:
            stats["dropped_fpp"] += 1
            continue

        updated = dict(row)
        updated["duration"] = round(duration, 3)
        updated["phoneme_ids"] = phoneme_ids
        cleaned_rows.append(updated)
        stats["kept"] += 1

        if add_short_clauses and (
            max_short_clauses <= 0 or stats["short_clauses_added"] < max_short_clauses
        ):
            clauses = extract_short_clauses(
                updated,
                wav_path=wav_path,
                clause_wav_dir=effective_clause_dir,
                word_lexicon=word_lexicon,
                tok_to_id=tok_to_id,
                max_word_len=max_word_len,
                parent_fpp=fpp,
                min_fpp=min_fpp,
                max_fpp=max_fpp,
                min_clause_chars=min_clause_chars,
                max_clause_chars=max_clause_chars,
                min_pause_ms=min_pause_ms,
                converter=converter,
            )
            if max_short_clauses > 0:
                remaining = max(0, max_short_clauses - stats["short_clauses_added"])
                clauses = clauses[:remaining]
            cleaned_rows.extend(clauses)
            stats["short_clauses_added"] += len(clauses)

    manifest_out.parent.mkdir(parents=True, exist_ok=True)
    with manifest_out.open("w", encoding="utf-8") as handle:
        for record in cleaned_rows:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    return stats


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/tts/distill-edgetts/manifest.jsonl"),
        help="Input manifest.jsonl path",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/tts/distill-edgetts/manifest.clean.jsonl"),
        help="Output cleaned manifest.jsonl path",
    )
    parser.add_argument(
        "--base-assets",
        type=Path,
        default=Path("models/tts/matcha-icefall-zh-en"),
        help="Directory containing tokens.txt and lexicon.txt",
    )
    parser.add_argument("--min-asr-sim", type=float, default=0.85)
    parser.add_argument("--min-duration", type=float, default=0.6)
    parser.add_argument("--max-duration", type=float, default=12.0)
    parser.add_argument("--min-fpp", type=float, default=1.5)
    parser.add_argument("--max-fpp", type=float, default=20.0)
    parser.add_argument(
        "--add-short-clauses",
        action="store_true",
        help="Extract 5-12 char short clause samples at clear comma silence valleys",
    )
    parser.add_argument(
        "--clause-wav-dir",
        type=Path,
        default=None,
        help="Directory for extracted short clause WAVs (default: <output_dir>/wav16k_clauses)",
    )
    parser.add_argument("--min-clause-chars", type=int, default=5)
    parser.add_argument("--max-clause-chars", type=int, default=12)
    parser.add_argument("--min-pause-ms", type=float, default=80.0)
    parser.add_argument(
        "--max-short-clauses",
        type=int,
        default=0,
        help="Optional cap on added short clauses (0 = unlimited)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    tokens_path = args.base_assets / "tokens.txt"
    zh_lex_path = args.base_assets / "lexicon.txt"
    tok_to_id = load_tokens(tokens_path)
    word_lexicon = build_merged_lexicon(zh_lex_path, tokens_path)

    stats = clean_manifest_file(
        manifest_in=args.manifest,
        manifest_out=args.output,
        word_lexicon=word_lexicon,
        tok_to_id=tok_to_id,
        min_asr_sim=args.min_asr_sim,
        min_duration=args.min_duration,
        max_duration=args.max_duration,
        min_fpp=args.min_fpp,
        max_fpp=args.max_fpp,
        add_short_clauses=args.add_short_clauses,
        clause_wav_dir=args.clause_wav_dir,
        min_clause_chars=args.min_clause_chars,
        max_clause_chars=args.max_clause_chars,
        min_pause_ms=args.min_pause_ms,
        max_short_clauses=args.max_short_clauses,
    )
    print(f"Cleaned manifest -> {args.output}: {json.dumps(stats, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
