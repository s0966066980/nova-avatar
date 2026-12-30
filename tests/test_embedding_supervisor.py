# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Offline unit tests for EmbeddingSupervisor: lazy start, CPU -ngl 0, catalog, downloads, trash."""
from __future__ import annotations

import fcntl
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import yaml

from src.knowledge import settings as knowledge_settings
from src.knowledge.config import KnowledgeError
from src.knowledge.embedding_supervisor import (
    CURATED_MODELS,
    EmbeddingSupervisor,
)
from src.llm import llamacpp


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        chunks: list[bytes] | None = None,
        headers: dict[str, str] | None = None,
        fail_after_first: bool = False,
    ) -> None:
        self.status_code = status_code
        self._chunks = chunks or []
        self.headers = headers or {}
        self._fail_after_first = fail_after_first

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size: int = 8192):
        for idx, chunk in enumerate(self._chunks):
            if idx > 0 and self._fail_after_first:
                raise ConnectionError("network interrupted")
            yield chunk


class _FakePopen:
    def __init__(
        self,
        cmd: list[str],
        *,
        pid: int = 4242,
        exit_code: int | None = None,
        hang_on_terminate: bool = False,
        env: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> None:
        self.cmd = list(cmd)
        self.env = dict(env or {})
        self.kwargs = kwargs
        self.pid = pid
        self._returncode = exit_code
        self._hang_on_terminate = hang_on_terminate
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return self._returncode

    def terminate(self) -> None:
        self.terminated = True
        if not self._hang_on_terminate:
            self._returncode = 0

    def kill(self) -> None:
        self.killed = True
        self._returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        if self._returncode is None:
            raise subprocess.TimeoutExpired(self.cmd, timeout or 1.0)
        return self._returncode


def _make_supervisor(
    tmp_path: Path,
    *,
    env: dict[str, str] | None = None,
    health_check: Any = None,
    popen_factory: Any = None,
    binary_finder: Any = None,
) -> EmbeddingSupervisor:
    models_dir = tmp_path / "models" / "knowledge"
    settings_path = tmp_path / "config" / "knowledge_settings.yaml"
    log_path = tmp_path / "logs" / "embedding-server.log"
    return EmbeddingSupervisor(
        models_dir=models_dir,
        settings_path=settings_path,
        log_path=log_path,
        env=env if env is not None else {},
        health_probe=health_check,
        popen_factory=popen_factory,
        binary_finder=binary_finder,
        startup_timeout=2.0,
        poll_interval=0.01,
    )


def test_default_binary_finder_uses_llamacpp_and_startup_is_lazy(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF" + b"\x00" * 64)

    spawned: list[_FakePopen] = []
    sup = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (False, "not started"),
        popen_factory=lambda cmd, **kwargs: spawned.append(_FakePopen(cmd, **kwargs)) or spawned[-1],
    )
    try:
        assert sup._binary_finder is llamacpp.find_llama_server
        # Constructing, reading active_config, probing, or listing models must NOT spawn llama-server
        _ = sup.active_config()
        _ = sup.probe_ready()
        _ = sup.list_models()
        assert spawned == []
    finally:
        sup.close()


def test_catalog_contains_curated_models_and_scans_local_gguf(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF" + b"\x00" * 100)
    (models_dir / "My Custom Embed v2.gguf").write_bytes(b"GGUF" + b"\x00" * 2048)
    (models_dir / ".bge-small-zh-v1.5-q8_0.gguf.part").write_bytes(b"partial")

    sup = _make_supervisor(tmp_path, health_check=lambda _url: (False, "not running"))
    try:
        resp = sup.list_models()
        assert resp.active_model_id == "bge-m3"
        assert resp.embedding_url == "http://127.0.0.1:11437/v1"
        assert resp.embedding_owned is False
        assert resp.embedding_pid is None

        by_id = {m.id: m for m in resp.models}
        assert set(CURATED_MODELS.keys()).issubset(by_id.keys())

        bge = by_id["bge-m3"]
        assert bge.source == "curated"
        assert bge.downloaded is True
        assert bge.active is True
        assert bge.dim == 1024
        assert bge.pooling == "cls"
        assert bge.context_size == 2048
        assert bge.repo_id == "gpustack/bge-m3-GGUF"
        assert bge.download_status == "ready"

        qwen = by_id["qwen3-embedding-0.6b"]
        assert qwen.downloaded is False
        assert qwen.pooling == "last"
        assert qwen.dim == 1024
        assert qwen.download_status == "idle"

        small = by_id["bge-small-zh-v1.5"]
        assert small.dim == 512
        assert small.context_size == 512

        nomic = by_id["nomic-embed-text-v1.5"]
        assert nomic.dim == 768
        assert nomic.pooling == "mean"

        local = by_id["local-My-Custom-Embed-v2"]
        assert local.source == "local"
        assert local.downloaded is True
        assert local.dim == 1024
        assert local.pooling == "cls"
        assert local.filename == "My Custom Embed v2.gguf"
        assert all(".part" not in m.filename for m in resp.models)
    finally:
        sup.close()


def test_download_validates_allowlist_and_streams_to_part_then_atomic_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    captured_urls: list[str] = []

    def fake_get(url: str, **kwargs: Any) -> _FakeResponse:
        captured_urls.append(url)
        assert kwargs.get("stream") is True
        assert kwargs.get("timeout") is not None
        return _FakeResponse(
            status_code=200,
            chunks=[b"GGUF-part1-", b"part2-done"],
            headers={"Content-Length": "21"},
        )

    monkeypatch.setattr("src.knowledge.embedding_supervisor.requests.get", fake_get)

    sup = _make_supervisor(tmp_path, health_check=lambda _url: (False, ""))
    try:
        for bad_id in (
            "https://evil.example/model.gguf",
            "../etc/passwd",
            "local-custom",
            "unknown-model",
        ):
            with pytest.raises(KnowledgeError):
                sup.start_download(bad_id)

        info = sup.start_download("bge-small-zh-v1.5")
        assert info.id == "bge-small-zh-v1.5"
        assert info.download_status in {"downloading", "ready"}

        deadline = time.time() + 3.0
        final_info = info
        while time.time() < deadline:
            models = {m.id: m for m in sup.list_models().models}
            final_info = models["bge-small-zh-v1.5"]
            if final_info.download_status == "ready":
                break
            time.sleep(0.02)

        assert final_info.download_status == "ready"
        assert final_info.downloaded is True
        assert final_info.downloaded_bytes == 21
        assert final_info.total_bytes == 21
        assert final_info.error == ""

        expected_url = (
            "https://huggingface.co/CompendiumLabs/bge-small-zh-v1.5-gguf"
            "/resolve/main/bge-small-zh-v1.5-q8_0.gguf"
        )
        assert captured_urls == [expected_url]

        target = tmp_path / "models" / "knowledge" / "bge-small-zh-v1.5-q8_0.gguf"
        assert target.is_file()
        assert target.read_bytes() == b"GGUF-part1-part2-done"
        part = tmp_path / "models" / "knowledge" / ".bge-small-zh-v1.5-q8_0.gguf.part"
        assert not part.exists()
    finally:
        sup.close()


def test_download_failure_cleans_up_part_file_and_records_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def fake_get(_url: str, **_kwargs: Any) -> _FakeResponse:
        return _FakeResponse(
            status_code=200,
            chunks=[b"partial", b"boom"],
            headers={"Content-Length": "100"},
            fail_after_first=True,
        )

    monkeypatch.setattr("src.knowledge.embedding_supervisor.requests.get", fake_get)

    sup = _make_supervisor(tmp_path, health_check=lambda _url: (False, ""))
    try:
        sup.start_download("nomic-embed-text-v1.5")
        deadline = time.time() + 3.0
        final_info = None
        while time.time() < deadline:
            models = {m.id: m for m in sup.list_models().models}
            final_info = models["nomic-embed-text-v1.5"]
            if final_info.download_status == "failed":
                break
            time.sleep(0.02)
        assert final_info is not None
        assert final_info.download_status == "failed"
        assert final_info.downloaded is False
        assert final_info.error
        assert not (tmp_path / "models" / "knowledge" / "nomic-embed-text-v1.5.Q4_0.gguf").exists()
        assert not (
            tmp_path / "models" / "knowledge" / ".nomic-embed-text-v1.5.Q4_0.gguf.part"
        ).exists()
    finally:
        sup.close()


def test_activate_model_restarts_owned_cpu_server_and_preserves_avatars_yaml(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF-bge")
    (models_dir / "Qwen3-Embedding-0.6B-Q8_0.gguf").write_bytes(b"GGUF-qwen")

    settings_path = tmp_path / "config" / "knowledge_settings.yaml"
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(
        yaml.safe_dump(
            {"avatars": {"alice": {"enabled": True, "dataset_ids": ["ds1"]}}},
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    spawned: list[_FakePopen] = []
    healthy = {"ok": False}

    def fake_popen(cmd: list[str], **kwargs: Any) -> _FakePopen:
        proc = _FakePopen(cmd, pid=5000 + len(spawned), **kwargs)
        spawned.append(proc)
        healthy["ok"] = True
        return proc

    fake_bin = tmp_path / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True, exist_ok=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    sup = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (healthy["ok"], "" if healthy["ok"] else "down"),
        popen_factory=fake_popen,
        binary_finder=lambda: fake_bin,
    )
    try:
        sup.ensure_running()
        assert len(spawned) == 1
        first_proc = spawned[0]
        assert first_proc.env.get("CUDA_VISIBLE_DEVICES") == ""
        assert "--embedding" in first_proc.cmd
        assert "--pooling" in first_proc.cmd
        assert first_proc.cmd[first_proc.cmd.index("--pooling") + 1] == "cls"
        assert first_proc.cmd[first_proc.cmd.index("-ngl") + 1] == "0"
        assert "--no-webui" in first_proc.cmd

        with pytest.raises(KnowledgeError, match="下載"):
            sup.activate_model("bge-small-zh-v1.5")
        assert first_proc.terminated is False

        resp = sup.activate_model("qwen3-embedding-0.6b")
        assert first_proc.terminated is True
        assert len(spawned) == 2
        second_proc = spawned[1]
        assert second_proc.env.get("CUDA_VISIBLE_DEVICES") == ""
        assert second_proc.cmd[second_proc.cmd.index("-ngl") + 1] == "0"
        assert second_proc.cmd[second_proc.cmd.index("--alias") + 1] == "qwen3-embedding-0.6b"
        assert second_proc.cmd[second_proc.cmd.index("--pooling") + 1] == "last"
        assert resp.active_model_id == "qwen3-embedding-0.6b"
        assert resp.embedding_owned is True
        assert resp.embedding_pid == second_proc.pid
        assert resp.ready is True

        persisted = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
        assert persisted["avatars"] == {"alice": {"enabled": True, "dataset_ids": ["ds1"]}}
        assert persisted["embedding"]["model_id"] == "qwen3-embedding-0.6b"
        assert persisted["embedding"]["dim"] == 1024
        assert persisted["embedding"]["pooling"] == "last"
    finally:
        sup.close()
    assert spawned[-1].terminated is True


def test_delete_weight_refuses_active_and_moves_inactive_to_deleted_trash(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    active_file = models_dir / "bge-m3-f16.gguf"
    inactive_file = models_dir / "bge-small-zh-v1.5-q8_0.gguf"
    active_file.write_bytes(b"GGUF-active")
    inactive_file.write_bytes(b"GGUF-small")

    sup = _make_supervisor(tmp_path, health_check=lambda _url: (False, ""))
    try:
        with pytest.raises(KnowledgeError) as exc_info:
            sup.delete_weight("bge-m3")
        assert exc_info.value.status_code == 409
        assert active_file.is_file()

        outcome = sup.delete_weight("bge-small-zh-v1.5")
        assert outcome.done is True
        assert not inactive_file.exists()
        trash_dir = models_dir / ".deleted"
        trashed = list(trash_dir.glob("*-bge-small-zh-v1.5-q8_0.gguf"))
        assert len(trashed) == 1
        assert trashed[0].read_bytes() == b"GGUF-small"

        assert sup.delete_weight("bge-small-zh-v1.5").done is False
    finally:
        sup.close()


def test_env_overrides_and_external_url_noop_and_sigkill_fallback(tmp_path: Path):
    spawned: list[_FakePopen] = []

    def fake_popen(cmd: list[str], **kwargs: Any) -> _FakePopen:
        proc = _FakePopen(cmd, pid=7777, hang_on_terminate=True, **kwargs)
        spawned.append(proc)
        return proc

    sup_ext = _make_supervisor(
        tmp_path,
        env={
            "NOVA_EMBEDDING_URL": "http://10.0.0.5:11437/v1",
            "NOVA_EMBEDDING_MODEL": "custom-ext",
            "NOVA_EMBEDDING_DIM": "768",
        },
        health_check=lambda _url: (True, ""),
        popen_factory=fake_popen,
        binary_finder=lambda: tmp_path / "llama-server",
    )
    try:
        sup_ext.ensure_running()
        assert spawned == []
        cfg = sup_ext.active_config()
        assert cfg.url == "http://10.0.0.5:11437/v1"
        assert cfg.model_id == "custom-ext"
        assert cfg.dim == 768
        assert cfg.owned is False
    finally:
        sup_ext.close()

    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF")
    fake_bin = tmp_path / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True, exist_ok=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    sup_local = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (len(spawned) > 0, ""),
        popen_factory=fake_popen,
        binary_finder=lambda: fake_bin,
    )
    sup_local.ensure_running()
    assert len(spawned) == 1
    sup_local.close()
    assert spawned[0].terminated is True
    assert spawned[0].killed is True


def test_local_custom_model_activation_persists_dim_and_pooling(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "custom-embed.gguf").write_bytes(b"GGUF-custom")
    fake_bin = tmp_path / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True, exist_ok=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    spawned: list[_FakePopen] = []

    def fake_popen(cmd: list[str], **kwargs: Any) -> _FakePopen:
        proc = _FakePopen(cmd, pid=6100, **kwargs)
        spawned.append(proc)
        return proc

    sup = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (True, ""),
        popen_factory=fake_popen,
        binary_finder=lambda: fake_bin,
    )
    try:
        resp = sup.activate_model("local-custom-embed", dim=768, pooling="mean")
        assert resp.active_model_id == "local-custom-embed"
        local = next(m for m in resp.models if m.id == "local-custom-embed")
        assert local.dim == 768
        assert local.pooling == "mean"
        assert local.active is True
        assert spawned[0].cmd[spawned[0].cmd.index("--pooling") + 1] == "mean"
    finally:
        sup.close()

    sup2 = _make_supervisor(tmp_path, health_check=lambda _url: (False, ""))
    try:
        cfg = sup2.active_config()
        assert cfg.model_id == "local-custom-embed"
        assert cfg.dim == 768
        assert cfg.pooling == "mean"
    finally:
        sup2.close()


def test_ensure_running_noop_when_already_healthy_and_activate_handles_early_exit(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF-bge")
    fake_bin = tmp_path / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True, exist_ok=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    spawned: list[_FakePopen] = []

    def failing_popen(cmd: list[str], **kwargs: Any) -> _FakePopen:
        proc = _FakePopen(cmd, pid=6200, exit_code=1, **kwargs)
        spawned.append(proc)
        return proc

    sup = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (True, ""),
        popen_factory=failing_popen,
        binary_finder=lambda: fake_bin,
    )
    try:
        sup.ensure_running()
        assert spawned == []

        with pytest.raises(KnowledgeError, match="退出"):
            sup.activate_model("bge-m3")
    finally:
        sup.close()


def test_activate_model_overrides_startup_env_defaults_and_rejects_external_url(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF-bge")
    (models_dir / "Qwen3-Embedding-0.6B-Q8_0.gguf").write_bytes(b"GGUF-qwen")
    (models_dir / "custom-embed.gguf").write_bytes(b"GGUF-custom")
    fake_bin = tmp_path / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True, exist_ok=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    spawned: list[_FakePopen] = []

    def fake_popen(cmd: list[str], **kwargs: Any) -> _FakePopen:
        proc = _FakePopen(cmd, pid=8100 + len(spawned), **kwargs)
        spawned.append(proc)
        return proc

    startup_env = {
        "NOVA_EMBEDDING_MODEL": "bge-m3",
        "NOVA_EMBEDDING_DIM": "1024",
        "NOVA_EMBEDDING_POOLING": "cls",
    }
    sup = _make_supervisor(
        tmp_path,
        env=startup_env,
        health_check=lambda _url: (True, ""),
        popen_factory=fake_popen,
        binary_finder=lambda: fake_bin,
    )
    try:
        initial = sup.active_config()
        assert initial.model_id == "bge-m3"
        assert initial.dim == 1024
        assert initial.pooling == "cls"

        resp = sup.activate_model("qwen3-embedding-0.6b")
        assert resp.active_model_id == "qwen3-embedding-0.6b"
        by_id = {m.id: m for m in resp.models}
        assert by_id["qwen3-embedding-0.6b"].active is True
        assert by_id["bge-m3"].active is False

        active_after = sup.active_config()
        assert active_after.model_id == "qwen3-embedding-0.6b"
        assert active_after.dim == 1024
        assert active_after.pooling == "last"
        assert active_after.owned is True

        resp_local = sup.activate_model("local-custom-embed", dim=768, pooling="mean")
        assert resp_local.active_model_id == "local-custom-embed"
        cfg_local = sup.active_config()
        assert cfg_local.model_id == "local-custom-embed"
        assert cfg_local.dim == 768
        assert cfg_local.pooling == "mean"
    finally:
        sup.close()

    sup_restarted = _make_supervisor(
        tmp_path,
        env=startup_env,
        health_check=lambda _url: (False, ""),
    )
    try:
        cfg_restarted = sup_restarted.active_config()
        assert cfg_restarted.model_id == "local-custom-embed"
        assert cfg_restarted.dim == 768
        assert cfg_restarted.pooling == "mean"
    finally:
        sup_restarted.close()

    sup_ext = _make_supervisor(
        tmp_path,
        env={
            "NOVA_EMBEDDING_URL": "http://10.0.0.5:11437/v1",
            "NOVA_EMBEDDING_MODEL": "ext-model",
            "NOVA_EMBEDDING_DIM": "768",
        },
        health_check=lambda _url: (True, ""),
        popen_factory=fake_popen,
        binary_finder=lambda: fake_bin,
    )
    try:
        spawned_before = len(spawned)
        with pytest.raises(KnowledgeError, match="外部"):
            sup_ext.activate_model("bge-m3")
        assert len(spawned) == spawned_before
        cfg_ext = sup_ext.active_config()
        assert cfg_ext.external is True
        assert cfg_ext.model_id == "ext-model"
        assert cfg_ext.dim == 768
    finally:
        sup_ext.close()


def test_activate_model_validates_aligned_dim_and_pooling_bounds(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "custom-embed.gguf").write_bytes(b"GGUF-custom")
    fake_bin = tmp_path / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True, exist_ok=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    sup = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (True, ""),
        popen_factory=lambda cmd, **kwargs: _FakePopen(cmd, pid=8200, **kwargs),
        binary_finder=lambda: fake_bin,
    )
    try:
        for bad_dim in (0, -1, 32, 63, 8193, 16384, True):
            with pytest.raises(KnowledgeError, match="64"):
                sup.activate_model("local-custom-embed", dim=bad_dim)

        for bad_pooling in ("none", "max", "invalid", ""):
            with pytest.raises(KnowledgeError, match="cls"):
                sup.activate_model("local-custom-embed", pooling=bad_pooling)

        resp_min = sup.activate_model("local-custom-embed", dim=64, pooling="cls")
        assert resp_min.active_model_id == "local-custom-embed"
        assert sup.active_config().dim == 64

        resp_max = sup.activate_model("local-custom-embed", dim=8192, pooling="last")
        assert sup.active_config().dim == 8192
        assert sup.active_config().pooling == "last"
        assert resp_max.active_model_id == "local-custom-embed"
    finally:
        sup.close()


def test_save_embedding_section_serializes_with_sibling_flock(tmp_path: Path):
    sup = _make_supervisor(tmp_path, health_check=lambda _url: (False, ""))
    settings_path = tmp_path / "config" / "knowledge_settings.yaml"
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = settings_path.with_name(f".{settings_path.name}.lock")
    finished = threading.Event()
    errors: list[BaseException] = []

    def writer() -> None:
        try:
            knowledge_settings.save_embedding_section(
                model_id="qwen3-embedding-0.6b",
                dim=1024,
                pooling="last",
                context_size=2048,
                settings_path=settings_path,
            )
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            finished.set()

    try:
        with lock_path.open("a+b") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                thread = threading.Thread(target=writer)
                thread.start()
                assert not finished.wait(timeout=0.15)
                settings_path.write_text(
                    yaml.safe_dump(
                        {"avatars": {"guide": {"enabled": True, "dataset_ids": ["ds1"]}}},
                        allow_unicode=True,
                        sort_keys=False,
                    ),
                    encoding="utf-8",
                )
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            thread.join(timeout=2.0)

        assert not errors
        assert finished.is_set()
        data = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
        assert data["avatars"] == {"guide": {"enabled": True, "dataset_ids": ["ds1"]}}
        assert data["embedding"]["model_id"] == "qwen3-embedding-0.6b"
    finally:
        sup.close()


def test_probe_ready_distinguishes_standby_missing_binary_missing_weight_and_last_error(
    tmp_path: Path,
):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    fake_bin = tmp_path / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True, exist_ok=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    # 1. Missing binary -> actionable binary error
    sup_no_bin = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (False, "無法連線至本機嵌入服務"),
        binary_finder=lambda: None,
    )
    try:
        ok, err = sup_no_bin.probe_ready()
        assert ok is False
        assert "llama-server" in err
    finally:
        sup_no_bin.close()

    # 2. Binary present, weight missing -> actionable download prompt
    sup_no_weight = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (False, "無法連線至本機嵌入服務"),
        binary_finder=lambda: fake_bin,
    )
    try:
        ok, err = sup_no_weight.probe_ready()
        assert ok is False
        assert "下載" in err
    finally:
        sup_no_weight.close()

    # 3. Binary & weight present -> clean standby (ready=False, error="")
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF-bge-m3")
    sup_standby = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (False, "無法連線至本機嵌入服務"),
        binary_finder=lambda: fake_bin,
    )
    try:
        assert sup_standby.probe_ready() == (False, "")

        # 4. Crashed / timed-out previous startup exposes _last_error
        sup_standby._last_error = "本機嵌入服務啟動後即退出"
        assert sup_standby.probe_ready() == (False, "本機嵌入服務啟動後即退出")
    finally:
        sup_standby.close()

    # 5. External URL failure surfaces probe error
    sup_external = _make_supervisor(
        tmp_path,
        env={"NOVA_EMBEDDING_URL": "http://127.0.0.1:29999/v1"},
        health_check=lambda _url: (False, "無法連線至本機嵌入服務"),
        binary_finder=lambda: fake_bin,
    )
    try:
        assert sup_external.probe_ready() == (False, "無法連線至本機嵌入服務")
    finally:
        sup_external.close()


def test_probe_ready_and_ensure_running_reject_wrong_served_model(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF" + b"\x00" * 64)
    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_bin.chmod(0o755)

    spawned: list[_FakePopen] = []
    served = [["bge-small-zh-v1.5-q8_0.gguf"]]
    sup = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (True, ""),
        popen_factory=lambda cmd, **kw: spawned.append(_FakePopen(cmd, **kw)) or spawned[-1],
        binary_finder=lambda: fake_bin,
    )
    sup._models_probe = lambda _url: (True, list(served[0]))
    try:
        ok, err = sup.probe_ready()
        assert ok is False
        assert "其他模型" in err

        def _spawn_correct(cmd, **kw):
            served[0] = ["bge-m3-f16.gguf"]
            proc = _FakePopen(cmd, **kw)
            spawned.append(proc)
            return proc

        sup._popen_factory = _spawn_correct
        sup.ensure_running()
        assert len(spawned) == 1
    finally:
        sup.close()


def test_activate_model_restores_previous_server_on_failure(tmp_path: Path):
    models_dir = tmp_path / "models" / "knowledge"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "bge-m3-f16.gguf").write_bytes(b"GGUF" + b"\x00" * 64)
    (models_dir / "bge-small-zh-v1.5-q8_0.gguf").write_bytes(b"GGUF" + b"\x00" * 64)
    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_bin.chmod(0o755)

    calls: list[str] = []

    def _popen(cmd, **kw):
        model_arg = cmd[cmd.index("-m") + 1]
        calls.append(Path(model_arg).name)
        if "bge-small" in model_arg:
            return _FakePopen(cmd, exit_code=1, **kw)
        return _FakePopen(cmd, pid=5000 + len(calls), **kw)

    sup = _make_supervisor(
        tmp_path,
        health_check=lambda _url: (True, ""),
        popen_factory=_popen,
        binary_finder=lambda: fake_bin,
    )
    try:
        sup.activate_model("bge-m3")
        assert sup._running_model_id == "bge-m3"
        with pytest.raises(KnowledgeError):
            sup.activate_model("bge-small-zh-v1.5")
        assert sup._running_model_id == "bge-m3"
        assert sup._is_owned_running() is True
        assert calls == ["bge-m3-f16.gguf", "bge-small-zh-v1.5-q8_0.gguf", "bge-m3-f16.gguf"]
    finally:
        sup.close()
