# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Contract tests for Jetson Docker Compose deployment, scripts, and lifecycle boundaries."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _normalize_volume(entry: object) -> tuple[str, str, bool]:
    """Return (source, target, read_only) for short or long Compose volume syntax."""
    if isinstance(entry, str):
        match = re.match(r"^(?P<source>.+):(?P<target>/[^:]+)(?::(?P<mode>ro|rw))?$", entry)
        assert match is not None, f"Unexpected volume mount format: {entry!r}"
        return (
            match.group("source"),
            match.group("target"),
            (match.group("mode") or "rw") == "ro",
        )
    if isinstance(entry, dict):
        return (
            str(entry.get("source", "")),
            str(entry.get("target", "")),
            bool(entry.get("read_only", False)),
        )
    raise AssertionError(f"Unsupported volume entry type: {entry!r}")


@pytest.mark.governance
def test_dockerignore_excludes_weights_state_and_secrets():
    dockerignore = ROOT / ".dockerignore"
    assert dockerignore.is_file(), ".dockerignore must exist"
    entries = {
        line.strip()
        for line in dockerignore.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for required in (
        "models/",
        "llama/",
        "data/",
        ".local/",
        ".venv*",
        "config/*.env",
        "ssl_certs/",
        ".env.docker",
    ):
        assert required in entries, f".dockerignore missing required entry: {required}"


@pytest.mark.governance
def test_dockerfile_defines_dual_targets_and_decoupled_env_without_home_paths():
    dockerfile = ROOT / "Dockerfile"
    assert dockerfile.is_file(), "Dockerfile must exist"
    text = dockerfile.read_text(encoding="utf-8")

    assert "AS runtime-core" in text
    assert "AS runtime-realtime" in text
    assert "NOVA_AVATAR_STATE_DIR" in text
    assert "NOVA_AVATAR_SECRETS_DIR" in text
    assert "NOVA_AVATAR_CACHE_DIR" in text
    assert "/home/" not in text


@pytest.mark.governance
def test_compose_and_env_example_enforce_single_container_and_lifecycle_mounts():
    compose_path = ROOT / "compose.yaml"
    env_example = ROOT / ".env.docker.example"
    assert compose_path.is_file(), "compose.yaml must exist"
    assert env_example.is_file(), ".env.docker.example must exist"

    compose_text = compose_path.read_text(encoding="utf-8")
    env_text = env_example.read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in compose_text
    assert "SPDX-License-Identifier: Apache-2.0" in env_text

    for key in ("NOVA_IMAGE", "NOVA_CONFIG_FILE", "NOVA_HOST_ROOT"):
        assert f"{key}=" in env_text, f".env.docker.example missing {key}"

    data = yaml.safe_load(compose_text)
    services = data.get("services")
    assert isinstance(services, dict)
    assert list(services.keys()) == ["nova-avatar"], "Compose must define only a single core service"

    svc = services["nova-avatar"]
    assert svc.get("network_mode") == "host"
    assert svc.get("restart") == "unless-stopped"
    assert svc.get("stop_grace_period") == "30s"
    assert svc.get("init") is True
    assert svc.get("runtime") == "nvidia"

    healthcheck = svc.get("healthcheck")
    assert isinstance(healthcheck, dict)
    hc_test = healthcheck.get("test")
    hc_str = " ".join(hc_test) if isinstance(hc_test, list) else str(hc_test)
    assert "8010/health" in hc_str
    assert "-k" in hc_str or "--insecure" in hc_str

    expected_mounts = {
        "/app/models": ("models", True),
        "/app/llama": ("llama", True),
        "/app/.cache/jetson": ("cache", False),
        "/app/data": ("data", False),
        "/app/state": ("state", False),
        "/app/secrets": ("secrets", True),
        "/app/ssl_certs": ("ssl_certs", True),
    }
    actual_mounts = {}
    for vol in svc.get("volumes", []):
        source, target, read_only = _normalize_volume(vol)
        actual_mounts[target] = (source, read_only)

    assert "/app/config" not in actual_mounts, "Must never mount whole /app/config directory"
    assert set(actual_mounts.keys()) == set(expected_mounts.keys())
    for target, (subdir, expected_ro) in expected_mounts.items():
        source, actual_ro = actual_mounts[target]
        assert source.endswith(f"/{subdir}"), f"Expected {target} source ending in /{subdir}, got {source!r}"
        assert "NOVA_HOST_ROOT" in source, f"Expected {target} source to use NOVA_HOST_ROOT, got {source!r}"
        assert actual_ro is expected_ro, f"Mount {target} read_only={actual_ro}, expected {expected_ro}"


@pytest.mark.governance
def test_docker_compose_config_validates_with_env_example():
    if shutil.which("docker") is None:
        pytest.skip("docker binary not installed")
    proc = subprocess.run(
        ["docker", "compose", "--env-file", ".env.docker.example", "config"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"docker compose config failed:\n{proc.stderr}"
    resolved = yaml.safe_load(proc.stdout)
    assert list(resolved["services"].keys()) == ["nova-avatar"]


@pytest.mark.governance
def test_docker_init_host_script_creates_layout_and_secrets_permissions(tmp_path: Path):
    script = ROOT / "scripts/docker-init-host.sh"
    assert script.is_file(), "scripts/docker-init-host.sh must exist"
    assert os.access(script, os.X_OK), "scripts/docker-init-host.sh must be executable"

    text = script.read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in text
    assert "set -euo pipefail" in text

    syntax = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
    assert syntax.returncode == 0, f"bash -n failed: {syntax.stderr}"

    host_root = tmp_path / "srv-nova-avatar"
    proc = subprocess.run(
        [str(script), str(host_root)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"docker-init-host.sh failed:\n{proc.stderr}"

    for subdir in ("models", "llama", "cache", "data", "state", "secrets", "ssl_certs"):
        assert (host_root / subdir).is_dir(), f"Missing initialized directory: {subdir}"

    secrets_mode = stat.S_IMODE((host_root / "secrets").stat().st_mode)
    assert secrets_mode == 0o700, f"Expected secrets/ mode 0700, got {oct(secrets_mode)}"

    output = proc.stdout + proc.stderr
    for checklist_item in ("cwa.env", "google_tts.env", "google-tts-sa.json", "llm.env", "models", "llama"):
        assert checklist_item in output, f"Checklist output missing {checklist_item!r}"


@pytest.mark.governance
@pytest.mark.parametrize(
    "relative_path",
    [
        "scripts/docker-entrypoint.sh",
        "scripts/docker-init-host.sh",
        "scripts/docker-build-export.sh",
    ],
)
def test_docker_shell_scripts_pass_bash_syntax_and_header_checks(relative_path: str):
    script = ROOT / relative_path
    assert script.is_file(), f"{relative_path} must exist"
    assert os.access(script, os.X_OK), f"{relative_path} must be executable"

    text = script.read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in text
    assert "set -euo pipefail" in text

    proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"bash -n failed for {relative_path}: {proc.stderr}"


@pytest.mark.governance
def test_docker_build_export_script_builds_targets_and_exports_tarball(tmp_path: Path):
    script = ROOT / "scripts/docker-build-export.sh"
    assert script.is_file(), "scripts/docker-build-export.sh must exist"

    # Unknown target must fail cleanly before invoking docker
    bad = subprocess.run(
        [str(script), "--target", "runtime-invalid"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode != 0

    # Stub docker binary to verify build and export command wiring end-to-end
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker_log = tmp_path / "docker.log"
    fake_docker = bin_dir / "docker"
    fake_docker.write_text(
        "#!/usr/bin/env bash\n"
        f"printf '%s\\n' \"$*\" >> {docker_log}\n"
        'if [ "${1:-}" = "save" ]; then\n'
        "  printf 'fake-image-tar-stream'\n"
        "fi\n",
        encoding="utf-8",
    )
    fake_docker.chmod(fake_docker.stat().st_mode | stat.S_IXUSR)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"

    export_path = tmp_path / "dist" / "nova-avatar-realtime.tar.gz"
    proc = subprocess.run(
        [
            str(script),
            "--target",
            "runtime-realtime",
            "--tag",
            "nova-avatar:jetson-realtime-test",
            "--export",
            str(export_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"docker-build-export.sh failed:\n{proc.stderr}"
    assert export_path.is_file() and export_path.stat().st_size > 0

    invocations = docker_log.read_text(encoding="utf-8").splitlines()
    assert len(invocations) == 2
    assert "--target runtime-realtime" in invocations[0]
    assert "-t nova-avatar:jetson-realtime-test" in invocations[0]
    assert invocations[1] == "save nova-avatar:jetson-realtime-test"


@pytest.mark.governance
def test_docker_deployment_docs_and_systemd_deprecation_contract():
    doc_path = ROOT / "docs/docker-deployment.md"
    assert doc_path.is_file(), "docs/docker-deployment.md must exist"
    doc_text = doc_path.read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in doc_text
    for required_term in (
        "runtime-core",
        "runtime-realtime",
        "scripts/docker-init-host.sh",
        "scripts/docker-build-export.sh",
        "/srv/nova-avatar",
        "Owned llama-server",
        "預錄呈現",
        "出廠預設設定",
        "執行期覆蓋設定",
        "伺服器端憑證隔離",
        "嵌入模型",
        ".venv-x86-backup-",
        ".venv-qwen-speech",
    ):
        assert required_term in doc_text, f"docs/docker-deployment.md missing {required_term!r}"

    docs_readme = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "docker-deployment.md" in docs_readme
    assert "adr/0024-jetson-docker-deployment.md" in docs_readme

    arch_text = (ROOT / "docs/architecture.md").read_text(encoding="utf-8")
    assert "docker-deployment.md" in arch_text
    assert "adr/0024-jetson-docker-deployment.md" in arch_text
    assert "NOVA_AVATAR_STATE_DIR" in arch_text
    assert "NOVA_AVATAR_SECRETS_DIR" in arch_text

    jetson_doc = (ROOT / "docs/jetson-orin.md").read_text(encoding="utf-8")
    assert "docker-deployment.md" in jetson_doc
    assert "adr/0024-jetson-docker-deployment.md" in jetson_doc

    root_readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "docs/docker-deployment.md" in root_readme
    assert "docs/adr/0024-jetson-docker-deployment.md" in root_readme
    assert "2026-12-08" in root_readme

    for deprecated_rel in (
        "integrations/systemd/nova-avatar.service",
        "scripts/jetson-service.sh",
    ):
        head = "\n".join((ROOT / deprecated_rel).read_text(encoding="utf-8").splitlines()[:15])
        assert "DEPRECATED" in head.upper(), f"{deprecated_rel} missing DEPRECATED header notice"
        assert "compose.yaml" in head, f"{deprecated_rel} deprecation notice must mention compose.yaml"
        assert "docs/docker-deployment.md" in head, (
            f"{deprecated_rel} deprecation notice must mention docs/docker-deployment.md"
        )

    # Verify all relative markdown links in updated docs resolve to existing paths
    link_pattern = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    for rel_doc in (
        "docs/docker-deployment.md",
        "docs/architecture.md",
        "docs/jetson-orin.md",
        "docs/README.md",
        "README.md",
    ):
        doc_file = ROOT / rel_doc
        for target in link_pattern.findall(doc_file.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target_path = target.split("#", 1)[0]
            if not target_path:
                continue
            resolved = (doc_file.parent / target_path).resolve()
            assert resolved.exists(), f"Broken relative link in {rel_doc}: {target!r} -> {resolved}"



