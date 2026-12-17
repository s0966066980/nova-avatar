# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""scripts/ops/prune-trash.py lists by default and deletes only with --yes."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ops" / "prune-trash.py"


def _module():
    spec = importlib.util.spec_from_file_location("prune_trash_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _bins(tmp_path: Path) -> None:
    (tmp_path / "data/tts/training/.deleted/edge-1").mkdir(parents=True)
    (tmp_path / "data/tts/training/.deleted/edge-1/clip.wav").write_bytes(b"x" * 10)
    (tmp_path / "models/tts/.deleted/voice-1").mkdir(parents=True)
    (tmp_path / "data/avatars/musetalk_1").mkdir(parents=True)


def test_every_recycle_bin_under_data_and_models_is_found(tmp_path):
    _bins(tmp_path)
    found = _module().trash_roots(tmp_path)
    assert [p.relative_to(tmp_path).as_posix() for p in found] == [
        "data/tts/training/.deleted",
        "models/tts/.deleted",
    ]


def test_a_dry_run_and_a_recent_entry_delete_nothing(tmp_path, capsys):
    _bins(tmp_path)
    module = _module()
    assert module.main(["--days", "0"], root=tmp_path) == 0
    assert "would delete" in capsys.readouterr().out
    assert module.main(["--days", "30", "--yes"], root=tmp_path) == 0
    assert (tmp_path / "models/tts/.deleted/voice-1").exists()
    assert (tmp_path / "data/avatars/musetalk_1").exists()


def test_yes_removes_expired_entries_only_from_recycle_bins(tmp_path, monkeypatch):
    _bins(tmp_path)
    module = _module()
    monkeypatch.setattr(
        module,
        "expired_trash_entries",
        lambda trash, days, now=None: sorted(trash.iterdir()),
    )
    module.main(["--yes"], root=tmp_path)
    assert not (tmp_path / "models/tts/.deleted/voice-1").exists()
    assert not (tmp_path / "data/tts/training/.deleted/edge-1").exists()
    assert (tmp_path / "data/avatars/musetalk_1").exists()
