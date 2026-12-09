# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Contract tests for .dockerignore, multi-stage Dockerfile, and docker-entrypoint.sh."""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.governance
def test_dockerignore_excludes_large_runtime_and_secret_paths():
    dockerignore = ROOT / ".dockerignore"
    assert dockerignore.is_file(), ".dockerignore must exist"

    text = dockerignore.read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in text

    entries = {
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    required_exclusions = {
        "models/",
        "llama/",
        "data/",
        "logs/",
        ".local/",
        ".cuda-toolkit/",
        ".venv*",
        ".scratch/",
        ".git/",
        "web/node_modules/",
        "ssl_certs/",
        ".env.docker",
        "config/*.env",
        "config/google-tts-sa.json",
        "config/runtime_overrides.yaml",
        "config/knowledge_settings.yaml",
        "config/.*.lock",
        "*.mp4",
        ".pytest_cache/",
        "__pycache__/",
    }
    missing = sorted(required_exclusions - entries)
    assert not missing, f".dockerignore is missing required exclusions: {missing}"
    assert "config/*.env.example" not in entries


def _parse_dockerfile_stages(text: str) -> dict[str, tuple[str, str]]:
    """Return mapping of stage_name -> (base_image, stage_body)."""
    matches = list(
        re.finditer(
            r"(?im)^FROM\s+(?P<base>\S+)\s+AS\s+(?P<name>[A-Za-z0-9_.-]+)\s*$",
            text,
        )
    )
    stages: dict[str, tuple[str, str]] = {}
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        stages[match.group("name")] = (match.group("base"), text[start:end])
    return stages


@pytest.mark.governance
def test_dockerfile_multistage_structure_and_env_contract():
    dockerfile = ROOT / "Dockerfile"
    assert dockerfile.is_file(), "Dockerfile must exist"

    text = dockerfile.read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in text
    assert "/home/oliver" not in text
    assert "/home/" not in text

    stages = _parse_dockerfile_stages(text)
    stage_names = list(stages.keys())
    assert stage_names == [
        "web-builder",
        "native-builder",
        "native-artifacts",
        "runtime-base",
        "runtime-realtime",
        "runtime-core",
    ]
    assert stage_names[-1] == "runtime-core", "Final Dockerfile stage must be runtime-core so default build targets core"
    assert "--mount=type=cache,target=/root/.cache/uv" in text
    assert "--mount=type=cache,target=/root/.npm" in text

    # web-builder
    _, web_body = stages["web-builder"]
    assert "npm ci" in web_body
    assert "npm run build" in web_body

    # native-builder
    _, native_body = stages["native-builder"]
    for token in (
        "v4.8.2",
        "-DCMAKE_INSTALL_PREFIX=/opt/ctranslate2",
        "-DCUDA_ARCH_LIST=8.7",
        "-Wl,-rpath,/opt/ctranslate2/lib",
        "v0.5.0",
        "-DGGML_CUDA=ON",
        "-DCMAKE_CUDA_ARCHITECTURES=87",
        "llama-server",
    ):
        assert token in native_body, f"native-builder missing {token!r}"

    # runtime-base
    _, base_body = stages["runtime-base"]
    for token in (
        "ffmpeg",
        "/opt/ctranslate2/lib",
        "/usr/local/bin/llama-server",
        "pyproject.toml",
        "uv.lock",
        "src/",
        "config/config_*.yaml",
        "/app/web/dist",
        "scripts/docker/docker-entrypoint.sh",
        ".local/jetson/wheels/",
        "--extra vad",
        "NOVA_AVATAR_STATE_DIR=/app/state",
        "NOVA_AVATAR_SECRETS_DIR=/app/secrets",
        "NOVA_AVATAR_CACHE_DIR=/app/.cache/jetson",
        "OMP_NUM_THREADS=1",
        "OPENBLAS_NUM_THREADS=1",
        "MKL_NUM_THREADS=1",
        "OPENCV_FOR_THREADS_NUM=1",
        "PYTHONUNBUFFERED=1",
        "PYTHONPATH=/app",
    ):
        assert token in base_body, f"runtime-base missing {token!r}"
    assert base_body.index("uv sync") < base_body.index("COPY src/ ./src/"), (
        "uv sync must run before COPY src/ so editing application code preserves the Python dependency layer cache"
    )

    # runtime-realtime
    realtime_base, realtime_body = stages["runtime-realtime"]
    assert realtime_base == "runtime-base"
    assert "--extra musetalk" in realtime_body
    assert ".engine" not in realtime_body

    # runtime-core (default final target)
    core_base, _ = stages["runtime-core"]
    assert core_base == "runtime-base"


def _prepare_fake_app_root(tmp_path: Path, *, with_web_dist: bool = True) -> tuple[Path, Path]:
    """Create a minimal app root and stub python binary for entrypoint tests."""
    for rel in ("models", "llama", "data", "state", "secrets", ".cache/jetson", "config", "scripts/ops", "src/server"):
        (tmp_path / rel).mkdir(parents=True, exist_ok=True)
    if with_web_dist:
        (tmp_path / "web/dist").mkdir(parents=True, exist_ok=True)
        (tmp_path / "web/dist/index.html").write_text("<html></html>\n", encoding="utf-8")
        (tmp_path / "web/dist/stage.html").write_text("<html></html>\n", encoding="utf-8")
    (tmp_path / "config/config_commercial.yaml").write_text("app:\n  listenport: 8010\n", encoding="utf-8")
    (tmp_path / "scripts/ops/check-cuda.py").write_text("print('ok')\n", encoding="utf-8")
    (tmp_path / "src/server/app.py").write_text("print('server')\n", encoding="utf-8")

    log_file = tmp_path / "invocations.log"
    fake_python = tmp_path / "fake-python.sh"
    fake_python.write_text(
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> {log_file}\n",
        encoding="utf-8",
    )
    fake_python.chmod(fake_python.stat().st_mode | stat.S_IXUSR)
    return fake_python, log_file


@pytest.mark.governance
def test_docker_entrypoint_exists_executable_and_valid_bash():
    entrypoint = ROOT / "scripts/docker/docker-entrypoint.sh"
    assert entrypoint.is_file(), "scripts/docker/docker-entrypoint.sh must exist"
    assert os.access(entrypoint, os.X_OK), "scripts/docker/docker-entrypoint.sh must be executable"

    text = entrypoint.read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in text
    assert "set -euo pipefail" in text
    assert re.search(r"(?m)^\s*exec\s+.*src/server/app\.py", text), "entrypoint must exec backend for SIGTERM forwarding"

    proc = subprocess.run(
        ["bash", "-n", str(entrypoint)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"bash -n failed: {proc.stderr}"


@pytest.mark.governance
def test_docker_entrypoint_fails_when_web_dist_missing(tmp_path: Path):
    entrypoint = ROOT / "scripts/docker/docker-entrypoint.sh"
    fake_python, _ = _prepare_fake_app_root(tmp_path, with_web_dist=False)

    env = os.environ.copy()
    env.update(
        {
            "NOVA_APP_ROOT": str(tmp_path),
            "NOVA_PYTHON_BIN": str(fake_python),
            "NOVA_AVATAR_STATE_DIR": str(tmp_path / "state"),
            "NOVA_AVATAR_SECRETS_DIR": str(tmp_path / "secrets"),
            "NOVA_AVATAR_CACHE_DIR": str(tmp_path / ".cache/jetson"),
            "NOVA_SKIP_CUDA_CHECK": "1",
        }
    )
    proc = subprocess.run(
        [str(entrypoint)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "web/dist" in (proc.stderr + proc.stdout)


@pytest.mark.governance
def test_docker_entrypoint_fails_when_config_missing(tmp_path: Path):
    entrypoint = ROOT / "scripts/docker/docker-entrypoint.sh"
    fake_python, _ = _prepare_fake_app_root(tmp_path, with_web_dist=True)

    env = os.environ.copy()
    env.update(
        {
            "NOVA_APP_ROOT": str(tmp_path),
            "NOVA_PYTHON_BIN": str(fake_python),
            "NOVA_AVATAR_STATE_DIR": str(tmp_path / "state"),
            "NOVA_AVATAR_SECRETS_DIR": str(tmp_path / "secrets"),
            "NOVA_AVATAR_CACHE_DIR": str(tmp_path / ".cache/jetson"),
            "NOVA_CONFIG_FILE": "config/does-not-exist.yaml",
            "NOVA_SKIP_CUDA_CHECK": "1",
        }
    )
    proc = subprocess.run(
        [str(entrypoint)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "does-not-exist.yaml" in (proc.stderr + proc.stdout)


@pytest.mark.governance
def test_docker_entrypoint_runs_or_skips_cuda_check_and_execs_backend(tmp_path: Path):
    entrypoint = ROOT / "scripts/docker/docker-entrypoint.sh"
    fake_python, log_file = _prepare_fake_app_root(tmp_path, with_web_dist=True)

    base_env = os.environ.copy()
    base_env.update(
        {
            "NOVA_APP_ROOT": str(tmp_path),
            "NOVA_PYTHON_BIN": str(fake_python),
            "NOVA_AVATAR_STATE_DIR": str(tmp_path / "state"),
            "NOVA_AVATAR_SECRETS_DIR": str(tmp_path / "secrets"),
            "NOVA_AVATAR_CACHE_DIR": str(tmp_path / ".cache/jetson"),
            "NOVA_CONFIG_FILE": "config/config_commercial.yaml",
        }
    )

    # Default: runs check-cuda.py then execs src/server/app.py
    env_with_cuda = dict(base_env)
    env_with_cuda.pop("NOVA_SKIP_CUDA_CHECK", None)
    proc = subprocess.run(
        [str(entrypoint)],
        env=env_with_cuda,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert "scripts/ops/check-cuda.py" in lines[0]
    assert lines[1] == "src/server/app.py --config config/config_commercial.yaml"

    # Skip CUDA check when NOVA_SKIP_CUDA_CHECK=1
    log_file.unlink()
    env_skip = dict(base_env, NOVA_SKIP_CUDA_CHECK="1")
    proc_skip = subprocess.run(
        [str(entrypoint)],
        env=env_skip,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_skip.returncode == 0, proc_skip.stderr
    lines_skip = log_file.read_text(encoding="utf-8").splitlines()
    assert lines_skip == ["src/server/app.py --config config/config_commercial.yaml"]


@pytest.mark.governance
def test_docker_entrypoint_fails_when_required_mount_dir_missing(tmp_path: Path):
    entrypoint = ROOT / "scripts/docker/docker-entrypoint.sh"
    fake_python, _ = _prepare_fake_app_root(tmp_path, with_web_dist=True)
    (tmp_path / "models").rmdir()

    env = os.environ.copy()
    env.update(
        {
            "NOVA_APP_ROOT": str(tmp_path),
            "NOVA_PYTHON_BIN": str(fake_python),
            "NOVA_AVATAR_STATE_DIR": str(tmp_path / "state"),
            "NOVA_AVATAR_SECRETS_DIR": str(tmp_path / "secrets"),
            "NOVA_AVATAR_CACHE_DIR": str(tmp_path / ".cache/jetson"),
            "NOVA_SKIP_CUDA_CHECK": "1",
        }
    )
    proc = subprocess.run(
        [str(entrypoint)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "models" in (proc.stderr + proc.stdout)


@pytest.mark.governance
def test_pyproject_ctranslate2_wheel_path_aligns_with_dockerfile():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    match = re.search(
        r'path\s*=\s*"(?P<wheel>[^"]*ctranslate2-[^"]+\.whl)"',
        pyproject,
    )
    assert match is not None, "pyproject.toml must declare ctranslate2 wheel path"
    wheel_rel = match.group("wheel")
    assert not wheel_rel.startswith("/"), f"ctranslate2 wheel path must be relative, got {wheel_rel!r}"
    assert "/home/" not in wheel_rel
    assert Path(wheel_rel).name in dockerfile
    assert str(Path(wheel_rel).parent) + "/" in dockerfile
