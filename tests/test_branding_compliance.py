# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import json
import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OLD_BRAND = "Linly-Talker-Stream"
LEGACY_VISIBLE_BRAND = re.compile(r"\bLinly(?:[-_ ]Talker(?:[-_ ]Stream)?)?\b", re.IGNORECASE)


class BrandingComplianceTests(unittest.TestCase):
    def test_project_metadata_uses_nova_avatar(self):
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(project, r'(?m)^name = "nova-avatar"$')
        self.assertRegex(project, r'(?m)^version = "1\.0\.0"$')
        self.assertIn('{ name = "HongXian0903" }', project)
        self.assertIn(
            'Repository = "https://github.com/s0966066980/nova-avatar"',
            project,
        )

        package = json.loads((ROOT / "web/package.json").read_text(encoding="utf-8"))
        self.assertEqual(package["name"], "nova-avatar-web")
        self.assertEqual(package["author"], "HongXian0903")
        self.assertEqual(package["license"], "Apache-2.0")

    def test_legal_attribution_and_restrictions_are_present(self):
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
        third_party = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")

        self.assertIn("Apache License", license_text)
        for required in ("Kedreamix", OLD_BRAND, "LiveTalking", "Apache License"):
            self.assertIn(required, notice)
        self.assertIn("Copyright (c) 2024 Tencent Music Entertainment Group", third_party)
        self.assertRegex(third_party, r"Wav2Lip[\s\S]+Research / Non-commercial")
        self.assertRegex(third_party, r"Wav2Lip[\s\S]+not permitted")
        for required in (
            "Silero VAD",
            "CWA OpenData",
            "opendata.cwa.gov.tw",
            "BGE-M3",
            "Edge TTS",
            "Haystack",
            "Qdrant",
            "pypdf",
            "python-docx",
        ):
            self.assertIn(required, third_party)
        self.assertNotIn("RAGFlow", third_party)
        self.assertTrue((ROOT / "third_party/licenses/MuseTalk-LICENSE.txt").is_file())

    def test_user_visible_surfaces_do_not_show_old_brand(self):
        files = (
            "web/index.html",
            "web/stage.html",
            "web/answer-board.prototype.html",
            "web/board-interactive-test.html",
            "web/console-uiux-prototype.html",
            "web/src/App.vue",
            "web/src/components/InteractionPanel.vue",
            "web/src/components/SettingsPanel.vue",
            "web/src/locales/en-US.js",
            "web/src/locales/zh-TW.js",
            "config/prompt_en.txt",
        )
        for relative in files:
            text = (ROOT / relative).read_text(encoding="utf-8")
            text = re.sub(r"\A\s*<!--.*?-->\s*", "", text, count=1, flags=re.DOTALL)
            text = re.sub(
                r"\A(?:// (?:Derived from|Modified by)[^\n]*\n)+\s*",
                "",
                text,
            )
            text = "\n".join(
                line for line in text.splitlines() if "legacyStorageKey" not in line
            )
            with self.subTest(file=relative):
                self.assertNotRegex(text, LEGACY_VISIBLE_BRAND)

        self.assertRegex(
            (ROOT / "README.md").read_text(encoding="utf-8"),
            r"\A# Nova Avatar(?: \([^\n]+\))?\n",
        )
        self.assertIn("<title>Nova Avatar</title>", (ROOT / "web/index.html").read_text(encoding="utf-8"))

    def test_legacy_engines_and_zh_cn_locale_are_removed(self):
        removed_paths = (
            "src/avatars/wav2lip",
            "src/avatars/ernerf",
            "src/avatars/talkinggaussian",
            "src/avatars/ultralight",
            "src/asr/engines/funasr.py",
            "config/config_wav2lip.yaml",
            "config/config_ernerf.yaml",
            "config/config_talkinggaussian.yaml",
            "web/src/locales/zh-CN.js",
        )
        for rel in removed_paths:
            with self.subTest(removed=rel):
                target = ROOT / rel
                tracked = subprocess.run(
                    ["git", "ls-files", "--", rel],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if tracked.returncode == 0:
                    tracked_files = [line for line in tracked.stdout.splitlines() if line.strip()]
                    self.assertEqual(
                        tracked_files, [], f"Legacy tracked files still exist in {rel}: {tracked_files}"
                    )
                elif target.is_dir():
                    non_cache = [
                        p
                        for p in target.rglob("*")
                        if p.is_file() and "__pycache__" not in p.parts
                    ]
                    self.assertEqual(
                        non_cache, [], f"Legacy files still exist in {rel}: {non_cache}"
                    )
                else:
                    self.assertFalse(target.exists(), f"Legacy path still exists: {rel}")

        catalog = (ROOT / "src/avatars/catalog.py").read_text(encoding="utf-8")
        settings = (ROOT / "web/src/components/SettingsPanel.vue").read_text(encoding="utf-8")
        self.assertNotIn("wav2lip", catalog.lower())
        self.assertNotIn("wav2lip", settings.lower())

    def test_commercial_review_profile_and_audits_are_present(self):
        profile = (ROOT / "config/config_commercial.yaml").read_text(encoding="utf-8")
        stack = (ROOT / "docs/software-stack.md").read_text(encoding="utf-8")
        models_doc = (ROOT / "docs/models.md").read_text(encoding="utf-8")
        docs_readme = (ROOT / "docs/README.md").read_text(encoding="utf-8")
        checklist = (ROOT / "docs/commercial-release-checklist.md").read_text(encoding="utf-8")
        attribution_audit = (ROOT / "docs/source-attribution-audit.md").read_text(
            encoding="utf-8"
        )
        workflow = (ROOT / "docs/current-project-workflow.md").read_text(
            encoding="utf-8"
        )

        self.assertIn("type: musetalk", profile)
        self.assertIn("prerecorded", profile)
        self.assertIn("gemma-4-E2B_q4_0-it", profile)
        self.assertIn("Wav2Lip", stack)
        self.assertIn("Research / Non-commercial", stack)
        self.assertIn("Gemma-4-E2B", stack)
        self.assertIn("commercial-release-checklist.md", stack)
        self.assertIn("commercial-release-checklist.md", docs_readme)

        for required in (
            "內部 POC 試用",
            "對外商業銷售",
            "Blocking",
            "Edge TTS",
            "musetalk_1",
            "user_upload",
            "Gemma-4-E2B",
            "whisper-small",
            "TAESD",
            "MuseTalk",
            "Wav2Lip",
            "Silero VAD",
            "BGE-M3",
            "CWA OpenData",
        ):
            self.assertIn(required, checklist)

        for required in ("CWA OpenData", "Silero VAD", "BGE-M3", "Edge TTS", "musetalk_1", "Haystack", "Qdrant"):
            self.assertIn(required, models_doc)
        self.assertIn("knowledge.md", models_doc)
        self.assertNotIn("RAGFlow", models_doc)

        for required in ("Haystack", "Qdrant", "knowledge.md"):
            self.assertIn(required, stack)
        self.assertNotIn("RAGFlow", stack)

        for required in ("Haystack", "Qdrant"):
            self.assertIn(required, checklist)
        self.assertNotIn("RAGFlow", checklist)

        self.assertFalse((ROOT / "docs/ragflow.md").exists())
        self.assertTrue((ROOT / "docs/knowledge.md").is_file())
        self.assertIn("knowledge.md", docs_readme)
        self.assertIn("0022", docs_readme)

        adr_0013 = (ROOT / "docs/adr/0013-use-ragflow-for-retrieval-only.md").read_text(encoding="utf-8")
        adr_0022 = (ROOT / "docs/adr/0022-use-embedded-haystack-qdrant-knowledge.md").read_text(encoding="utf-8")
        context_doc = (ROOT / "CONTEXT.md").read_text(encoding="utf-8")
        self.assertIn("status: superseded by ADR-0022", adr_0013)
        self.assertIn("Haystack", adr_0022)
        self.assertIn("Qdrant", adr_0022)
        self.assertIn("strict_grounding", adr_0022)
        self.assertIn("**知識庫工作台**", context_doc)
        self.assertIn("**嵌入模型**", context_doc)
        self.assertIn("檢索服務代答、替換回答模型", context_doc)

        self.assertIn("src/avatars/musetalk/", attribution_audit)
        self.assertIn("src/knowledge/", attribution_audit)
        self.assertNotIn("src/ragflow/", attribution_audit)
        self.assertIn("清除過往工作項目", workflow)

    def test_ragflow_legacy_artifacts_removed_and_knowledge_docs_synced(self):
        removed_paths = (
            "src/ragflow",
            "src/server/routes/ragflow.py",
            "web/src/components/RagFlowSettings.vue",
            "integrations/ragflow",
            "config/ragflow.env.example",
            "tests/test_ragflow_integration.py",
            "scripts/ragflow.sh",
            "scripts/ragflow_arm64_assets.py",
            "scripts/ragflow_connection.py",
            "scripts/ragflow_embedding.sh",
            "scripts/ragflow_prepare.py",
            "scripts/ragflow_validate.py",
            "scripts/ragflow_warm_embedding.py",
            "scripts/build-jetson-ragflow.sh",
            "scripts/setup-ragflow-embedding.sh",
        )
        for rel in removed_paths:
            with self.subTest(removed=rel):
                target = ROOT / rel
                if target.is_dir():
                    non_cache = [
                        p
                        for p in target.rglob("*")
                        if p.is_file() and "__pycache__" not in p.parts
                    ]
                    self.assertEqual(
                        non_cache, [], f"Legacy RAGFlow files still exist in {rel}: {non_cache}"
                    )
                else:
                    self.assertFalse(target.exists(), f"Legacy RAGFlow path still exists: {rel}")

        ragflow_dir = ROOT / "src/ragflow"
        self.assertFalse((ragflow_dir / "client.py").exists())
        self.assertEqual(list(ragflow_dir.rglob("*.py")) if ragflow_dir.exists() else [], [])

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        architecture = (ROOT / "docs/architecture.md").read_text(encoding="utf-8")
        jetson_doc = (ROOT / "docs/jetson-orin.md").read_text(encoding="utf-8")
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        conftest = (ROOT / "tests/conftest.py").read_text(encoding="utf-8")

        for doc_name, text in (("README.md", readme), ("docs/architecture.md", architecture)):
            with self.subTest(doc=doc_name):
                self.assertNotIn("ragflow", text.lower())
                self.assertIn("Haystack", text)
                self.assertIn("Qdrant", text)
                self.assertIn("knowledge.md", text)
                self.assertIn("knowledge/", text)

        self.assertIn("src/knowledge/", architecture)
        self.assertIn("models/knowledge/", readme)
        self.assertIn("data/knowledge/", readme)
        self.assertIn("KnowledgeWorkbench.vue", readme)

        self.assertNotIn("NOVA_START_RAGFLOW", jetson_doc)
        self.assertNotIn("ragflow.sh", jetson_doc)
        self.assertNotIn("ragflow.md", jetson_doc)
        self.assertIn("Haystack", jetson_doc)
        self.assertIn("Qdrant", jetson_doc)
        self.assertIn("knowledge.md", jetson_doc)
        self.assertIn("-ngl 0", jetson_doc)

        self.assertNotIn("ragflow", pyproject.lower())
        self.assertNotIn("ragflow", conftest.lower())

    def test_jetson_branch_drops_x86_cu124_and_setup_env_script(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertNotIn("pytorch-cu124", pyproject)
        self.assertNotIn("platform_machine != 'aarch64'", pyproject)
        self.assertNotIn('platform_machine != "aarch64"', pyproject)
        for required in (
            "pytorch-cu130",
            "ctranslate2==4.8.2",
            "optree>=0.13",
            "vad =",
            "musetalk =",
        ):
            self.assertIn(required, pyproject)

        setup_env = ROOT / "scripts/setup-env.sh"
        self.assertFalse(setup_env.exists(), "x86-only scripts/setup-env.sh should be removed")
        tracked = subprocess.run(
            ["git", "ls-files", "--", "scripts/setup-env.sh"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if tracked.returncode == 0:
            self.assertEqual(tracked.stdout.strip(), "")

    def test_neural_tts_notices_and_docs_are_synced(self):
        third_party = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        models_doc = (ROOT / "docs/models.md").read_text(encoding="utf-8")
        checklist = (ROOT / "docs/commercial-release-checklist.md").read_text(encoding="utf-8")
        adr_0025 = (ROOT / "docs/adr/0025-neural-tts-chatterbox-and-bluemagpie.md").read_text(
            encoding="utf-8"
        )
        docs_readme = (ROOT / "docs/README.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        for required in (
            "resemble-ai/chatterbox",
            "MIT License",
            "resemble-perth",
            "OpenFormosa/BlueMagpie-TTS",
            "BlueMagpie-TTS-v2",
            "Apache-2.0",
            "Acceptable Use Policy",
            "hung_yi_lee",
        ):
            with self.subTest(third_party=required):
                self.assertIn(required, third_party)

        for required in (
            "Chatterbox",
            "multilingual",
            "turbo",
            "BlueMagpie-TTS",
            "v1",
            "v2",
            ".venv-neural-tts",
            "models/tts/voices/",
            "resemble-perth",
            "hung_yi_lee",
            "HF_TOKEN",
        ):
            with self.subTest(models_doc=required):
                self.assertIn(required, models_doc)

        for required in (
            "Chatterbox",
            "multilingual",
            "turbo",
            "BlueMagpie-TTS",
            "v1",
            "v2",
            "resemble-perth",
            "hung_yi_lee",
            "models/tts/voices/",
            "AUP",
        ):
            with self.subTest(checklist=required):
                self.assertIn(required, checklist)

        self.assertIn("status: accepted", adr_0025)
        for required in (
            ".venv-neural-tts",
            "torch==2.11.0+cu130",
            "chatterbox-tts==0.1.7",
            "bluemagpie-tts==0.1.0",
            "gated=auto",
            "HF_TOKEN",
            "RTF",
        ):
            with self.subTest(adr_0025=required):
                self.assertIn(required, adr_0025)

        self.assertNotIn("（proposed）", docs_readme)
        self.assertIn("0025", docs_readme)
        self.assertIn("Phase 1", docs_readme)

        for required in (
            "src/tts/router.py",
            "src/tts/voice_store.py",
            "scripts/ops/setup-neural-tts.sh",
            "scripts/ops/bench_neural_tts.py",
            "scripts/workers/chatterbox_worker.py",
            "scripts/workers/bluemagpie_worker.py",
            "models/tts/voices/",
            "Chatterbox",
            "BlueMagpie-TTS",
            "2026-12-18",
        ):
            with self.subTest(readme=required):
                self.assertIn(required, readme)


if __name__ == "__main__":
    unittest.main()
