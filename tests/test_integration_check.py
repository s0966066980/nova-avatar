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

    def test_runtime_module_contract_covers_selected_optional_engines(self):
        self.assertEqual(integration_check.RUNTIME_MODULES["musetalk"], ("diffusers",))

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

            subprocess.run(["git", "rm", "-f", "leaked.py"], cwd=root, check=True, capture_output=True)
            (root / "leaked.py").write_text('KEY = "nvapi-' + "x" * 64 + '"\n', encoding="utf-8")
            subprocess.run(["git", "add", "leaked.py"], cwd=root, check=True, capture_output=True)
            with self.assertRaisesRegex(RuntimeError, "API key"):
                integration_check.check_no_tracked_secrets(root)

    def test_gitignore_covers_credentials_and_their_backups(self):
        import subprocess

        secret = ["config/cwa.env", "config/cwa.env.bak", "config/llm_cloud.env.old", "config/llm_cloud.env.save",
                  "config/.llm_cloud.env.abc123.tmp", "config/google-tts-sa.json.bak",
                  "config/runtime_overrides.yaml.bak", "config/avatar_profiles.yaml.v1-1.bak",
                  "credentials.json", "client_secret_1.json", "token.json", "secrets.yaml", "id_rsa", "id_ed25519",
                  "cert.p12", "cert.pfx", "web/.npmrc", ".netrc", ".mcp.json", ".claude/settings.local.json"]
        # Only this repository's own files count, not the developer's global excludes.
        result = subprocess.run(
            ["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "-v", "--no-index",
             *secret, "config/google_tts.env.example"],
            cwd=ROOT, capture_output=True, text=True, check=False)
        ignored = {line.split("\t")[1] for line in result.stdout.splitlines()
                   if line.split(":")[0].endswith(".gitignore") and ":!" not in line.split("\t")[0]}
        self.assertEqual(ignored, set(secret))


if __name__ == "__main__":
    unittest.main()
