# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Downloaded tools, weights, and local certificates are pinned and verified."""
from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import textwrap

import pytest

import musetalk_weights

pytestmark = pytest.mark.runtime

ROOT = Path(__file__).resolve().parents[1]
SETUP_ENV = ROOT / "scripts" / "setup-env.sh"
HEX40 = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")


def _fake_bin(directory: Path, name: str, body: str) -> None:
    script = directory / name
    script.write_text(f"#!{sys.executable}\n" + textwrap.dedent(body))
    script.chmod(0o755)


# --- uv installer ---------------------------------------------------------


def _uv_archive(target: str) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name in ("uv", "uvx"):
            data = b"#!/bin/sh\necho 'uv 0.0.0-test'\n"
            info = tarfile.TarInfo(f"uv-{target}/{name}")
            info.size, info.mode = len(data), 0o755
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _install_uv(tmp_path: Path, expected_sha: str | None):
    """Source setup-env.sh and run only its uv installer with a fake download."""
    target = "x86_64-unknown-linux-gnu"
    payload = tmp_path / "payload.tar.gz"
    payload.write_bytes(_uv_archive(target))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_bin(bin_dir, "curl", f"""\
        import shutil, sys
        from pathlib import Path
        args = sys.argv[1:]
        Path({str(tmp_path / 'curl.log')!r}).write_text(" ".join(args))
        shutil.copyfile({str(payload)!r}, args[args.index("-o") + 1])
    """)
    _fake_bin(bin_dir, "uname", "print('x86_64')\n")
    home = tmp_path / "home"
    home.mkdir()
    override = "" if expected_sha is None else f"UV_SHA256[{target}]={expected_sha}; "
    result = subprocess.run(
        ["bash", "-c", f"source {shlex.quote(str(SETUP_ENV))}; {override}install_uv"],
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(home)},
        capture_output=True, text=True, timeout=30,
    )
    return result, home / ".local" / "bin" / "uv", (tmp_path / "curl.log")


def test_setup_env_does_not_pipe_a_remote_installer_into_a_shell():
    text = SETUP_ENV.read_text(encoding="utf-8")
    assert not re.search(r"curl[^\n|]*\|\s*(ba)?sh", text)
    assert re.search(r'^UV_VERSION_PIN="\d+\.\d+\.\d+"$', text, re.M)
    pins = re.findall(r"\[(\S+-linux-gnu)\]=([0-9a-f]+)", text)
    assert {target for target, _ in pins} == {"x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"}
    assert all(HEX64.fullmatch(value) for _, value in pins)


def test_uv_installer_rejects_a_release_archive_with_the_wrong_checksum(tmp_path):
    result, uv, curl_log = _install_uv(tmp_path, expected_sha=None)
    assert result.returncode != 0
    assert "sha256" in (result.stdout + result.stderr).lower()
    assert not uv.exists()
    pinned = re.search(r'^UV_VERSION_PIN="(.+)"$', SETUP_ENV.read_text(encoding="utf-8"), re.M)[1]
    assert f"releases/download/{pinned}/uv-x86_64-unknown-linux-gnu.tar.gz" in curl_log.read_text()


def test_uv_installer_installs_the_verified_release(tmp_path):
    digest = hashlib.sha256(_uv_archive("x86_64-unknown-linux-gnu")).hexdigest()
    result, uv, _ = _install_uv(tmp_path, expected_sha=digest)
    assert result.returncode == 0, result.stderr
    assert os.access(uv, os.X_OK)
    assert uv.with_name("uvx").exists()


def test_setup_env_packages_outside_the_lock_are_pinned():
    text = SETUP_ENV.read_text(encoding="utf-8")
    specs = []
    for line in text.splitlines():
        match = re.search(r"(?:uv pip install|mim install)\s+(.*)$", line)
        if not match:
            continue
        for token in shlex.split(match[1]):
            if token.startswith("-") or token.startswith(("$", '"')) or "/" in token:
                continue
            specs.append(token)
    assert specs, "expected extra packages in setup-env.sh"
    unpinned = [spec for spec in specs if not re.fullmatch(r"[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*", spec)]
    assert unpinned == []


# --- MuseTalk weights -------------------------------------------------------


def test_every_weight_source_has_a_commit_and_file_checksums():
    assert musetalk_weights.MODELS
    for source in (*musetalk_weights.MODELS, musetalk_weights.ANIME_FACE):
        assert HEX40.fullmatch(source.revision), source.repo
        assert source.files
        assert all(HEX64.fullmatch(digest) for digest in source.files.values()), source.repo


def test_download_passes_the_pinned_revision(tmp_path):
    calls = []
    musetalk_weights.download(tmp_path, snapshot=lambda repo, **kwargs: calls.append((repo, kwargs)))
    assert [repo for repo, _ in calls] == [source.repo for source in musetalk_weights.MODELS]
    for (_, kwargs), source in zip(calls, musetalk_weights.MODELS):
        assert kwargs["revision"] == source.revision
        assert kwargs["allow_patterns"] == sorted(source.files)
        assert Path(kwargs["local_dir"]) == tmp_path / source.local_dir


def _source(tmp_path, content: bytes):
    return musetalk_weights.WeightSource(
        "example/model", "0" * 40, "models/example",
        {"weights.bin": hashlib.sha256(content).hexdigest()},
    )


def test_verify_rejects_tampered_and_missing_weights(tmp_path):
    source = _source(tmp_path, b"expected weights")
    weights = tmp_path / "models/example/weights.bin"
    assert musetalk_weights.verify(tmp_path, [source]) == ["models/example/weights.bin (missing)"]
    weights.parent.mkdir(parents=True)
    weights.write_bytes(b"tampered weights")
    assert musetalk_weights.verify(tmp_path, [source]) == ["models/example/weights.bin (sha256 mismatch)"]
    weights.write_bytes(b"expected weights")
    assert musetalk_weights.verify(tmp_path, [source]) == []


def test_main_exits_non_zero_when_verification_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(musetalk_weights, "MODELS", (_source(tmp_path, b"x"),))
    with pytest.raises(SystemExit) as raised:
        musetalk_weights.main(["--check", "--root", str(tmp_path)])
    assert "weights.bin" in str(raised.value)


def test_the_anime_face_detector_is_only_checked_on_request(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(musetalk_weights, "MODELS", ())
    musetalk_weights.main(["--check", "--root", str(tmp_path)])
    with pytest.raises(SystemExit) as raised:
        musetalk_weights.main(["--check", "--anime-face", "--root", str(tmp_path)])
    assert "anime-face/face_detect_v1.4_s/model.onnx (missing)" in str(raised.value)


def test_the_console_looks_for_the_anime_face_detector_where_it_is_downloaded():
    from nova_render.face_detectors import anime_model_path

    [name] = musetalk_weights.ANIME_FACE.files
    assert anime_model_path().as_posix().endswith(f"{musetalk_weights.ANIME_FACE.local_dir}/{name}")


def test_download_script_delegates_to_the_pinned_module():
    text = (ROOT / "avatar/scripts/download_musetalk_weights.sh").read_text(encoding="utf-8")
    assert "avatar/scripts/musetalk_weights.py" in text
    assert "snapshot_download" not in text


# --- Local certificates -----------------------------------------------------


@pytest.fixture
def certs(tmp_path):
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    shutil.copy2(ROOT / "scripts/create_ssl_certs.sh", project / "scripts/create_ssl_certs.sh")
    log = tmp_path / "calls"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # Only the tools the script needs, so a host-installed mkcert cannot leak in.
    for tool in ("bash", "mkdir", "mktemp", "chmod", "mv", "rm", "dirname", "cat", "cp", "hostname"):
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    writer = textwrap.dedent(f"""\
        import sys
        from pathlib import Path
        args = sys.argv[1:]
        with open({str(log)!r}, "a") as calls:
            calls.write(Path(sys.argv[0]).name + " " + " ".join(args) + "\\n")
        def write(flag):
            Path(args[args.index(flag) + 1]).write_text("pem")
    """)
    _fake_bin(bin_dir, "openssl", writer + 'write("-keyout"); write("-out")\n')
    mkcert_body = writer + textwrap.dedent(f"""\
        if args == ["-CAROOT"]:
            print({str(tmp_path / 'caroot')!r})
        else:
            write("-key-file"); write("-cert-file")
    """)

    def run(*, mkcert: bool, **env):
        if mkcert:
            _fake_bin(bin_dir, "mkcert", mkcert_body)
        result = subprocess.run(
            [str(bin_dir / "bash"), str(project / "scripts/create_ssl_certs.sh")],
            env={"PATH": str(bin_dir), "HOME": str(tmp_path), **env},
            capture_output=True, text=True, timeout=15,
        )
        calls = log.read_text() if log.exists() else ""
        return result, calls, project / "ssl_certs"

    return run


def test_mkcert_is_preferred_when_available(certs):
    result, calls, certs_dir = certs(mkcert=True)
    assert result.returncode == 0, result.stderr
    assert "mkcert " in calls and "openssl" not in calls
    mkcert_call = next(line for line in calls.splitlines() if "-cert-file" in line)
    assert {"localhost", "127.0.0.1", "::1"} <= set(mkcert_call.split())
    assert (certs_dir / "localhost.crt").is_file()
    assert (certs_dir / "localhost.key").stat().st_mode & 0o777 == 0o600
    assert "rootCA.pem" in result.stdout


def test_self_signed_fallback_without_mkcert(certs):
    result, calls, certs_dir = certs(mkcert=False)
    assert result.returncode == 0, result.stderr
    assert calls.startswith("openssl ")
    assert (certs_dir / "localhost.crt").is_file()


def test_self_signed_can_be_forced_even_with_mkcert(certs):
    result, calls, _ = certs(mkcert=True, NOVA_SSL_SELF_SIGNED="1")
    assert result.returncode == 0, result.stderr
    assert "mkcert" not in calls
