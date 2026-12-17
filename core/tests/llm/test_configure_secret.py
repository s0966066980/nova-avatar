# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""The shared body of configure-cwa.py and configure-brave.py."""
import importlib.util
import stat
from pathlib import Path

import pytest

import _secret_env

pytestmark = pytest.mark.llm

SCRIPTS = Path(__file__).resolve().parents[3] / "services" / "llm" / "scripts"


def _run_script(name, monkeypatch, tmp_path, answer):
    monkeypatch.setattr(_secret_env, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(_secret_env.getpass, "getpass", lambda _prompt: answer)
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)


def test_cwa_key_is_written_owner_only(monkeypatch, tmp_path):
    _run_script("configure-cwa.py", monkeypatch, tmp_path, " CWA-ABC \n")
    target = tmp_path / "cwa.env"
    assert target.read_text(encoding="utf-8") == "NOVA_CWA_API_KEY=CWA-ABC\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


@pytest.mark.parametrize("answer", ["nope", "CWA- spaced"])
def test_cwa_key_with_a_bad_format_is_refused(monkeypatch, tmp_path, answer):
    with pytest.raises(SystemExit, match="格式不正確"):
        _run_script("configure-cwa.py", monkeypatch, tmp_path, answer)
    assert not (tmp_path / "cwa.env").exists()


def test_brave_key_rejects_quotes_and_an_empty_answer_cancels(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="格式不正確"):
        _run_script("configure-brave.py", monkeypatch, tmp_path, 'a"b')
    with pytest.raises(SystemExit, match="已取消"):
        _run_script("configure-brave.py", monkeypatch, tmp_path, "  ")
    _run_script("configure-brave.py", monkeypatch, tmp_path, "BSA123")
    assert (tmp_path / "brave.env").read_text(encoding="utf-8") == "NOVA_BRAVE_API_KEY=BSA123\n"
