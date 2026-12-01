#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""40-sentence Matcha-TTS pronunciation stability benchmark & gate evaluator."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import difflib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Iterable, Sequence
import unicodedata

import numpy as np
import soundfile as sf

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))


@dataclass(frozen=True)
class BenchmarkCase:
    """One fixed stage benchmark utterance for pronunciation stability evaluation."""

    id: str
    category: str
    text: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


BENCHMARK_CASES: tuple[BenchmarkCase, ...] = (
    # --- zh_long_punct (12): 繁中長短句與標點（，、？！），含已知疊音／跳字回歸句 ---
    BenchmarkCase(
        "zh_long_01",
        "zh_long_punct",
        "今天台北的天氣預報顯示午後有短暫陣雨，出門記得帶傘，隨時留意即時資訊。",
    ),
    BenchmarkCase(
        "zh_long_02",
        "zh_long_punct",
        "歡迎光臨，請直接從正門入場，我們的服務人員會提供準確、有用的導覽協助。",
    ),
    BenchmarkCase(
        "zh_long_03",
        "zh_long_punct",
        "請問您需要查詢館內展覽、交通路線，還是今天的活動場次呢？",
    ),
    BenchmarkCase(
        "zh_long_04",
        "zh_long_punct",
        "太好了！我們已經為您整理好最新的天氣狀況與即時交通消息，請直接參考看板內容。",
    ),
    BenchmarkCase(
        "zh_long_05",
        "zh_long_punct",
        "如果您對這個主題感興趣，可以進一步詢問相關細節、開放時間或報名方式。",
    ),
    BenchmarkCase(
        "zh_long_06",
        "zh_long_punct",
        "一樓大廳設有寄物櫃、無障礙電梯與服務台，從側門走過去大約只需要兩分鐘。",
    ),
    BenchmarkCase(
        "zh_long_07",
        "zh_long_punct",
        "這份報告涵蓋了市場趨勢、使用者回饋與後續改善建議，整體方向相當明確。",
    ),
    BenchmarkCase(
        "zh_long_08",
        "zh_long_punct",
        "遇到突發狀況時請保持冷靜，先確認安全出口位置，再依照現場指示依序疏散。",
    ),
    BenchmarkCase(
        "zh_long_09",
        "zh_long_punct",
        "您剛剛提到的問題很有意思，要不要我先整理重點摘要，再逐項為您說明呢？",
    ),
    BenchmarkCase(
        "zh_long_10",
        "zh_long_punct",
        "為了確保語音回覆清晰自然，系統會避開不完整的斷句，在語意結束時才送出播放。",
    ),
    BenchmarkCase(
        "zh_long_11",
        "zh_long_punct",
        "本場講座特別邀請專家分享實務經驗、常見誤區與案例分析，千萬別錯過囉！",
    ),
    BenchmarkCase(
        "zh_long_12",
        "zh_long_punct",
        "如果目前沒有其他問題，您可以隨時點擊畫面上的推薦提問，或直接開口和我對話。",
    ),
    # --- zh_en_mixed (10): 中英混說與常見技術詞／縮寫 ---
    BenchmarkCase(
        "zh_en_01",
        "zh_en_mixed",
        "歡迎使用 Nova Avatar 數位人即時對話系統，很高興為您服務。",
    ),
    BenchmarkCase(
        "zh_en_02",
        "zh_en_mixed",
        "目前語音與畫面皆透過 WebRTC 即時傳輸，延遲控制得相當穩定。",
    ),
    BenchmarkCase(
        "zh_en_03",
        "zh_en_mixed",
        "這項功能會呼叫本機 API 進行資料檢索，不會將機密內容傳送到外部雲端。",
    ),
    BenchmarkCase(
        "zh_en_04",
        "zh_en_mixed",
        "為了保留 GPU 資源給影像與語言模型，離線語音合成全程在 CPU 上執行。",
    ),
    BenchmarkCase(
        "zh_en_05",
        "zh_en_mixed",
        "我們將 Matcha 聲學模型匯出為 ONNX 格式，在 Jetson Orin 上也能流暢運作。",
    ),
    BenchmarkCase(
        "zh_en_06",
        "zh_en_mixed",
        "使用者說完話之後，Whisper 會先完成語音辨識，再交由 LLM 產生口語回覆。",
    ),
    BenchmarkCase(
        "zh_en_07",
        "zh_en_mixed",
        "如果掛載了知識庫，系統會啟動 RAG 檢索流程，提供更貼近場域的回答。",
    ),
    BenchmarkCase(
        "zh_en_08",
        "zh_en_mixed",
        "您可以上傳 PDF 文件或圖片附件，我會幫您整理重點並回答追問。",
    ),
    BenchmarkCase(
        "zh_en_09",
        "zh_en_mixed",
        "後端整合了 VAD 語音偵測與 ASR 品質閘門，可有效過濾環境背景噪音。",
    ),
    BenchmarkCase(
        "zh_en_10",
        "zh_en_mixed",
        "整體視訊輸出維持穩定的 FPS，並由音訊主時鐘同步嘴型動畫。",
    ),
    # --- numbers_dates (8): 阿拉伯數字、日期、時間、溫度、百分比 ---
    BenchmarkCase(
        "num_01",
        "numbers_dates",
        "今天的日期是 2026年11月24日，預計在下午 14:30 開始第二場導覽。",
    ),
    BenchmarkCase(
        "num_02",
        "numbers_dates",
        "目前台北市氣溫約 26.5度，體感溫度 28度，降雨機率為 40%。",
    ),
    BenchmarkCase(
        "num_03",
        "numbers_dates",
        "本次模型驗收的字元辨識相似度達到 98.5%，整體表現符合標準。",
    ),
    BenchmarkCase(
        "num_04",
        "numbers_dates",
        "展覽全票售價 350元，學生與敬老優惠票為 200元，滿 10人可享團體折扣。",
    ),
    BenchmarkCase(
        "num_05",
        "numbers_dates",
        "接駁車從早上 09:00 營運至晚間 21:15，尖峰時段每 15分鐘發車一班。",
    ),
    BenchmarkCase(
        "num_06",
        "numbers_dates",
        "請搭乘電梯前往 3樓第 2會議室，報到櫃檯就在出口右側 50公尺處。",
    ),
    BenchmarkCase(
        "num_07",
        "numbers_dates",
        "明天清晨最低溫下探 18度，白天最高溫可達 25度，早晚溫差超過 7度。",
    ),
    BenchmarkCase(
        "num_08",
        "numbers_dates",
        "目前系統記憶體使用率為 62.4%，共計 1280筆文件已完成索引更新。",
    ),
    # --- short_fragments (10): 5–12 字獨立短回覆片段 ---
    BenchmarkCase("short_01", "short_fragments", "好的，沒問題。"),
    BenchmarkCase("short_02", "short_fragments", "我馬上幫您查詢。"),
    BenchmarkCase("short_03", "short_fragments", "請問還有什麼需要？"),
    BenchmarkCase("short_04", "short_fragments", "今天台北多雲時晴。"),
    BenchmarkCase("short_05", "short_fragments", "已為您更新畫面囉。"),
    BenchmarkCase("short_06", "short_fragments", "謝謝您的耐心等候。"),
    BenchmarkCase("short_07", "short_fragments", "請往右邊入口前進。"),
    BenchmarkCase("short_08", "short_fragments", "這份資料已經整理好。"),
    BenchmarkCase("short_09", "short_fragments", "目前系統運作一切正常。"),
    BenchmarkCase("short_10", "short_fragments", "歡迎隨時再向我發問喔！"),
)


def get_benchmark_cases() -> tuple[BenchmarkCase, ...]:
    """Return the fixed 40-sentence stage stability benchmark cases."""
    return BENCHMARK_CASES


_CJK_SINGLE_REPEAT_RE = re.compile(r"([\u4e00-\u9fff])\1+")
_CJK_BIGRAM_REPEAT_RE = re.compile(r"([\u4e00-\u9fff]{2})\1+")
_ASCII_WORD_REPEAT_RE = re.compile(r"\b([a-z]{2,})(?:\s+\1)+\b")
_CACHED_T2S: Any = None
_T2S_INITIALIZED = False


def _get_t2s_converter(converter=None):
    global _CACHED_T2S, _T2S_INITIALIZED
    if converter is not None:
        return converter
    if not _T2S_INITIALIZED:
        _T2S_INITIALIZED = True
        try:
            from opencc import OpenCC

            _CACHED_T2S = OpenCC("t2s")
        except ImportError:
            _CACHED_T2S = None
    return _CACHED_T2S


def _normalize_compact(text: str, *, converter=None) -> str:
    conv = _get_t2s_converter(converter)
    converted = conv.convert(text) if conv is not None else text
    return "".join(ch for ch in converted.lower() if ch.isalnum())


def _normalize_spaced(text: str, *, converter=None) -> str:
    conv = _get_t2s_converter(converter)
    converted = conv.convert(text) if conv is not None else text
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", converted.lower()).strip()


def _excess_repeats(
    expected_spans: Iterable[str],
    recognized_spans: Iterable[str],
) -> list[str]:
    expected_counts = Counter(expected_spans)
    recognized_counts = Counter(recognized_spans)
    return [
        span
        for span, count in recognized_counts.items()
        if count > expected_counts.get(span, 0)
    ]


def detect_stutters(expected: str, recognized: str, *, converter=None) -> list[str]:
    """Detect unexpected consecutive repeated CJK chars/bigrams or English words."""
    exp_compact = _normalize_compact(expected, converter=converter)
    rec_compact = _normalize_compact(recognized, converter=converter)
    if not rec_compact:
        return []

    expected_single = [m.group(0) for m in _CJK_SINGLE_REPEAT_RE.finditer(exp_compact)]
    # Time/code zero pairs like "09:00" normalize to "0900" while Whisper transcribes "零九零零"
    for m in re.finditer(r"00+", exp_compact):
        expected_single.append("零" * len(m.group(0)))

    stutters: list[str] = []
    stutters.extend(
        _excess_repeats(
            expected_single,
            (m.group(0) for m in _CJK_SINGLE_REPEAT_RE.finditer(rec_compact)),
        )
    )
    stutters.extend(
        _excess_repeats(
            (
                m.group(0)
                for m in _CJK_BIGRAM_REPEAT_RE.finditer(exp_compact)
                if m.group(1)[0] != m.group(1)[1]
            ),
            (
                m.group(0)
                for m in _CJK_BIGRAM_REPEAT_RE.finditer(rec_compact)
                if m.group(1)[0] != m.group(1)[1]
            ),
        )
    )

    exp_spaced = _normalize_spaced(expected, converter=converter)
    rec_spaced = _normalize_spaced(recognized, converter=converter)
    stutters.extend(
        _excess_repeats(
            (re.sub(r"\s+", " ", m.group(0)) for m in _ASCII_WORD_REPEAT_RE.finditer(exp_spaced)),
            (re.sub(r"\s+", " ", m.group(0)) for m in _ASCII_WORD_REPEAT_RE.finditer(rec_spaced)),
        )
    )
    return stutters


def similarity_ratio(expected: str, recognized: str, *, converter=None) -> float:
    """Compute normalized alphanumeric similarity after T2S conversion."""
    a = _normalize_compact(expected, converter=converter)
    b = _normalize_compact(recognized, converter=converter)
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def detect_severe_skips(
    expected: str,
    recognized: str,
    *,
    min_skip_chars: int = 2,
    converter=None,
) -> list[str]:
    """Detect contiguous missing character spans (>= min_skip_chars) via SequenceMatcher."""
    exp_compact = _normalize_compact(expected, converter=converter)
    rec_compact = _normalize_compact(recognized, converter=converter)
    if not exp_compact:
        return []
    if not rec_compact:
        return [exp_compact] if len(exp_compact) >= min_skip_chars else []

    skips: list[str] = []
    matcher = difflib.SequenceMatcher(None, exp_compact, rec_compact)
    for tag, i1, i2, _j1, _j2 in matcher.get_opcodes():
        if tag == "delete" and (i2 - i1) >= min_skip_chars:
            skips.append(exp_compact[i1:i2])
    return skips


_PUNCTUATION_TOKENS = frozenset(
    {
        " ",
        ";",
        ":",
        ",",
        ".",
        "!",
        "?",
        "—",
        "…",
        '"',
        "(",
        ")",
        "“",
        "”",
        "，",
        "。",
        "！",
        "？",
        "；",
        "：",
        "、",
        "-",
    }
)


def is_punctuation_token(token: str) -> bool:
    """Return True if a Matcha phoneme token represents punctuation or whitespace."""
    if token in _PUNCTUATION_TOKENS:
        return True
    if not token:
        return True
    return all(unicodedata.category(ch).startswith(("P", "Z")) for ch in token)


def summarize_duration_anomalies(
    token_durations: Iterable[tuple[str, float]],
    *,
    max_frames: float = 30.0,
    min_non_punct_frames: float = 2.0,
    top_k: int = 10,
) -> dict[str, Any]:
    """Summarize predicted phoneme duration anomalies (> max_frames or non-punct < min_frames)."""
    total = 0
    non_punct = 0
    over_max = 0
    under_min = 0
    dur_sum = 0.0
    max_dur = 0.0
    min_non_punct_dur: float | None = None
    over_samples: list[dict[str, Any]] = []
    under_samples: list[dict[str, Any]] = []

    for token, raw_dur in token_durations:
        if not token or token == "<pad>":
            continue
        dur = float(raw_dur)
        total += 1
        dur_sum += dur
        if dur > max_dur:
            max_dur = dur
        if dur > max_frames:
            over_max += 1
            over_samples.append({"token": token, "frames": round(dur, 3)})
        if not is_punctuation_token(token):
            non_punct += 1
            if min_non_punct_dur is None or dur < min_non_punct_dur:
                min_non_punct_dur = dur
            if dur < min_non_punct_frames:
                under_min += 1
                under_samples.append({"token": token, "frames": round(dur, 3)})

    over_samples.sort(key=lambda item: item["frames"], reverse=True)
    under_samples.sort(key=lambda item: item["frames"])

    return {
        "total_tokens": total,
        "non_punct_tokens": non_punct,
        "max_frames_threshold": float(max_frames),
        "min_non_punct_frames_threshold": float(min_non_punct_frames),
        "over_max_count": over_max,
        "over_max_ratio": (over_max / total) if total else 0.0,
        "under_min_non_punct_count": under_min,
        "under_min_non_punct_ratio": (under_min / non_punct) if non_punct else 0.0,
        "max_duration_frames": round(max_dur, 3) if total else 0.0,
        "min_non_punct_duration_frames": (
            round(min_non_punct_dur, 3) if min_non_punct_dur is not None else 0.0
        ),
        "mean_duration_frames": round(dur_sum / total, 3) if total else 0.0,
        "worst_over_max": over_samples[:top_k],
        "worst_under_min": under_samples[:top_k],
    }


ZH_CATEGORIES = frozenset({"zh_long_punct", "numbers_dates", "short_fragments"})


def evaluate_utterance(
    case: BenchmarkCase,
    *,
    normalized_text: str,
    recognized_text: str,
    synth_seconds: float,
    audio_seconds: float,
    converter=None,
) -> dict[str, Any]:
    """Compute similarity, stutter/skip defect flags, and RTF for one benchmark case."""
    sim = similarity_ratio(case.text, recognized_text, converter=converter)
    stutters = detect_stutters(case.text, recognized_text, converter=converter)
    severe_skips = detect_severe_skips(case.text, recognized_text, converter=converter)
    rtf = (synth_seconds / audio_seconds) if audio_seconds > 0 else float("inf")
    return {
        "id": case.id,
        "category": case.category,
        "text": case.text,
        "normalized_text": normalized_text,
        "recognized_text": recognized_text,
        "similarity": round(sim, 4),
        "stutters": stutters,
        "severe_skips": severe_skips,
        "has_severe_defect": bool(stutters or severe_skips),
        "synth_seconds": round(float(synth_seconds), 4),
        "audio_seconds": round(float(audio_seconds), 4),
        "rtf": round(float(rtf), 4) if audio_seconds > 0 else None,
    }


def summarize_utterances(utterances: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Aggregate per-utterance records into overall summary and per-category breakdown."""
    count = len(utterances)
    total_synth = sum(float(u["synth_seconds"]) for u in utterances)
    total_audio = sum(float(u["audio_seconds"]) for u in utterances)
    avg_sim = sum(float(u["similarity"]) for u in utterances) / count if count else 0.0
    zh_items = [u for u in utterances if u["category"] in ZH_CATEGORIES]
    zh_avg_sim = (
        sum(float(u["similarity"]) for u in zh_items) / len(zh_items)
        if zh_items
        else avg_sim
    )
    stutter_sentences = sum(1 for u in utterances if u["stutters"])
    severe_skip_sentences = sum(1 for u in utterances if u["severe_skips"])
    severe_defect_sentences = sum(1 for u in utterances if u["has_severe_defect"])
    overall_rtf = (total_synth / total_audio) if total_audio > 0 else float("inf")

    by_category: dict[str, list[dict[str, Any]]] = {}
    for u in utterances:
        by_category.setdefault(u["category"], []).append(u)

    categories: dict[str, dict[str, Any]] = {}
    for cat, items in by_category.items():
        cat_synth = sum(float(i["synth_seconds"]) for i in items)
        cat_audio = sum(float(i["audio_seconds"]) for i in items)
        categories[cat] = {
            "count": len(items),
            "avg_similarity": round(sum(float(i["similarity"]) for i in items) / len(items), 4),
            "stutter_sentences": sum(1 for i in items if i["stutters"]),
            "severe_skip_sentences": sum(1 for i in items if i["severe_skips"]),
            "severe_defect_sentences": sum(1 for i in items if i["has_severe_defect"]),
            "rtf": round(cat_synth / cat_audio, 4) if cat_audio > 0 else None,
        }

    summary = {
        "total_sentences": count,
        "avg_similarity": round(avg_sim, 4),
        "zh_avg_similarity": round(zh_avg_sim, 4),
        "stutter_sentences": stutter_sentences,
        "severe_skip_sentences": severe_skip_sentences,
        "severe_defect_sentences": severe_defect_sentences,
        "total_synth_seconds": round(total_synth, 4),
        "total_audio_seconds": round(total_audio, 4),
        "overall_rtf": round(overall_rtf, 4) if total_audio > 0 else float("inf"),
    }
    return summary, categories


def evaluate_stability_gate(
    summary: dict[str, Any],
    *,
    min_avg_similarity: float = 0.92,
    max_severe_defect_sentences: int = 0,
    max_rtf: float = 0.15,
    duration_stats: dict[str, Any] | None = None,
    baseline: dict[str, Any] | None = None,
    baseline_zh_tolerance: float = 0.0,
    baseline_duration_tolerance: float = 0.01,
) -> dict[str, Any]:
    """Evaluate candidate summary & optional duration/baseline metrics against hard gates."""
    avg_sim = float(summary["avg_similarity"])
    severe_defects = int(summary["severe_defect_sentences"])
    rtf = float(summary["overall_rtf"])

    checks: dict[str, dict[str, Any]] = {
        "avg_similarity": {
            "passed": avg_sim >= min_avg_similarity,
            "actual": avg_sim,
            "threshold": f">= {min_avg_similarity}",
        },
        "severe_defect_sentences": {
            "passed": severe_defects <= max_severe_defect_sentences,
            "actual": severe_defects,
            "threshold": f"<= {max_severe_defect_sentences}",
        },
        "rtf": {
            "passed": rtf <= max_rtf,
            "actual": rtf,
            "threshold": f"<= {max_rtf}",
        },
    }

    if baseline is not None:
        base_summary = baseline.get("summary", baseline)
        if "zh_avg_similarity" in base_summary and "zh_avg_similarity" in summary:
            cand_zh = float(summary["zh_avg_similarity"])
            base_zh = float(base_summary["zh_avg_similarity"])
            min_zh = base_zh - baseline_zh_tolerance
            checks["baseline_zh_similarity"] = {
                "passed": cand_zh >= min_zh,
                "actual": cand_zh,
                "baseline": base_zh,
                "threshold": f">= {round(min_zh, 4)}",
            }

        base_dur = baseline.get("duration_stats")
        if duration_stats is not None and isinstance(base_dur, dict):
            if "over_max_ratio" in duration_stats and "over_max_ratio" in base_dur:
                cand_over = float(duration_stats["over_max_ratio"])
                base_over = float(base_dur["over_max_ratio"])
                limit_over = base_over + baseline_duration_tolerance
                checks["baseline_duration_over_max"] = {
                    "passed": cand_over <= limit_over,
                    "actual": cand_over,
                    "baseline": base_over,
                    "threshold": f"<= {round(limit_over, 4)}",
                }
            if (
                "under_min_non_punct_ratio" in duration_stats
                and "under_min_non_punct_ratio" in base_dur
            ):
                cand_under = float(duration_stats["under_min_non_punct_ratio"])
                base_under = float(base_dur["under_min_non_punct_ratio"])
                limit_under = base_under + baseline_duration_tolerance
                checks["baseline_duration_under_min"] = {
                    "passed": cand_under <= limit_under,
                    "actual": cand_under,
                    "baseline": base_under,
                    "threshold": f"<= {round(limit_under, 4)}",
                }

    failed_checks = [name for name, item in checks.items() if not item["passed"]]
    return {
        "passed": len(failed_checks) == 0,
        "checks": checks,
        "failed_checks": failed_checks,
    }


def _candidate_repo_roots() -> list[Path]:
    roots = [_REPO_ROOT]
    git_file = _REPO_ROOT / ".git"
    if git_file.is_file():
        text = git_file.read_text(encoding="utf-8", errors="ignore").strip()
        if text.startswith("gitdir:"):
            gitdir = Path(text.split(":", 1)[1].strip())
            if not gitdir.is_absolute():
                gitdir = (_REPO_ROOT / gitdir).resolve()
            # Worktree gitdir is <main_repo>/.git/worktrees/<name>
            if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
                main_root = gitdir.parent.parent.parent
                if main_root not in roots:
                    roots.append(main_root)
    cwd = Path.cwd().resolve()
    if cwd not in roots:
        roots.append(cwd)
    return roots


def _resolve_repo_asset(rel_path: str | Path) -> Path | None:
    p = Path(rel_path).expanduser()
    if p.is_absolute():
        return p if p.exists() else None
    for root in _candidate_repo_roots():
        candidate = root / p
        if candidate.exists():
            return candidate
    return None


def _can_import_torch_matcha() -> bool:
    matcha_root = _resolve_repo_asset(".local/cosyvoice3/CosyVoice/third_party/Matcha-TTS")
    if matcha_root is not None and str(matcha_root) not in sys.path:
        sys.path.insert(0, str(matcha_root))
    try:
        import torch  # noqa: F401
        from matcha.models.matcha_tts import MatchaTTS  # noqa: F401
    except Exception:
        return False
    return True


def _load_normalize_matcha_text() -> Callable[..., str]:
    """Import `normalize_matcha_text`, falling back to direct file load when optional `av` is absent."""
    try:
        from src.tts.engines.matcha import normalize_matcha_text

        return normalize_matcha_text
    except ModuleNotFoundError:
        import importlib.util

        mod_name = "_nova_matcha_text_normalizer"
        existing = sys.modules.get(mod_name)
        if existing is not None:
            return existing.normalize_matcha_text
        matcha_path = _REPO_ROOT / "src" / "tts" / "engines" / "matcha.py"
        spec = importlib.util.spec_from_file_location(mod_name, matcha_path)
        if spec is None or spec.loader is None:
            raise
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        return mod.normalize_matcha_text


def _inspect_checkpoint_durations_in_process(
    ckpt_path: Path,
    cases: Sequence[BenchmarkCase],
    *,
    tokens_path: Path,
    lexicon_path: Path,
    max_frames: float = 30.0,
    min_non_punct_frames: float = 2.0,
    length_scale: float = 1.0,
) -> dict[str, Any]:
    import torch
    from lexicon_utils import load_lexicon_dict, load_tokens, text_to_phoneme_ids
    from matcha_arch import load_sherpa_checkpoint

    matcha_root = _resolve_repo_asset(".local/cosyvoice3/CosyVoice/third_party/Matcha-TTS")
    if matcha_root is not None and str(matcha_root) not in sys.path:
        sys.path.insert(0, str(matcha_root))

    tok_to_id = load_tokens(tokens_path)
    id_to_tok = {idx: tok for tok, idx in tok_to_id.items()}
    word_lexicon = load_lexicon_dict(lexicon_path)
    lexicon_words = set(word_lexicon.keys())
    converter = _get_t2s_converter()
    normalize_matcha_text = _load_normalize_matcha_text()

    model = load_sherpa_checkpoint(ckpt_path).eval().cpu()
    token_durations: list[tuple[str, float]] = []

    with torch.inference_mode():
        for case in cases:
            normalized_text = normalize_matcha_text(
                case.text,
                lexicon_words=lexicon_words,
                converter=converter,
            )
            ids = text_to_phoneme_ids(normalized_text, word_lexicon, tok_to_id, converter=converter)
            if not ids:
                continue
            x = torch.tensor([ids], dtype=torch.long)
            x_lengths = torch.tensor([len(ids)], dtype=torch.long)
            _mu_x, logw, x_mask = model.encoder(x, x_lengths, spks=None)
            w = (torch.exp(logw) * x_mask * float(length_scale)).squeeze(0).squeeze(0).cpu().tolist()
            for tok_id, dur in zip(ids, w):
                token_durations.append((id_to_tok.get(int(tok_id), ""), float(dur)))

    stats = summarize_duration_anomalies(
        token_durations,
        max_frames=max_frames,
        min_non_punct_frames=min_non_punct_frames,
    )
    stats["ckpt"] = str(ckpt_path)
    return stats


def inspect_checkpoint_durations(
    ckpt_path: Path,
    cases: Sequence[BenchmarkCase],
    *,
    tokens_path: Path,
    lexicon_path: Path,
    max_frames: float = 30.0,
    min_non_punct_frames: float = 2.0,
    length_scale: float = 1.0,
    torch_python: Path | None = None,
) -> dict[str, Any]:
    """Inspect predicted phoneme durations `w` directly or via CosyVoice3 PyTorch venv."""
    resolved_ckpt = Path(ckpt_path).expanduser().resolve()
    if not resolved_ckpt.is_file():
        raise FileNotFoundError(f"Checkpoint not found: {resolved_ckpt}")

    if torch_python is None and _can_import_torch_matcha():
        return _inspect_checkpoint_durations_in_process(
            resolved_ckpt,
            cases,
            tokens_path=tokens_path,
            lexicon_path=lexicon_path,
            max_frames=max_frames,
            min_non_punct_frames=min_non_punct_frames,
            length_scale=length_scale,
        )

    py_bin = (
        Path(os.path.abspath(str(Path(torch_python).expanduser())))
        if torch_python is not None
        else _resolve_repo_asset(".local/cosyvoice3/venv/bin/python")
    )
    if py_bin is None or not py_bin.is_file():
        raise RuntimeError(
            "PyTorch/Matcha-TTS is not importable in the current Python environment and "
            ".local/cosyvoice3/venv/bin/python was not found. Pass --torch-python explicitly."
        )

    payload = json.dumps({"cases": [c.to_dict() for c in cases]}, ensure_ascii=False)
    cmd = [
        str(py_bin),
        str(Path(__file__).resolve()),
        "--_inspect-ckpt-only",
        "--ckpt",
        str(resolved_ckpt),
        "--_tokens",
        str(tokens_path),
        "--_lexicon",
        str(lexicon_path),
        "--max-frames",
        str(max_frames),
        "--min-non-punct-frames",
        str(min_non_punct_frames),
        "--length-scale",
        str(length_scale),
    ]
    proc = subprocess.run(
        cmd,
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Checkpoint duration inspection subprocess failed (rc={proc.returncode}): "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    return json.loads(proc.stdout)


def create_sherpa_synthesizer(
    model_spec: str,
    *,
    num_threads: int = 4,
    noise_scale: float = 0.667,
    length_scale: float = 1.0,
    max_num_sentences: int = 0,
):
    """Build real CPU sherpa-onnx synthesizer and MatchaTTS text normalizer."""
    import sherpa_onnx
    from src.tts.engines.matcha import (
        _build_t2s_converter,
        load_lexicon_words,
        normalize_matcha_text,
        resolve_matcha_model_paths,
    )

    model_paths = None
    last_err: Exception | None = None
    for root in _candidate_repo_roots():
        try:
            model_paths = resolve_matcha_model_paths(model_spec, repo_root=root)
            break
        except FileNotFoundError as exc:
            last_err = exc
    if model_paths is None:
        raise last_err or FileNotFoundError(f"Matcha model not found: {model_spec}")

    lexicon_words = load_lexicon_words(model_paths.lexicon)
    converter = _build_t2s_converter()

    tts_config = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            matcha=sherpa_onnx.OfflineTtsMatchaModelConfig(
                acoustic_model=str(model_paths.acoustic_model),
                vocoder=str(model_paths.vocoder),
                lexicon=str(model_paths.lexicon),
                tokens=str(model_paths.tokens),
                noise_scale=float(noise_scale),
                length_scale=float(length_scale),
            ),
            num_threads=max(1, int(num_threads)),
            provider="cpu",
            debug=False,
        ),
        rule_fsts=",".join(str(p) for p in model_paths.rule_fsts),
        max_num_sentences=int(max_num_sentences),
    )
    tts = sherpa_onnx.OfflineTts(tts_config)

    def normalizer(text: str) -> str:
        return normalize_matcha_text(
            text,
            lexicon_words=lexicon_words,
            converter=converter,
        )

    def synthesizer(normalized_text: str) -> tuple[np.ndarray, int, float]:
        if not normalized_text:
            return np.empty(0, dtype=np.float32), 16000, 0.0
        t0 = time.perf_counter()
        generated = tts.generate(normalized_text, sid=0, speed=1.0)
        elapsed = time.perf_counter() - t0
        samples = np.asarray(generated.samples, dtype=np.float32).reshape(-1)
        sr = int(getattr(generated, "sample_rate", 16000) or 16000)
        return samples, sr, elapsed

    return synthesizer, normalizer, model_paths


def create_whisper_transcriber(
    whisper_model: str = "small",
    *,
    device: str = "cpu",
    compute_type: str | None = None,
) -> Callable[[Path], str]:
    """Create faster-whisper transcriber preferring local models/whisper-small."""
    from faster_whisper import WhisperModel

    model_id = whisper_model
    if whisper_model == "small":
        local_small = _resolve_repo_asset("models/whisper-small")
        if local_small is not None and local_small.is_dir():
            model_id = str(local_small)

    resolved_compute = compute_type or ("float16" if device == "cuda" else "default")
    try:
        whisper = WhisperModel(model_id, device=device, compute_type=resolved_compute)
    except ValueError:
        if compute_type is not None:
            raise
        whisper = WhisperModel(model_id, device=device, compute_type="float32")

    def transcribe(wav_path: Path) -> str:
        segs, _ = whisper.transcribe(str(wav_path), beam_size=3, vad_filter=False)
        return "".join(seg.text for seg in segs).strip()

    return transcribe


def run_evaluation(
    *,
    cases: Sequence[BenchmarkCase] | None = None,
    synthesizer: Callable[[str], tuple[np.ndarray, int, float]],
    transcriber: Callable[[Path], str],
    normalizer: Callable[[str], str],
    save_wavs_dir: Path | None = None,
    json_out: Path | None = None,
    model_label: str = "",
    duration_stats: dict[str, Any] | None = None,
    baseline: dict[str, Any] | None = None,
    min_avg_similarity: float = 0.92,
    max_severe_defect_sentences: int = 0,
    max_rtf: float = 0.15,
    baseline_zh_tolerance: float = 0.0,
    baseline_duration_tolerance: float = 0.01,
    converter=None,
    config_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run benchmark synthesis, Whisper ASR back-transcription, and gate evaluation."""
    eval_cases = list(BENCHMARK_CASES if cases is None else cases)
    conv = _get_t2s_converter(converter)

    temp_ctx = None
    if save_wavs_dir is not None:
        wav_dir = Path(save_wavs_dir)
        wav_dir.mkdir(parents=True, exist_ok=True)
    else:
        temp_ctx = tempfile.TemporaryDirectory(prefix="matcha_stability_eval_")
        wav_dir = Path(temp_ctx.name)

    utterances: list[dict[str, Any]] = []
    try:
        for case in eval_cases:
            norm_text = normalizer(case.text)
            samples, sr, synth_seconds = synthesizer(norm_text)
            samples_np = np.asarray(samples, dtype=np.float32).reshape(-1)
            audio_seconds = float(samples_np.size) / float(sr) if sr > 0 else 0.0

            wav_path = wav_dir / f"{case.id}.wav"
            pcm_i16 = (np.clip(samples_np, -1.0, 1.0) * 32767.0).astype(np.int16)
            sf.write(wav_path, pcm_i16, int(sr), subtype="PCM_16")

            recognized = transcriber(wav_path) if samples_np.size > 0 else ""
            rec = evaluate_utterance(
                case,
                normalized_text=norm_text,
                recognized_text=recognized,
                synth_seconds=synth_seconds,
                audio_seconds=audio_seconds,
                converter=conv,
            )
            if save_wavs_dir is not None:
                rec["wav"] = str(wav_path)
            utterances.append(rec)
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()

    summary, categories = summarize_utterances(utterances)
    gate = evaluate_stability_gate(
        summary,
        min_avg_similarity=min_avg_similarity,
        max_severe_defect_sentences=max_severe_defect_sentences,
        max_rtf=max_rtf,
        duration_stats=duration_stats,
        baseline=baseline,
        baseline_zh_tolerance=baseline_zh_tolerance,
        baseline_duration_tolerance=baseline_duration_tolerance,
    )

    report: dict[str, Any] = {
        "model": model_label,
        "config": dict(config_meta or {}),
        "summary": summary,
        "categories": categories,
        "duration_stats": duration_stats,
        "gate": gate,
        "utterances": utterances,
    }

    if json_out is not None:
        out_path = Path(json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return report


def _print_report_summary(report: dict[str, Any]) -> None:
    s = report["summary"]
    gate = report["gate"]
    print(f"=== Matcha-TTS Pronunciation Stability Evaluation ({report['model']}) ===")
    print(
        f"Sentences: {s['total_sentences']} | "
        f"Avg Similarity: {s['avg_similarity']:.4f} | "
        f"Zh Similarity: {s['zh_avg_similarity']:.4f}"
    )
    print(
        f"Severe Defects: {s['severe_defect_sentences']} "
        f"(stutters={s['stutter_sentences']}, skips={s['severe_skip_sentences']}) | "
        f"CPU RTF: {s['overall_rtf']:.4f}"
    )
    for cat, stats in report["categories"].items():
        print(
            f"  - {cat:16s} n={stats['count']:2d} "
            f"sim={stats['avg_similarity']:.4f} "
            f"defects={stats['severe_defect_sentences']} "
            f"rtf={stats['rtf']}"
        )
    if report.get("duration_stats"):
        d = report["duration_stats"]
        print(
            f"Duration w: >{d['max_frames_threshold']:.0f}f="
            f"{d['over_max_count']}/{d['total_tokens']} ({d['over_max_ratio']:.4%}), "
            f"non-punct <{d['min_non_punct_frames_threshold']:.1f}f="
            f"{d['under_min_non_punct_count']}/{d['non_punct_tokens']} "
            f"({d['under_min_non_punct_ratio']:.4%}), "
            f"max={d['max_duration_frames']:.2f}f"
        )
    status = "PASS" if gate["passed"] else f"FAIL ({', '.join(gate['failed_checks'])})"
    print(f"Gate Verdict: {status}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate Matcha-TTS ONNX pronunciation stability on the fixed 40-sentence "
            "stage benchmark using CPU sherpa-onnx + faster-whisper."
        )
    )
    parser.add_argument(
        "--model",
        default="models/tts/zh-tw-hsiaochen-edge",
        help="Matcha-TTS ONNX model directory or acoustic .onnx path.",
    )
    parser.add_argument(
        "--ckpt",
        type=Path,
        default=None,
        help="Optional PyTorch checkpoint (.pt/.bin) for predicted phoneme duration `w` inspection.",
    )
    parser.add_argument(
        "--baseline-json",
        type=Path,
        default=None,
        help="Optional baseline evaluation JSON (e.g. matcha-icefall-zh-en) for regression comparison.",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional output path to write the full structured JSON evaluation report.",
    )
    parser.add_argument(
        "--save-wavs",
        type=Path,
        default=None,
        help="Optional directory to save synthesized 16kHz PCM_16 WAV files for listening review.",
    )
    parser.add_argument(
        "--whisper-model",
        default="small",
        help="faster-whisper model name or local path (prefers models/whisper-small when 'small').",
    )
    parser.add_argument(
        "--whisper-device",
        default="cpu",
        choices=("cpu", "cuda", "auto"),
        help="Device for faster-whisper transcription (default: cpu).",
    )
    parser.add_argument(
        "--whisper-compute-type",
        default=None,
        help="Optional faster-whisper compute_type override (default: default on cpu, float16 on cuda).",
    )
    parser.add_argument("--num-threads", type=int, default=4, help="CPU threads for sherpa-onnx.")
    parser.add_argument("--noise-scale", type=float, default=0.667)
    parser.add_argument("--length-scale", type=float, default=1.0)
    parser.add_argument(
        "--max-num-sentences",
        type=int,
        default=0,
        help="sherpa-onnx max_num_sentences (default: 0 to avoid intra-sentence comma splitting).",
    )
    parser.add_argument("--min-avg-similarity", type=float, default=0.92)
    parser.add_argument("--max-rtf", type=float, default=0.15)
    parser.add_argument("--max-frames", type=float, default=30.0)
    parser.add_argument("--min-non-punct-frames", type=float, default=2.0)
    parser.add_argument("--baseline-zh-tolerance", type=float, default=0.0)
    parser.add_argument("--baseline-duration-tolerance", type=float, default=0.01)
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional limit on number of benchmark sentences (0 = all 40).",
    )
    parser.add_argument(
        "--torch-python",
        type=Path,
        default=None,
        help="Optional Python executable with torch+matcha for --ckpt inspection.",
    )
    parser.add_argument(
        "--no-fail-exit",
        action="store_true",
        help="Always exit with code 0 even if gate checks fail (useful for baseline collection).",
    )
    # Internal subprocess flags for isolated PyTorch duration inspection
    parser.add_argument("--_inspect-ckpt-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--_tokens", type=Path, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--_lexicon", type=Path, default=None, help=argparse.SUPPRESS)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args._inspect_ckpt_only:
        raw_stdin = sys.stdin.read().strip()
        if raw_stdin:
            payload = json.loads(raw_stdin)
            cases = [BenchmarkCase(**item) for item in payload["cases"]]
        else:
            cases = list(BENCHMARK_CASES[: args.limit] if args.limit > 0 else BENCHMARK_CASES)
        stats = _inspect_checkpoint_durations_in_process(
            args.ckpt,
            cases,
            tokens_path=args._tokens,
            lexicon_path=args._lexicon,
            max_frames=args.max_frames,
            min_non_punct_frames=args.min_non_punct_frames,
            length_scale=args.length_scale,
        )
        print(json.dumps(stats, ensure_ascii=False))
        return 0

    cases = list(BENCHMARK_CASES[: args.limit] if args.limit > 0 else BENCHMARK_CASES)

    synthesizer, normalizer, model_paths = create_sherpa_synthesizer(
        args.model,
        num_threads=args.num_threads,
        noise_scale=args.noise_scale,
        length_scale=args.length_scale,
        max_num_sentences=args.max_num_sentences,
    )
    transcriber = create_whisper_transcriber(
        args.whisper_model,
        device=args.whisper_device,
        compute_type=args.whisper_compute_type,
    )

    duration_stats = None
    if args.ckpt is not None:
        duration_stats = inspect_checkpoint_durations(
            args.ckpt,
            cases,
            tokens_path=model_paths.tokens,
            lexicon_path=model_paths.lexicon,
            max_frames=args.max_frames,
            min_non_punct_frames=args.min_non_punct_frames,
            length_scale=args.length_scale,
            torch_python=args.torch_python,
        )

    baseline = None
    if args.baseline_json is not None:
        baseline = json.loads(args.baseline_json.read_text(encoding="utf-8"))

    report = run_evaluation(
        cases=cases,
        synthesizer=synthesizer,
        transcriber=transcriber,
        normalizer=normalizer,
        save_wavs_dir=args.save_wavs,
        json_out=args.json_out,
        model_label=model_paths.display_id,
        duration_stats=duration_stats,
        baseline=baseline,
        min_avg_similarity=args.min_avg_similarity,
        max_rtf=args.max_rtf,
        baseline_zh_tolerance=args.baseline_zh_tolerance,
        baseline_duration_tolerance=args.baseline_duration_tolerance,
        config_meta={
            "model_dir": str(model_paths.model_dir),
            "acoustic_model": str(model_paths.acoustic_model),
            "provider": "cpu",
            "num_threads": args.num_threads,
            "noise_scale": args.noise_scale,
            "length_scale": args.length_scale,
            "max_num_sentences": args.max_num_sentences,
            "whisper_model": args.whisper_model,
            "whisper_device": args.whisper_device,
            "ckpt": str(args.ckpt) if args.ckpt else None,
        },
    )
    _print_report_summary(report)
    if args.no_fail_exit:
        return 0
    return 0 if report["gate"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
