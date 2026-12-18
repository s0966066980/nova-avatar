# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for Phase 1 Neural TTS setup and benchmark scripts."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SETUP_SCRIPT = ROOT / "scripts" / "ops" / "setup-neural-tts.sh"
BENCH_SCRIPT = ROOT / "scripts" / "ops" / "bench_neural_tts.py"


def _load_bench_module():
    assert BENCH_SCRIPT.is_file()
    spec = importlib.util.spec_from_file_location("bench_neural_tts", BENCH_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_setup(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    merged.pop("NOVA_NEURAL_TTS_CPU_ONLY", None)
    merged.pop("NOVA_NEURAL_TTS_ARCH", None)
    if env:
        merged.update(env)
    return subprocess.run(
        ["bash", str(SETUP_SCRIPT), *args],
        cwd=ROOT,
        env=merged,
        capture_output=True,
        text=True,
        check=False,
    )


def test_gitignore_ignores_neural_tts_venvs() -> None:
    lines = {
        line.strip()
        for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    assert ".venv-neural-tts/" in lines
    assert ".venv-chatterbox/" in lines
    assert ".venv-bluemagpie/" in lines


def test_setup_script_default_aarch64_cuda_plan() -> None:
    assert SETUP_SCRIPT.is_file()
    assert os.access(SETUP_SCRIPT, os.X_OK)
    header = SETUP_SCRIPT.read_text(encoding="utf-8")[:300]
    assert "SPDX-License-Identifier: Apache-2.0" in header

    res = _run_setup(["--dry-run"], env={"NOVA_NEURAL_TTS_ARCH": "aarch64"})
    assert res.returncode == 0, res.stderr
    out = res.stdout
    assert ".venv-neural-tts" in out
    assert "--python 3.11" in out
    assert "https://download.pytorch.org/whl/cu130" in out
    assert "torch==2.11.0" in out
    assert "torchaudio==2.11.0" in out
    assert "fix-jetson-wheel-tags.py" in out
    assert "chatterbox-tts" in out
    assert "BlueMagpie-TTS" in out


def test_setup_script_split_mode_targets_separate_venvs() -> None:
    res = _run_setup(["--split", "--dry-run"], env={"NOVA_NEURAL_TTS_ARCH": "aarch64"})
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    chatterbox_lines = [line for line in lines if ".venv-chatterbox" in line]
    bluemagpie_lines = [line for line in lines if ".venv-bluemagpie" in line]
    assert chatterbox_lines
    assert bluemagpie_lines
    assert any("chatterbox-tts" in line for line in chatterbox_lines)
    assert any("BlueMagpie-TTS" in line for line in bluemagpie_lines)
    assert not any(".venv-neural-tts" in line for line in lines)


def test_setup_script_cpu_only_flag_and_env_override_cuda() -> None:
    for args, env in (
        (["--cpu-only", "--dry-run"], {"NOVA_NEURAL_TTS_ARCH": "aarch64"}),
        (["--dry-run"], {"NOVA_NEURAL_TTS_ARCH": "aarch64", "NOVA_NEURAL_TTS_CPU_ONLY": "1"}),
        (["--dry-run"], {"NOVA_NEURAL_TTS_ARCH": "x86_64"}),
    ):
        res = _run_setup(args, env=env)
        assert res.returncode == 0, res.stderr
        assert "https://download.pytorch.org/whl/cpu" in res.stdout
        assert "cu130" not in res.stdout
        assert "torch==2.11.0" not in res.stdout
        assert "fix-jetson-wheel-tags.py" not in res.stdout


def test_setup_script_rejects_unknown_option() -> None:
    res = _run_setup(["--not-a-real-flag"])
    assert res.returncode == 2
    assert "unknown option" in res.stderr.lower()


def test_bench_report_schema_metrics_and_16khz_wav_export(tmp_path: Path) -> None:
    bench = _load_bench_module()

    class FakeAdapter:
        def __init__(self, model_id: str, sample_rate: int = 24000) -> None:
            self.model_id = model_id
            self.sample_rate = sample_rate
            self.unloaded = False

        def synthesize(self, text: str):
            duration_s = 1.5 if len(text) <= 30 else 3.0
            samples = np.zeros(int(self.sample_rate * duration_s), dtype=np.float32)
            return bench.SynthesisOutput(
                audio=samples,
                sample_rate=self.sample_rate,
                ttfa_s=0.125,
            )

        def unload(self) -> None:
            self.unloaded = True

    snapshots = iter([
        (512.0, 1024.0),   # load peak
        (540.0, 1100.0),   # after short
        (560.0, 1150.0),   # after long
        (300.0, 64.0),     # post-unload
    ])

    report = bench.benchmark_models(
        models=["chatterbox-multilingual"],
        device="cpu",
        output_dir=tmp_path,
        save_wav=True,
        adapter_factory=lambda model_id, device, ref_wav: FakeAdapter(model_id, sample_rate=48000),
        memory_probe=lambda device: next(snapshots),
        env={},
    )

    assert report["schema_version"] == "1.0"
    assert len(report["results"]) == 1
    entry = report["results"][0]
    assert entry["model"] == "chatterbox-multilingual"
    assert entry["status"] == "ok"
    assert entry["device"] == "cpu"
    assert isinstance(entry["load_time_s"], float)
    assert entry["peak_rss_mb"] == 560.0
    assert entry["peak_vram_mb"] == 1150.0
    assert entry["post_unload_rss_mb"] == 300.0
    assert entry["post_unload_vram_mb"] == 64.0

    for key in ("short_20", "long_60"):
        case = entry[key]
        assert case["chars"] > 0
        assert case["audio_duration_s"] > 0
        assert case["synth_time_s"] >= 0
        assert case["rtf"] >= 0
        assert case["ttfa_s"] == 0.125
        wav_path = Path(case["wav_path"])
        assert wav_path.is_file()
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getframerate() == 16000
            assert wf.getnchannels() == 1

    md = bench.render_markdown_report(report)
    assert "chatterbox-multilingual" in md
    assert "Peak RSS" in md
    assert "Post-Unload" in md


def test_bench_handles_missing_hf_token_and_gated_auth_gracefully(tmp_path: Path) -> None:
    bench = _load_bench_module()

    class FakeAdapter:
        sample_rate = 24000

        def synthesize(self, text: str):
            return bench.SynthesisOutput(
                audio=np.zeros(24000, dtype=np.float32),
                sample_rate=24000,
                ttfa_s=0.05,
            )

        def unload(self) -> None:
            pass

    called_models: list[str] = []

    def factory(model_id: str, device: str, ref_wav):
        called_models.append(model_id)
        return FakeAdapter()

    report_no_token = bench.benchmark_models(
        models=["bluemagpie-v1", "bluemagpie-v2"],
        device="cpu",
        adapter_factory=factory,
        memory_probe=lambda device: (100.0, 0.0),
        env={},
    )
    assert called_models == ["bluemagpie-v1"]
    by_model = {row["model"]: row for row in report_no_token["results"]}
    assert by_model["bluemagpie-v1"]["status"] == "ok"
    assert by_model["bluemagpie-v2"]["status"] == "skipped_auth"
    assert "HF_TOKEN" in by_model["bluemagpie-v2"]["reason"]
    assert "BlueMagpie-TTS-v2" in by_model["bluemagpie-v2"]["reason"]

    def failing_factory(model_id: str, device: str, ref_wav):
        raise RuntimeError("401 Client Error: Access to gated repo OpenFormosa/BlueMagpie-TTS-v2 is restricted")

    report_401 = bench.benchmark_models(
        models=["bluemagpie-v2"],
        device="cpu",
        adapter_factory=failing_factory,
        memory_probe=lambda device: (100.0, 0.0),
        env={"HF_TOKEN": "hf_invalid"},
    )
    assert report_401["results"][0]["status"] == "skipped_auth"
    assert "401" in report_401["results"][0]["reason"]


def test_bench_cli_writes_json_and_md_reports_when_gated_skipped(tmp_path: Path) -> None:
    env = os.environ.copy()
    env.pop("HF_TOKEN", None)
    env.pop("HUGGING_FACE_HUB_TOKEN", None)
    env["HOME"] = str(tmp_path / "empty_home")
    Path(env["HOME"]).mkdir(parents=True, exist_ok=True)

    res = subprocess.run(
        [
            sys.executable,
            str(BENCH_SCRIPT),
            "--models",
            "bluemagpie-v2",
            "--device",
            "cpu",
            "--output-dir",
            str(tmp_path / "out"),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    json_path = tmp_path / "out" / "bench-report.json"
    md_path = tmp_path / "out" / "bench-report.md"
    assert json_path.is_file()
    assert md_path.is_file()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["results"][0]["model"] == "bluemagpie-v2"
    assert payload["results"][0]["status"] == "skipped_auth"
    assert "skipped_auth" in md_path.read_text(encoding="utf-8")
