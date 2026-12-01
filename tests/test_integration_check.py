# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import importlib.util
from pathlib import Path
import unittest
import pytest

pytestmark = pytest.mark.governance


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check-integration.py"
SPEC = importlib.util.spec_from_file_location("integration_check", SCRIPT)
integration_check = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(integration_check)


class IntegrationCheckTests(unittest.TestCase):
    def test_parse_args_defaults_to_the_offline_check(self):
        args = integration_check.parse_args([])
        self.assertIsNone(args.config)
        self.assertFalse(args.smoke)
        self.assertIsNone(args.output)

    def test_required_project_contract_includes_legal_and_audit_artifacts(self):
        self.assertIn("NOTICE", integration_check.REQUIRED_FILES)
        notices = integration_check.REQUIRED_FILES["THIRD_PARTY_NOTICES.md"]
        self.assertIn("Source attribution audit", notices)
        self.assertIn("Software stack", notices)

    def test_notice_audit_requires_the_matcha_voice_model_entries(self):
        notices = integration_check.REQUIRED_FILES["THIRD_PARTY_NOTICES.md"]
        for text in ("sherpa-onnx", "dengcunqin/matcha_tts_zh_en_20251010", "zh-tw-hsiaochen-edge"):
            self.assertIn(text, notices)
        self.assertIn("SHA-256", integration_check.REQUIRED_FILES["services/tts/README.md"])

    def test_runtime_module_contract_covers_selected_optional_engines(self):
        self.assertEqual(integration_check.RUNTIME_MODULES["musetalk"], ("einops", "ffmpeg"))

    def test_check_no_tracked_secrets_passes_on_repo(self):
        integration_check.check_no_tracked_secrets()

    def test_check_no_tracked_secrets_rejects_secret_files_and_keys(self):
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)

            # .env.example templates must be allowed
            (root / "config").mkdir()
            (root / "config/google_tts.env.example").write_text(
                "NOVA_GOOGLE_TTS_CREDENTIALS=\nNOVA_GOOGLE_TTS_API_KEY=\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "config/google_tts.env.example"], cwd=root, check=True, capture_output=True)
            integration_check.check_no_tracked_secrets(root)

            (root / "config/google_tts.env").write_text("NOVA_GOOGLE_TTS_CREDENTIALS=x.json\n", encoding="utf-8")
            subprocess.run(["git", "add", "config/google_tts.env"], cwd=root, check=True, capture_output=True)
            with self.assertRaisesRegex(RuntimeError, r"\.env"):
                integration_check.check_no_tracked_secrets(root)

            subprocess.run(["git", "rm", "-f", "config/google_tts.env"], cwd=root, check=True, capture_output=True)
            (root / "config").mkdir(exist_ok=True)
            (root / "config/google-sa.json").write_text("{}", encoding="utf-8")
            subprocess.run(["git", "add", "config/google-sa.json"], cwd=root, check=True, capture_output=True)
            with self.assertRaisesRegex(RuntimeError, "JSON"):
                integration_check.check_no_tracked_secrets(root)

            subprocess.run(["git", "rm", "-f", "config/google-sa.json"], cwd=root, check=True, capture_output=True)
            (root / "my_service-account.json").write_text("{}", encoding="utf-8")
            subprocess.run(["git", "add", "my_service-account.json"], cwd=root, check=True, capture_output=True)
            with self.assertRaisesRegex(RuntimeError, "憑證檔案"):
                integration_check.check_no_tracked_secrets(root)

            subprocess.run(["git", "rm", "-f", "my_service-account.json"], cwd=root, check=True, capture_output=True)
            (root / "leaked.py").write_text('KEY = "-----BEGIN PRIVATE KEY-----"\n', encoding="utf-8")
            subprocess.run(["git", "add", "leaked.py"], cwd=root, check=True, capture_output=True)
            with self.assertRaisesRegex(RuntimeError, "API key|私鑰"):
                integration_check.check_no_tracked_secrets(root)


if __name__ == "__main__":
    unittest.main()
