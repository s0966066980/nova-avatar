# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Regression tests ensuring prerecorded presentation is fully removed."""

from __future__ import annotations

import logging
from pathlib import Path

from src.config.loader import dict_to_config, load_config
from src.server.app import cleanup_legacy_prerecorded_dirs


def test_dict_to_config_silently_ignores_legacy_presentation_modes():
    cfg = dict_to_config(
        {
            "model": {
                "type": "musetalk",
                "avatar_id": "musetalk_avatar1",
                "presentation_modes": {"musetalk_avatar1": "prerecorded"},
            }
        }
    )
    assert cfg.model.type == "musetalk"
    assert cfg.model.avatar_id == "musetalk_avatar1"
    assert not hasattr(cfg.model, "presentation_modes")


def test_load_config_silently_ignores_legacy_presentation_modes(tmp_path, monkeypatch):
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        "model:\n"
        "  type: musetalk\n"
        "  avatar_id: demo_avatar\n"
        "  presentation_modes:\n"
        "    demo_avatar: prerecorded\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED", "0")

    cfg = load_config(str(cfg_file))

    assert cfg.model.type == "musetalk"
    assert cfg.model.avatar_id == "demo_avatar"
    assert not hasattr(cfg.model, "presentation_modes")


def test_cleanup_legacy_prerecorded_dirs_removes_only_real_prerecorded_subdirs(
    tmp_path: Path,
    caplog,
):
    avatars_root = tmp_path / "avatars"
    avatars_root.mkdir()

    # Real avatar dir with legacy prerecorded/ and regular assets
    avatar_dir = avatars_root / "alpha"
    (avatar_dir / "prerecorded" / "v1").mkdir(parents=True)
    (avatar_dir / "prerecorded" / "v1" / "idle.mp4").write_bytes(b"idle")
    (avatar_dir / "coords.pkl").write_bytes(b"coords")
    (avatar_dir / "full_imgs").mkdir()
    (avatar_dir / "full_imgs" / "0000.png").write_bytes(b"img")

    # Real avatar dir where prerecorded is a symlink to an external directory
    external_target = tmp_path / "external_prerecorded"
    external_target.mkdir()
    (external_target / "keep.mp4").write_bytes(b"keep")
    beta_dir = avatars_root / "beta"
    beta_dir.mkdir()
    (beta_dir / "prerecorded").symlink_to(external_target, target_is_directory=True)

    # Symlinked avatar directory pointing to an external dir containing prerecorded/
    external_avatar = tmp_path / "external_avatar"
    (external_avatar / "prerecorded").mkdir(parents=True)
    (external_avatar / "prerecorded" / "keep.mp4").write_bytes(b"keep")
    (avatars_root / "linked_avatar").symlink_to(external_avatar, target_is_directory=True)

    # .deleted archive directory must be skipped completely
    deleted_dir = avatars_root / ".deleted"
    (deleted_dir / "prerecorded").mkdir(parents=True)
    (deleted_dir / "prerecorded" / "keep.mp4").write_bytes(b"keep")
    (deleted_dir / "archived_avatar" / "prerecorded").mkdir(parents=True)
    (deleted_dir / "archived_avatar" / "prerecorded" / "keep.mp4").write_bytes(b"keep")

    with caplog.at_level(logging.INFO):
        removed = cleanup_legacy_prerecorded_dirs(root=avatars_root)

    assert removed == 1
    assert not (avatar_dir / "prerecorded").exists()
    assert (avatar_dir / "coords.pkl").is_file()
    assert (avatar_dir / "full_imgs" / "0000.png").is_file()

    # Symlinked prerecorded dir and its target stay intact
    assert (beta_dir / "prerecorded").is_symlink()
    assert (external_target / "keep.mp4").is_file()

    # Symlinked avatar dir and its prerecorded subdir stay intact
    assert (avatars_root / "linked_avatar").is_symlink()
    assert (external_avatar / "prerecorded" / "keep.mp4").is_file()

    # .deleted contents stay intact
    assert (deleted_dir / "prerecorded" / "keep.mp4").is_file()
    assert (deleted_dir / "archived_avatar" / "prerecorded" / "keep.mp4").is_file()


def test_cleanup_legacy_prerecorded_dirs_missing_root_is_noop(tmp_path: Path):
    missing = tmp_path / "does_not_exist"
    assert cleanup_legacy_prerecorded_dirs(root=missing) == 0
