# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path
import unittest
import warnings


ROOT = Path(__file__).resolve().parents[1]


def test_musetalk_has_reproducible_root_extra_and_funasr_is_removed():
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert "funasr" not in project
    assert 'musetalk = [\n    "nova-avatar-musetalk",\n]' in project
    assert 'nova-avatar-musetalk = { path = "src/avatars/musetalk", editable = true }' in project


class AvatarEnvironmentTests(unittest.TestCase):
    def test_pkg_resources_is_available_for_mmengine(self):
        """mmengine still imports pkg_resources in the MuseTalk environment."""
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                import pkg_resources  # noqa: F401
        except ModuleNotFoundError:
            self.fail(
                "MuseTalk environment requires pkg_resources via mmengine; "
                "install a setuptools version older than 82"
            )
