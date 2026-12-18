# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/ops/check-integration.py"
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

    def test_commercial_profile_uses_the_supported_avatar_path(self):
        profile = ROOT / "config/config_commercial.yaml"
        raw = profile.read_text(encoding="utf-8").lower()
        for forbidden in ("wav2lip", "lfm2.5", "qwen3.5"):
            self.assertNotIn(forbidden, raw)

        with mock.patch.dict("os.environ", {"NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED": "0"}):
            cfg = integration_check.load_config(str(profile))
            self.assertEqual(cfg.model.type, "musetalk")
            self.assertNotEqual(cfg.model.type, "wav2lip")
            self.assertEqual(cfg.model.presentation_modes.get(cfg.model.avatar_id), "prerecorded")
            self.assertEqual(cfg.asr.type, "whisper")
            self.assertEqual(cfg.asr.model_size, "small")
            self.assertEqual(cfg.llm.provider, "llamacpp")
            self.assertEqual(cfg.llm.model, "gemma-4-E2B_q4_0-it")
            integration_check.check_commercial_profile()

    def test_required_project_contract_includes_legal_and_audit_artifacts(self):
        self.assertIn("NOTICE", integration_check.REQUIRED_FILES)
        self.assertIn("docs/source-attribution-audit.md", integration_check.REQUIRED_FILES)
        self.assertIn("docs/software-stack.md", integration_check.REQUIRED_FILES)
        self.assertIn("docs/models.md", integration_check.REQUIRED_FILES)
        self.assertIn("docs/commercial-release-checklist.md", integration_check.REQUIRED_FILES)
        for keyword in (
            "Haystack",
            "Qdrant",
            "pypdf",
            "python-docx",
            "BGE-M3",
            "resemble-ai/chatterbox",
            "resemble-perth",
            "OpenFormosa/BlueMagpie-TTS",
            "hung_yi_lee",
        ):
            self.assertIn(keyword, integration_check.REQUIRED_FILES["THIRD_PARTY_NOTICES.md"])
        integration_check.check_project_contract()

    def test_runtime_module_contract_covers_selected_optional_engines(self):
        self.assertNotIn("funasr", integration_check.RUNTIME_MODULES)
        self.assertEqual(integration_check.RUNTIME_MODULES["musetalk"], ("einops", "ffmpeg"))

    def test_check_commercial_profile_rejects_drifted_model_or_presentation(self):
        fake_cfg = SimpleNamespace(
            model=SimpleNamespace(
                type="musetalk",
                avatar_id="musetalk_avatar1",
                presentation_modes={},
            ),
            asr=SimpleNamespace(type="whisper", model_size="small"),
            llm=SimpleNamespace(provider="llamacpp", model="gemma-4-E2B_q4_0-it"),
        )
        with mock.patch.object(integration_check, "load_config", return_value=fake_cfg):
            with self.assertRaisesRegex(RuntimeError, "prerecorded"):
                integration_check.check_commercial_profile()

        fake_cfg.model.presentation_modes = {"musetalk_avatar1": "prerecorded"}
        fake_cfg.llm.model = "qwen3.5:4b"
        with mock.patch.object(integration_check, "load_config", return_value=fake_cfg):
            with self.assertRaisesRegex(RuntimeError, "gemma-4-E2B_q4_0-it"):
                integration_check.check_commercial_profile()

    def test_check_no_tracked_secrets_passes_on_repo(self):
        integration_check.check_no_tracked_secrets()

    def test_check_no_tracked_secrets_rejects_secret_files_and_keys(self):
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
            (root / "config").mkdir()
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
            (root / "config").mkdir(exist_ok=True)
            (root / "config/knowledge_settings.yaml").write_text("embedding:\n  model_id: bge-m3\n", encoding="utf-8")
            subprocess.run(["git", "add", "config/knowledge_settings.yaml"], cwd=root, check=True, capture_output=True)
            with self.assertRaisesRegex(RuntimeError, "knowledge_settings"):
                integration_check.check_no_tracked_secrets(root)

            subprocess.run(["git", "rm", "-f", "config/knowledge_settings.yaml"], cwd=root, check=True, capture_output=True)
            (root / ".env.docker.example").write_text("NOVA_HOST_ROOT=/srv/nova-avatar\n", encoding="utf-8")
            subprocess.run(["git", "add", ".env.docker.example"], cwd=root, check=True, capture_output=True)
            integration_check.check_no_tracked_secrets(root)

            (root / ".env.docker").write_text("NOVA_HOST_ROOT=/srv/nova-avatar\n", encoding="utf-8")
            subprocess.run(["git", "add", ".env.docker"], cwd=root, check=True, capture_output=True)
            with self.assertRaisesRegex(RuntimeError, r"\.env"):
                integration_check.check_no_tracked_secrets(root)

            subprocess.run(["git", "rm", "-f", ".env.docker"], cwd=root, check=True, capture_output=True)
            (root / "leaked.py").write_text('KEY = "-----BEGIN PRIVATE KEY-----"\n', encoding="utf-8")
            subprocess.run(["git", "add", "leaked.py"], cwd=root, check=True, capture_output=True)
            with self.assertRaisesRegex(RuntimeError, "API key|私鑰"):
                integration_check.check_no_tracked_secrets(root)


if __name__ == "__main__":
    unittest.main()
