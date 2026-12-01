# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for Matcha-TTS 40-sentence stability benchmark & gate evaluator."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
EVAL_MODULE_PATH = REPO_ROOT / "tools" / "tts-distill" / "eval_stability.py"


def _load_eval_module():
    spec = importlib.util.spec_from_file_location("eval_stability", EVAL_MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["eval_stability"] = module
    spec.loader.exec_module(module)
    return module


def test_benchmark_dataset_has_40_cases_with_exact_category_counts():
    mod = _load_eval_module()
    cases = mod.get_benchmark_cases()

    assert len(cases) == 40
    assert len({c.id for c in cases}) == 40
    assert len({c.text for c in cases}) == 40

    counts: dict[str, int] = {}
    for case in cases:
        assert case.id.strip()
        assert case.text.strip()
        counts[case.category] = counts.get(case.category, 0) + 1

    assert counts == {
        "zh_long_punct": 12,
        "zh_en_mixed": 10,
        "numbers_dates": 8,
        "short_fragments": 10,
    }


def test_benchmark_dataset_covers_domain_and_regression_requirements():
    mod = _load_eval_module()
    cases = mod.get_benchmark_cases()
    by_cat: dict[str, list[str]] = {}
    for case in cases:
        by_cat.setdefault(case.category, []).append(case.text)

    zh_long = " ".join(by_cat["zh_long_punct"])
    for punct in ("，", "、", "？", "！"):
        assert punct in zh_long, f"Expected punctuation {punct!r} in zh_long_punct"
    # Known regression phrases/tokens from Matcha-TTS stutter reports
    assert "天氣" in zh_long
    assert "門" in zh_long
    assert "即時" in zh_long

    zh_en = " ".join(by_cat["zh_en_mixed"])
    for term in ("Nova Avatar", "WebRTC", "API", "GPU"):
        assert term in zh_en, f"Expected bilingual term {term!r} in zh_en_mixed"

    nums = " ".join(by_cat["numbers_dates"])
    assert re.search(r"\d{4}年", nums)
    assert re.search(r"\d{1,2}:\d{2}", nums)
    assert "%" in nums
    assert "度" in nums

    for text in by_cat["short_fragments"]:
        content_chars = re.sub(r"[\s，。、？！：；,.!?:;]", "", text)
        assert 5 <= len(content_chars) <= 12, (
            f"short_fragment {text!r} has {len(content_chars)} content chars, expected 5..12"
        )


def test_detect_stutters_catches_unexpected_single_char_and_bigram_repeats():
    mod = _load_eval_module()

    single = mod.detect_stutters("請從正門入場", "請從正門門入場")
    assert len(single) >= 1
    assert any("门门" in s or "門門" in s for s in single)

    bigram = mod.detect_stutters("今天天氣預報顯示有雨", "今天天氣天氣預報顯示有雨")
    assert len(bigram) >= 1
    assert any("天气天气" in s or "天氣天氣" in s for s in bigram)

    word = mod.detect_stutters("歡迎使用 Nova Avatar 系統", "歡迎使用 Nova Nova Avatar 系統")
    assert len(word) >= 1
    assert any("nova nova" in s for s in word)


def test_detect_stutters_ignores_expected_repeats_and_english_double_letters():
    mod = _load_eval_module()

    # Traditional expected vs Simplified Whisper output with legitimate reduplication
    assert mod.detect_stutters("謝謝您的耐心等候。", "谢谢您的耐心等候。") == []
    assert mod.detect_stutters("我們討論討論這件事。", "我们讨论讨论这件事。") == []
    # English internal double letters & numeric zeros must not trigger false positives
    assert (
        mod.detect_stutters(
            "使用 Gemma 與 TTS 模型，票價 200 元。",
            "使用 Gemma 与 TTS 模型，票价 200 元。",
        )
        == []
    )
    # Numeric zero pairs in times ("09:00" -> "零九零零") must not false-positive, while true excess still triggers
    assert (
        mod.detect_stutters(
            "接駁車從早上 09:00 營運至晚間 21:15。",
            "接驳车从早上零九零零营运至晚间二十一十五。",
        )
        == []
    )
    assert len(
        mod.detect_stutters(
            "接駁車從早上 09:00 營運至晚間 21:15。",
            "接驳车从早上零零九零零营运至晚间二十一十五。",
        )
    ) >= 1

    # Excessive repetition beyond expected (2 -> 3) must still be caught
    excess = mod.detect_stutters("謝謝您的幫忙", "謝謝謝您的幫忙")
    assert len(excess) >= 1


def test_detect_severe_skips_flags_contiguous_deletions_of_two_or_more_chars():
    mod = _load_eval_module()

    skips = mod.detect_severe_skips("今天台北天氣晴朗舒適", "今天台北舒適")
    assert skips == ["天气晴朗"]

    empty_skips = mod.detect_severe_skips("好的，沒問題。", "")
    assert empty_skips == ["好的没问题"]


def test_detect_severe_skips_ignores_single_char_deletions_and_ts_variants():
    mod = _load_eval_module()

    assert mod.detect_severe_skips("歡迎光臨，請直接從正門入場。", "欢迎光临请直接从正门入场") == []
    # Single character missing -> not severe (< 2 consecutive chars)
    assert mod.detect_severe_skips("今天台北天氣晴朗", "今天台北天晴朗") == []
    # Two separated single-char deletions -> not consecutive >= 2
    assert mod.detect_severe_skips("今天台北天氣晴朗適合出門", "今天台北天晴朗適出門") == []


def test_similarity_ratio_handles_traditional_simplified_and_empty_inputs():
    mod = _load_eval_module()

    assert mod.similarity_ratio("歡迎使用 Nova Avatar！", "欢迎使用 nova avatar") == pytest.approx(1.0)
    assert mod.similarity_ratio("測試語句", "") == 0.0
    score = mod.similarity_ratio("今天台北天氣晴朗", "今天台北天氣陰雨")
    assert 0.70 <= score <= 0.80


def test_summarize_duration_anomalies_separates_punctuation_from_phonemes():
    mod = _load_eval_module()

    token_durations = [
        ("", 0.0),         # pad -> ignored
        ("tian1", 12.0),   # normal
        ("qi4", 35.5),     # > 30 frames (stutter risk)
        (",", 1.1),        # punctuation < 2.0 -> NOT counted as under_min_non_punct
        (" ", 0.8),        # space < 2.0 -> NOT counted as under_min_non_punct
        ("men2", 1.4),     # non-punct < 2.0 (skip risk)
        ("ru4", 8.0),      # normal
        ("chang3", 10.0),  # normal
    ]
    stats = mod.summarize_duration_anomalies(token_durations)

    assert stats["total_tokens"] == 7
    assert stats["non_punct_tokens"] == 5
    assert stats["over_max_count"] == 1
    assert stats["over_max_ratio"] == pytest.approx(1 / 7)
    assert stats["under_min_non_punct_count"] == 1
    assert stats["under_min_non_punct_ratio"] == pytest.approx(1 / 5)
    assert stats["max_duration_frames"] == pytest.approx(35.5)
    assert stats["min_non_punct_duration_frames"] == pytest.approx(1.4)


def test_evaluate_stability_gate_enforces_all_hard_thresholds():
    mod = _load_eval_module()

    passing_summary = {
        "avg_similarity": 0.945,
        "zh_avg_similarity": 0.955,
        "severe_defect_sentences": 0,
        "stutter_sentences": 0,
        "severe_skip_sentences": 0,
        "overall_rtf": 0.085,
    }
    res_ok = mod.evaluate_stability_gate(passing_summary)
    assert res_ok["passed"] is True
    assert res_ok["failed_checks"] == []

    # Low similarity fails
    res_sim = mod.evaluate_stability_gate({**passing_summary, "avg_similarity": 0.919})
    assert res_sim["passed"] is False
    assert "avg_similarity" in res_sim["failed_checks"]

    # Any severe stutter/skip fails
    res_defect = mod.evaluate_stability_gate(
        {**passing_summary, "severe_defect_sentences": 1, "stutter_sentences": 1}
    )
    assert res_defect["passed"] is False
    assert "severe_defect_sentences" in res_defect["failed_checks"]

    # Slow RTF fails
    res_rtf = mod.evaluate_stability_gate({**passing_summary, "overall_rtf": 0.16})
    assert res_rtf["passed"] is False
    assert "rtf" in res_rtf["failed_checks"]


def test_evaluate_stability_gate_compares_optional_baseline_zh_and_duration():
    mod = _load_eval_module()

    baseline = {
        "summary": {
            "avg_similarity": 0.94,
            "zh_avg_similarity": 0.95,
            "severe_defect_sentences": 0,
            "overall_rtf": 0.08,
        },
        "duration_stats": {
            "over_max_ratio": 0.005,
            "under_min_non_punct_ratio": 0.01,
        },
    }
    candidate_summary = {
        "avg_similarity": 0.95,
        "zh_avg_similarity": 0.952,
        "severe_defect_sentences": 0,
        "overall_rtf": 0.09,
    }
    good_durations = {
        "over_max_ratio": 0.008,
        "under_min_non_punct_ratio": 0.015,
    }
    res_pass = mod.evaluate_stability_gate(
        candidate_summary,
        duration_stats=good_durations,
        baseline=baseline,
    )
    assert res_pass["passed"] is True
    assert res_pass["checks"]["baseline_zh_similarity"]["passed"] is True
    assert res_pass["checks"]["baseline_duration_over_max"]["passed"] is True
    assert res_pass["checks"]["baseline_duration_under_min"]["passed"] is True

    # Candidate Zh worse than baseline Zh -> fails
    res_zh_fail = mod.evaluate_stability_gate(
        {**candidate_summary, "zh_avg_similarity": 0.93},
        duration_stats=good_durations,
        baseline=baseline,
    )
    assert res_zh_fail["passed"] is False
    assert "baseline_zh_similarity" in res_zh_fail["failed_checks"]

    # Candidate extreme duration ratio much worse than baseline -> fails
    res_dur_fail = mod.evaluate_stability_gate(
        candidate_summary,
        duration_stats={"over_max_ratio": 0.05, "under_min_non_punct_ratio": 0.08},
        baseline=baseline,
    )
    assert res_dur_fail["passed"] is False
    assert "baseline_duration_over_max" in res_dur_fail["failed_checks"]
    assert "baseline_duration_under_min" in res_dur_fail["failed_checks"]


def test_run_evaluation_writes_json_report_and_wavs_with_injected_backends(tmp_path):
    import json
    import numpy as np
    import soundfile as sf

    mod = _load_eval_module()
    cases = mod.get_benchmark_cases()[:4]
    wav_dir = tmp_path / "wavs"
    json_out = tmp_path / "report.json"

    def fake_synth(text: str) -> tuple[np.ndarray, int, float]:
        # 2.0s of non-silent audio synthesized in 0.10s -> RTF = 0.05
        samples = np.full(32000, 0.05, dtype=np.float32)
        return samples, 16000, 0.10

    recognized_map = {case.id: case.text for case in cases}

    def fake_transcribe(wav_path: Path) -> str:
        return recognized_map[wav_path.stem]

    report = mod.run_evaluation(
        cases=cases,
        synthesizer=fake_synth,
        transcriber=fake_transcribe,
        normalizer=lambda text: text,
        save_wavs_dir=wav_dir,
        json_out=json_out,
        model_label="fake-model",
    )

    assert report["gate"]["passed"] is True
    assert report["summary"]["total_sentences"] == 4
    assert report["summary"]["avg_similarity"] == pytest.approx(1.0)
    assert report["summary"]["severe_defect_sentences"] == 0
    assert report["summary"]["overall_rtf"] == pytest.approx(0.05)

    assert json_out.is_file()
    saved = json.loads(json_out.read_text(encoding="utf-8"))
    assert saved["gate"]["passed"] is True
    assert len(saved["utterances"]) == 4

    for case in cases:
        wav_path = wav_dir / f"{case.id}.wav"
        assert wav_path.is_file()
        data, sr = sf.read(wav_path, dtype="float32")
        assert sr == 16000
        assert len(data) == 32000


def test_run_evaluation_fails_gate_when_stutter_occurs(tmp_path):
    import numpy as np

    mod = _load_eval_module()
    cases = mod.get_benchmark_cases()[:2]

    def fake_synth(_text: str) -> tuple[np.ndarray, int, float]:
        return np.full(16000, 0.05, dtype=np.float32), 16000, 0.05

    def fake_transcribe(wav_path: Path) -> str:
        if wav_path.stem == cases[1].id:
            return cases[1].text.replace("門", "門門", 1)
        return cases[0].text

    report = mod.run_evaluation(
        cases=cases,
        synthesizer=fake_synth,
        transcriber=fake_transcribe,
        normalizer=lambda text: text,
        model_label="stutter-model",
    )

    assert report["gate"]["passed"] is False
    assert report["summary"]["stutter_sentences"] == 1
    assert report["summary"]["severe_defect_sentences"] == 1
    assert "severe_defect_sentences" in report["gate"]["failed_checks"]


def test_cli_help_exits_zero_and_lists_expected_flags():
    import subprocess

    proc = subprocess.run(
        [sys.executable, str(EVAL_MODULE_PATH), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    for flag in ("--model", "--ckpt", "--baseline-json", "--json-out", "--save-wavs"):
        assert flag in proc.stdout


def test_inspect_checkpoint_durations_normalizes_text_like_onnx_inference(tmp_path, monkeypatch):
    import math
    import torch

    mod = _load_eval_module()

    tokens_path = tmp_path / "tokens.txt"
    tokens_path.write_text(
        "\n".join(
            [
                "<pad> 0",
                ", 1",
                ". 2",
                "bai3 10",
                "fen1 11",
                "zhi1 12",
                "she4 13",
                "shi4 14",
                "du4 15",
                "zhun3 16",
                "que4 17",
                "you3 18",
                "yong4 19",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    lexicon_path = tmp_path / "lexicon.txt"
    lexicon_path.write_text(
        "\n".join(
            [
                "百分之 bai3 fen1 zhi1",
                "摄氏度 she4 shi4 du4",
                "准确 zhun3 que4",
                "有用 you3 yong4",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    seen_ids: list[list[int]] = []

    class _FakeEncoder(torch.nn.Module):
        def forward(self, x, x_lengths, spks=None):
            del x_lengths, spks
            seen_ids.append(x[0].tolist())
            bsz, seq_len = x.shape
            mu_x = torch.zeros(bsz, 80, seq_len)
            logw = torch.full((bsz, 1, seq_len), math.log(8.0))
            x_mask = torch.ones((bsz, 1, seq_len))
            return mu_x, logw, x_mask

    class _FakeModel(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.encoder = _FakeEncoder()

    import matcha_arch

    monkeypatch.setattr(matcha_arch, "load_sherpa_checkpoint", lambda _p: _FakeModel())

    case = mod.BenchmarkCase("norm_01", "numbers_dates", "40%，26℃，準確、有用。")
    stats = mod._inspect_checkpoint_durations_in_process(
        tmp_path / "dummy.pt",
        [case],
        tokens_path=tokens_path,
        lexicon_path=lexicon_path,
    )

    assert len(seen_ids) == 1
    # % -> 百分之 (10, 11, 12), ℃ -> 摄氏度 (13, 14, 15), 準確、有用 -> 准确有用 (16, 17, 18, 19)
    assert seen_ids[0] == [10, 11, 12, 1, 13, 14, 15, 1, 16, 17, 18, 19, 2]
    assert stats["total_tokens"] == 13
    assert stats["non_punct_tokens"] == 10
    assert stats["over_max_count"] == 0
    assert stats["under_min_non_punct_count"] == 0
