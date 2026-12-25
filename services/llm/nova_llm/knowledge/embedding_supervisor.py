# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Owned llama-server --embedding supervisor, curated allowlist catalog and GGUF manager."""
from __future__ import annotations

import atexit
from contextlib import contextmanager
import fcntl
import os
import re
import subprocess
import threading
import time
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Optional

import requests
import yaml

from nova_contracts.llm import EmbeddingModelInfo, EmbeddingModelsResponse, Outcome
from nova_core.utils.logging import logger
from nova_core.utils.paths import get_config_dir, get_project_root
from nova_llm import llamacpp
from nova_llm.knowledge.config import (
    DEFAULT_EMBEDDING_CONTEXT,
    DEFAULT_EMBEDDING_DIM,
    DEFAULT_EMBEDDING_HOST,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_EMBEDDING_POOLING,
    DEFAULT_EMBEDDING_PORT,
    DEFAULT_MODELS_DIR,
    KnowledgeError,
)
from nova_core.utils.files import atomic_write_text, move_to_trash

VALID_POOLING_MODES = frozenset({"cls", "mean", "last"})
MIN_EMBEDDING_DIM = 64
MAX_EMBEDDING_DIM = 8192
DEFAULT_EMBEDDING_THREADS = 4
DEFAULT_STARTUP_TIMEOUT = 20.0
_DOWNLOAD_CHUNK_BYTES = 256 * 1024
_SAFE_LOCAL_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SAFE_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


@contextmanager
def _settings_file_lock(settings_path: Path) -> Iterator[None]:
    """Serialize read-modify-write access to knowledge_settings.yaml across writers."""
    lock_path = settings_path.with_name(f".{settings_path.name}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)


@dataclass(frozen=True)
class CuratedEmbeddingModel:
    """One allowlisted Hugging Face Hub GGUF embedding model."""

    id: str
    name: str
    repo_id: str
    remote_filename: str
    filename: str
    dim: int
    pooling: str
    context_size: int
    languages: str
    license: str
    size_label: str

    @property
    def download_url(self) -> str:
        return f"https://huggingface.co/{self.repo_id}/resolve/main/{self.remote_filename}"


@dataclass(frozen=True)
class ActiveEmbeddingConfig:
    """Resolved runtime embedding settings for KnowledgeService."""

    model_id: str
    dim: int
    pooling: str
    context_size: int
    url: str
    owned: bool
    pid: Optional[int]
    external: bool = False


_CURATED_SPECS: tuple[CuratedEmbeddingModel, ...] = (
    CuratedEmbeddingModel(
        id="bge-m3",
        name="BGE-M3",
        repo_id="gpustack/bge-m3-GGUF",
        remote_filename="bge-m3-FP16.gguf",
        filename="bge-m3-f16.gguf",
        dim=1024,
        pooling="cls",
        context_size=2048,
        languages="多語（中英混合推薦）",
        license="MIT",
        size_label="~1.1 GB",
    ),
    CuratedEmbeddingModel(
        id="bge-small-zh-v1.5",
        name="BGE-Small-ZH v1.5",
        repo_id="CompendiumLabs/bge-small-zh-v1.5-gguf",
        remote_filename="bge-small-zh-v1.5-q8_0.gguf",
        filename="bge-small-zh-v1.5-q8_0.gguf",
        dim=512,
        pooling="cls",
        context_size=512,
        languages="中文輕量快速",
        license="MIT",
        size_label="~26 MB",
    ),
    CuratedEmbeddingModel(
        id="qwen3-embedding-0.6b",
        name="Qwen3-Embedding-0.6B",
        repo_id="Qwen/Qwen3-Embedding-0.6B-GGUF",
        remote_filename="Qwen3-Embedding-0.6B-Q8_0.gguf",
        filename="Qwen3-Embedding-0.6B-Q8_0.gguf",
        dim=1024,
        pooling="last",
        context_size=2048,
        languages="多語（中英高品質）",
        license="Apache-2.0",
        size_label="~639 MB",
    ),
    CuratedEmbeddingModel(
        id="nomic-embed-text-v1.5",
        name="Nomic-Embed-Text v1.5",
        repo_id="nomic-ai/nomic-embed-text-v1.5-GGUF",
        remote_filename="nomic-embed-text-v1.5.Q4_0.gguf",
        filename="nomic-embed-text-v1.5.Q4_0.gguf",
        dim=768,
        pooling="mean",
        context_size=2048,
        languages="英文為主",
        license="Apache-2.0",
        size_label="~84 MB",
    ),
)

CURATED_MODELS: dict[str, CuratedEmbeddingModel] = {spec.id: spec for spec in _CURATED_SPECS}
_CURATED_FILENAMES: frozenset[str] = frozenset(spec.filename for spec in _CURATED_SPECS)


def _format_bytes(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{int(value)} {unit}" if unit in {"B", "KB"} else f"{value:.1f} {unit}"
        value /= 1024
    return ""


def _safe_local_id(stem: str) -> str:
    cleaned = _SAFE_LOCAL_ID_RE.sub("-", stem).strip("-")
    if not cleaned:
        cleaned = "model"
    return f"local-{cleaned}"[:128]


def _default_health_probe(url: str) -> tuple[bool, str]:
    try:
        resp = requests.get(url, timeout=1.5)
        if resp.status_code == 200:
            return True, ""
        return False, f"嵌入服務回應 HTTP {resp.status_code}"
    except requests.RequestException:
        return False, "無法連線至本機嵌入服務"


def _default_model_probe(base_url: str) -> str:
    """The model alias the server at ``base_url`` serves, or '' when it names none."""
    try:
        data = requests.get(f"{base_url}/models", timeout=1.5).json().get("data")
        return str(data[0]["id"])
    except (requests.RequestException, ValueError, AttributeError, LookupError, TypeError):
        return ""


def _tail_log(path: Optional[Path], lines_count: int = 6) -> str:
    if path is None or not path.is_file():
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return " | ".join(line.strip() for line in lines[-lines_count:] if line.strip())


def _atexit_close(ref: "weakref.ReferenceType[EmbeddingSupervisor]") -> None:
    supervisor = ref()
    if supervisor is not None:
        supervisor.close()


class EmbeddingSupervisor:
    """Supervises the local CPU ``llama-server --embedding`` process and GGUF weights."""

    def __init__(
        self,
        *,
        models_dir: Optional[Path] = None,
        settings_path: Optional[Path] = None,
        log_path: Optional[Path] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
        threads: Optional[int] = None,
        env: Optional[Mapping[str, str]] = None,
        health_probe: Optional[Callable[[str], tuple[bool, str]]] = None,
        model_probe: Optional[Callable[[str], str]] = None,
        port_cleaner: Optional[Callable[[int], None]] = None,
        popen_factory: Optional[Callable[..., Any]] = None,
        binary_finder: Optional[Callable[[], Optional[Path]]] = None,
        startup_timeout: float = DEFAULT_STARTUP_TIMEOUT,
        poll_interval: float = 0.25,
    ) -> None:
        self._env_override = dict(env) if env is not None else None
        raw_models_dir = self._getenv("NOVA_KNOWLEDGE_MODELS_DIR")
        if models_dir is not None:
            self._models_dir = Path(models_dir)
        elif raw_models_dir:
            self._models_dir = Path(raw_models_dir).expanduser()
        else:
            self._models_dir = DEFAULT_MODELS_DIR

        self._settings_path = (
            Path(settings_path)
            if settings_path is not None
            else get_config_dir() / "knowledge_settings.yaml"
        )
        self._log_path = (
            Path(log_path)
            if log_path is not None
            else get_project_root() / "logs" / "embedding-server.log"
        )
        self._host = (host or self._getenv("NOVA_EMBEDDING_HOST") or DEFAULT_EMBEDDING_HOST).strip()
        self._port = self._resolve_port(port)
        self._threads = self._resolve_threads(threads)
        self._health_probe = health_probe or _default_health_probe
        self._model_probe = model_probe or _default_model_probe
        self._port_cleaner = port_cleaner or llamacpp.stop_llama_on_port
        self._popen_factory = popen_factory or subprocess.Popen
        self._binary_finder = binary_finder or llamacpp.find_llama_server
        self._startup_timeout = float(startup_timeout)
        self._poll_interval = float(poll_interval)

        self._lock = threading.RLock()
        self._proc: Optional[Any] = None
        self._log_handle: Optional[Any] = None
        self._running_model_id: str = ""
        self._runtime_selection: Optional[tuple[str, int, str, int]] = None
        self._last_error: str = ""
        self._downloads: dict[str, dict[str, Any]] = {}

        atexit.register(_atexit_close, weakref.ref(self))

    # ------------------------------------------------------------ env & config

    def _getenv(self, key: str) -> str:
        source = self._env_override if self._env_override is not None else os.environ
        return str(source.get(key) or "").strip()

    def _resolve_port(self, explicit: Optional[int]) -> int:
        if explicit is not None:
            return int(explicit)
        raw = self._getenv("NOVA_EMBEDDING_PORT")
        if raw.isdigit() and 1 <= int(raw) <= 65535:
            return int(raw)
        return DEFAULT_EMBEDDING_PORT

    def _resolve_threads(self, explicit: Optional[int]) -> int:
        if explicit is not None and explicit > 0:
            return int(explicit)
        raw = self._getenv("NOVA_EMBEDDING_THREADS")
        if raw.isdigit() and int(raw) > 0:
            return int(raw)
        return DEFAULT_EMBEDDING_THREADS

    @property
    def models_dir(self) -> Path:
        return self._models_dir

    @property
    def local_base_url(self) -> str:
        return f"http://{self._host}:{self._port}/v1"

    @property
    def local_health_url(self) -> str:
        return f"http://{self._host}:{self._port}/health"

    def _is_owned_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _load_yaml_document(self) -> dict[str, Any]:
        if not self._settings_path.is_file():
            return {}
        try:
            loaded = yaml.safe_load(self._settings_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("讀取知識設定檔失敗：%s", type(exc).__name__)
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def _load_embedding_section(self) -> dict[str, Any]:
        doc = self._load_yaml_document()
        section = doc.get("embedding")
        return section if isinstance(section, dict) else {}

    def _save_embedding_section(
        self,
        *,
        model_id: str,
        dim: int,
        pooling: str,
        context_size: int,
        is_local: bool = False,
    ) -> None:
        self._settings_path.parent.mkdir(parents=True, exist_ok=True)
        with _settings_file_lock(self._settings_path):
            payload = self._load_yaml_document()
            existing_section = payload.get("embedding")
            section: dict[str, Any] = (
                dict(existing_section) if isinstance(existing_section, dict) else {}
            )
            local_models = section.get("local_models")
            local_map: dict[str, Any] = dict(local_models) if isinstance(local_models, dict) else {}
            if is_local:
                local_map[model_id] = {
                    "dim": int(dim),
                    "pooling": str(pooling),
                    "context_size": int(context_size),
                }
            section["model_id"] = str(model_id)
            section["dim"] = int(dim)
            section["pooling"] = str(pooling)
            section["context_size"] = int(context_size)
            if local_map:
                section["local_models"] = local_map
            payload["embedding"] = section

            atomic_write_text(
                self._settings_path,
                yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
            )

    def active_config(self) -> ActiveEmbeddingConfig:
        with self._lock:
            section = self._load_embedding_section()
            env_url = self._getenv("NOVA_EMBEDDING_URL").rstrip("/")
            env_model = self._getenv("NOVA_EMBEDDING_MODEL")
            env_dim_raw = self._getenv("NOVA_EMBEDDING_DIM")
            env_pooling = self._getenv("NOVA_EMBEDDING_POOLING").lower()

            url = env_url or self.local_base_url
            is_external = bool(env_url and env_url != self.local_base_url)

            owned = self._is_owned_running()
            pid = int(self._proc.pid) if owned and self._proc is not None else None

            if not is_external and self._runtime_selection is not None:
                rt_model, rt_dim, rt_pooling, rt_ctx = self._runtime_selection
                return ActiveEmbeddingConfig(
                    model_id=rt_model,
                    dim=rt_dim,
                    pooling=rt_pooling,
                    context_size=rt_ctx,
                    url=url,
                    owned=owned,
                    pid=pid,
                    external=False,
                )

            persisted_model = str(section.get("model_id") or "").strip()
            if is_external:
                model_id = env_model or persisted_model or DEFAULT_EMBEDDING_MODEL
            else:
                # Explicit console selection persisted in knowledge_settings.yaml takes
                # precedence over startup env defaults so the active model never splits
                # from the supervised llama-server process.
                model_id = persisted_model or env_model or DEFAULT_EMBEDDING_MODEL

            spec = CURATED_MODELS.get(model_id)
            default_dim = spec.dim if spec is not None else DEFAULT_EMBEDDING_DIM
            default_pooling = spec.pooling if spec is not None else DEFAULT_EMBEDDING_POOLING
            default_ctx = spec.context_size if spec is not None else DEFAULT_EMBEDDING_CONTEXT

            local_saved: dict[str, Any] = {}
            local_models = section.get("local_models")
            if isinstance(local_models, dict) and isinstance(local_models.get(model_id), dict):
                local_saved = local_models[model_id]

            persisted_matches = persisted_model == model_id
            persisted_dim = (
                int(section["dim"])
                if persisted_matches and isinstance(section.get("dim"), int) and section["dim"] > 0
                else None
            )
            env_dim = int(env_dim_raw) if env_dim_raw.isdigit() and int(env_dim_raw) > 0 else None
            local_dim = (
                int(local_saved["dim"])
                if isinstance(local_saved.get("dim"), int) and local_saved["dim"] > 0
                else None
            )
            if is_external:
                dim = env_dim or persisted_dim or local_dim or default_dim
            elif persisted_matches:
                dim = persisted_dim or local_dim or default_dim
            else:
                dim = env_dim or local_dim or default_dim

            persisted_pooling = (
                str(section["pooling"])
                if persisted_matches
                and isinstance(section.get("pooling"), str)
                and section["pooling"] in VALID_POOLING_MODES
                else None
            )
            valid_env_pooling = env_pooling if env_pooling in VALID_POOLING_MODES else None
            local_pooling = (
                str(local_saved["pooling"])
                if isinstance(local_saved.get("pooling"), str)
                and local_saved["pooling"] in VALID_POOLING_MODES
                else None
            )
            if is_external:
                pooling = valid_env_pooling or persisted_pooling or local_pooling or default_pooling
            elif persisted_matches:
                pooling = persisted_pooling or local_pooling or default_pooling
            else:
                pooling = valid_env_pooling or local_pooling or default_pooling

            context_size = default_ctx
            if (
                persisted_matches
                and isinstance(section.get("context_size"), int)
                and section["context_size"] >= 256
            ):
                context_size = int(section["context_size"])
            elif (
                isinstance(local_saved.get("context_size"), int)
                and local_saved["context_size"] >= 256
            ):
                context_size = int(local_saved["context_size"])

            return ActiveEmbeddingConfig(
                model_id=model_id,
                dim=dim,
                pooling=pooling,
                context_size=context_size,
                url=url,
                owned=owned,
                pid=pid,
                external=is_external,
            )

    def _serves(self, model_id: str) -> bool:
        """Whether the healthy server on the local port is ours or serves this model."""
        return self._is_owned_running() or self._model_probe(self.local_base_url) == model_id

    def probe_ready(self) -> tuple[bool, str]:
        cfg = self.active_config()
        probe_url = f"{cfg.url}/models" if cfg.external else self.local_health_url
        ok, err = self._health_probe(probe_url)
        if ok and not cfg.external and not self._serves(cfg.model_id):
            return False, self._last_error or f"埠 {self._port} 上的服務不是目前啟用的嵌入模型"
        if not ok and self._last_error and not err:
            return False, self._last_error
        return ok, err

    # ------------------------------------------------------------ catalog & scan

    def _safe_weight_path(self, filename: str) -> Path:
        root = self._models_dir.resolve()
        candidate = (self._models_dir / filename).resolve()
        if candidate.parent != root:
            raise KnowledgeError("不合法的模型檔案路徑")
        return candidate

    def _scan_local_models(
        self,
        *,
        active_id: str,
        section: dict[str, Any],
    ) -> list[tuple[EmbeddingModelInfo, Path]]:
        if not self._models_dir.is_dir():
            return []
        local_models_cfg = section.get("local_models")
        local_map = local_models_cfg if isinstance(local_models_cfg, dict) else {}

        found: list[tuple[EmbeddingModelInfo, Path]] = []
        used_ids = set(CURATED_MODELS.keys())
        for gguf in sorted(self._models_dir.glob("*.gguf"), key=lambda p: p.name.lower()):
            if not gguf.is_file() or gguf.name.startswith("."):
                continue
            if gguf.name in _CURATED_FILENAMES:
                continue
            base_id = _safe_local_id(gguf.stem)
            model_id = base_id
            suffix = 2
            while model_id in used_ids:
                model_id = f"{base_id}-{suffix}"
                suffix += 1
            used_ids.add(model_id)

            saved = local_map.get(model_id) if isinstance(local_map.get(model_id), dict) else {}
            if not saved and section.get("model_id") == model_id:
                saved = section
            dim = (
                int(saved["dim"])
                if isinstance(saved.get("dim"), int) and saved["dim"] > 0
                else DEFAULT_EMBEDDING_DIM
            )
            pooling = (
                str(saved["pooling"])
                if isinstance(saved.get("pooling"), str)
                and saved["pooling"] in VALID_POOLING_MODES
                else DEFAULT_EMBEDDING_POOLING
            )
            ctx = (
                int(saved["context_size"])
                if isinstance(saved.get("context_size"), int) and saved["context_size"] >= 256
                else DEFAULT_EMBEDDING_CONTEXT
            )
            size_bytes = gguf.stat().st_size
            info = EmbeddingModelInfo(
                id=model_id,
                name=gguf.stem,
                filename=gguf.name,
                dim=dim,
                pooling=pooling,
                context_size=ctx,
                languages="本機自訂",
                license="自訂權重",
                size_label=_format_bytes(size_bytes),
                source="local",
                downloaded=True,
                active=(model_id == active_id),
                download_status="ready",
                downloaded_bytes=size_bytes,
                total_bytes=size_bytes,
                error="",
                repo_id="",
            )
            found.append((info, gguf))
        return found

    def _curated_model_info(
        self,
        spec: CuratedEmbeddingModel,
        *,
        active_id: str,
    ) -> EmbeddingModelInfo:
        path = self._models_dir / spec.filename
        exists = path.is_file()
        file_size = path.stat().st_size if exists else 0
        dl = self._downloads.get(spec.id)
        if dl is not None and dl.get("status") == "downloading":
            download_status = "downloading"
            downloaded_bytes = int(dl.get("downloaded_bytes") or 0)
            total_bytes = int(dl.get("total_bytes") or 0)
            error = ""
        elif exists:
            download_status = "ready"
            downloaded_bytes = file_size
            total_bytes = file_size
            error = ""
        elif dl is not None and dl.get("status") == "failed":
            download_status = "failed"
            downloaded_bytes = int(dl.get("downloaded_bytes") or 0)
            total_bytes = int(dl.get("total_bytes") or 0)
            error = str(dl.get("error") or "")
        else:
            download_status = "idle"
            downloaded_bytes = 0
            total_bytes = 0
            error = ""

        return EmbeddingModelInfo(
            id=spec.id,
            name=spec.name,
            filename=spec.filename,
            dim=spec.dim,
            pooling=spec.pooling,
            context_size=spec.context_size,
            languages=spec.languages,
            license=spec.license,
            size_label=spec.size_label,
            source="curated",
            downloaded=exists,
            active=(spec.id == active_id),
            download_status=download_status,
            downloaded_bytes=downloaded_bytes,
            total_bytes=total_bytes,
            error=error,
            repo_id=spec.repo_id,
        )

    def _find_model_entry(self, model_id: str) -> tuple[EmbeddingModelInfo, Path] | None:
        if not model_id or not _SAFE_MODEL_ID_RE.fullmatch(model_id):
            return None
        cfg = self.active_config()
        spec = CURATED_MODELS.get(model_id)
        if spec is not None:
            info = self._curated_model_info(spec, active_id=cfg.model_id)
            return info, self._models_dir / spec.filename
        section = self._load_embedding_section()
        for info, path in self._scan_local_models(active_id=cfg.model_id, section=section):
            if info.id == model_id:
                return info, path
        return None

    def list_models(self) -> EmbeddingModelsResponse:
        with self._lock:
            cfg = self.active_config()
            section = self._load_embedding_section()
            models: list[EmbeddingModelInfo] = [
                self._curated_model_info(spec, active_id=cfg.model_id)
                for spec in _CURATED_SPECS
            ]
            for local_info, _path in self._scan_local_models(
                active_id=cfg.model_id, section=section
            ):
                models.append(local_info)
        ready, err = self.probe_ready()
        return EmbeddingModelsResponse(
            active_model_id=cfg.model_id,
            embedding_url=cfg.url,
            embedding_owned=cfg.owned,
            embedding_pid=cfg.pid,
            ready=ready,
            error=err if not ready else "",
            models=tuple(models),
        )

    # ------------------------------------------------------------ downloads

    def start_download(self, model_id: str) -> EmbeddingModelInfo:
        clean_id = (model_id or "").strip()
        if not clean_id or not _SAFE_MODEL_ID_RE.fullmatch(clean_id):
            raise KnowledgeError("無效的嵌入模型識別碼")
        spec = CURATED_MODELS.get(clean_id)
        if spec is None:
            raise KnowledgeError("僅允許下載白名單內的官方嵌入模型")

        with self._lock:
            self._models_dir.mkdir(parents=True, exist_ok=True)
            target_path = self._safe_weight_path(spec.filename)
            part_path = self._safe_weight_path(f".{spec.filename}.part")

            if target_path.is_file():
                self._downloads.pop(spec.id, None)
                return self._curated_model_info(spec, active_id=self.active_config().model_id)

            current = self._downloads.get(spec.id)
            if current is not None and current.get("status") == "downloading":
                return self._curated_model_info(spec, active_id=self.active_config().model_id)

            self._downloads[spec.id] = {
                "status": "downloading",
                "downloaded_bytes": 0,
                "total_bytes": 0,
                "error": "",
            }
            thread = threading.Thread(
                target=self._download_worker,
                args=(spec, target_path, part_path),
                name=f"embed-dl-{spec.id}",
                daemon=True,
            )
            thread.start()
            return self._curated_model_info(spec, active_id=self.active_config().model_id)

    def _download_worker(
        self,
        spec: CuratedEmbeddingModel,
        target_path: Path,
        part_path: Path,
    ) -> None:
        written = 0
        total_bytes = 0
        try:
            with requests.get(
                spec.download_url,
                stream=True,
                timeout=(15, 60),
                allow_redirects=True,
            ) as resp:
                resp.raise_for_status()
                raw_len = resp.headers.get("Content-Length") or resp.headers.get("content-length")
                if raw_len and str(raw_len).isdigit():
                    total_bytes = int(raw_len)
                with self._lock:
                    state = self._downloads.get(spec.id)
                    if state is not None:
                        state["total_bytes"] = total_bytes

                with part_path.open("wb") as handle:
                    for chunk in resp.iter_content(chunk_size=_DOWNLOAD_CHUNK_BYTES):
                        if not chunk:
                            continue
                        handle.write(chunk)
                        written += len(chunk)
                        with self._lock:
                            state = self._downloads.get(spec.id)
                            if state is not None:
                                state["downloaded_bytes"] = written
                    handle.flush()
                    os.fsync(handle.fileno())

            os.replace(part_path, target_path)
            with self._lock:
                self._downloads[spec.id] = {
                    "status": "ready",
                    "downloaded_bytes": written,
                    "total_bytes": max(total_bytes, written),
                    "error": "",
                }
            logger.info("嵌入模型下載完成：%s (%s bytes)", spec.id, written)
        except Exception as exc:
            part_path.unlink(missing_ok=True)
            with self._lock:
                self._downloads[spec.id] = {
                    "status": "failed",
                    "downloaded_bytes": written,
                    "total_bytes": total_bytes,
                    "error": f"下載失敗：{exc}",
                }
            logger.warning("嵌入模型下載失敗：%s (%s)", spec.id, type(exc).__name__)

    # ------------------------------------------------------------ owned process

    def _stop_owned_process(self) -> None:
        proc = self._proc
        self._proc = None
        self._running_model_id = ""
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=3)
                except (subprocess.TimeoutExpired, OSError):
                    pass
        if self._log_handle is not None:
            try:
                self._log_handle.close()
            except OSError:
                pass
            self._log_handle = None

    def _start_owned_process(
        self,
        *,
        model_id: str,
        model_path: Path,
        pooling: str,
        context_size: int,
    ) -> None:
        binary = self._binary_finder()
        if binary is None:
            raise KnowledgeError(
                "找不到 llama-server 執行檔，請確認 llama.cpp 已安裝或置於 .local/llama.cpp/build/bin/"
            )
        if not model_path.is_file():
            raise KnowledgeError(f"找不到嵌入模型權重檔：{model_path.name}")

        # A server left on the port (a killed backend, a manual start) would answer
        # the health probe in place of the one started here.
        try:
            self._port_cleaner(self._port)
        except RuntimeError as exc:
            self._last_error = str(exc)
            raise KnowledgeError(self._last_error) from exc

        env = llamacpp.build_server_env(binary)
        env["CUDA_VISIBLE_DEVICES"] = ""
        ctx = max(256, int(context_size))
        cmd = [
            str(binary),
            "-m",
            str(model_path),
            "--alias",
            model_id,
            "--embedding",
            "--pooling",
            pooling,
            "--host",
            self._host,
            "--port",
            str(self._port),
            "-ngl",
            "0",
            "-t",
            str(self._threads),
            "-np",
            "1",
            "-c",
            str(ctx),
            "-b",
            str(ctx),
            "-ub",
            str(ctx),
            "--no-webui",
        ]

        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        log_handle = self._log_path.open("ab")
        log_handle.write(
            f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} nova-avatar 啟動嵌入服務: "
            f"{' '.join(cmd)} =====\n".encode("utf-8")
        )
        log_handle.flush()

        try:
            proc = self._popen_factory(
                cmd,
                cwd=str(binary.parent),
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except Exception as exc:
            log_handle.close()
            raise KnowledgeError(f"無法啟動本機嵌入服務：{type(exc).__name__}") from exc

        self._proc = proc
        self._log_handle = log_handle
        self._running_model_id = model_id
        self._last_error = ""

        deadline = time.monotonic() + self._startup_timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                detail = _tail_log(self._log_path)
                self._stop_owned_process()
                suffix = f"：{detail}" if detail else ""
                self._last_error = f"本機嵌入服務啟動後即退出{suffix}"
                raise KnowledgeError(self._last_error)
            ok, _err = self._health_probe(self.local_health_url)
            if ok:
                logger.info("Owned 嵌入服務已就緒：%s (%s:%s)", model_id, self._host, self._port)
                return
            time.sleep(self._poll_interval)

        self._stop_owned_process()
        self._last_error = "等待本機嵌入服務就緒逾時"
        raise KnowledgeError(self._last_error)

    def ensure_running(self) -> None:
        """Start the owned CPU embedding server if local, not yet healthy, and weight exists."""
        with self._lock:
            cfg = self.active_config()
            if cfg.external:
                return
            ok, _ = self._health_probe(self.local_health_url)
            if ok and self._serves(cfg.model_id):
                return

            entry = self._find_model_entry(cfg.model_id)
            if entry is None:
                logger.warning("尚未找到嵌入模型 %s，略過自動啟動", cfg.model_id)
                return
            info, model_path = entry
            if not info.downloaded or not model_path.is_file():
                logger.info("嵌入模型權重尚未下載（%s），略過自動啟動", model_path.name)
                return
            if self._binary_finder() is None:
                logger.warning("找不到 llama-server，略過嵌入服務自動啟動")
                return

            try:
                self._stop_owned_process()
                self._start_owned_process(
                    model_id=cfg.model_id,
                    model_path=model_path,
                    pooling=cfg.pooling,
                    context_size=cfg.context_size,
                )
            except KnowledgeError as exc:
                self._last_error = str(exc)
                logger.warning("自動啟動嵌入服務失敗：%s", exc)

    def activate_model(
        self,
        model_id: str,
        *,
        dim: Optional[int] = None,
        pooling: Optional[str] = None,
    ) -> EmbeddingModelsResponse:
        clean_id = (model_id or "").strip()
        if not clean_id or not _SAFE_MODEL_ID_RE.fullmatch(clean_id):
            raise KnowledgeError("無效的嵌入模型識別碼")

        if dim is not None:
            if (
                not isinstance(dim, int)
                or isinstance(dim, bool)
                or not (MIN_EMBEDDING_DIM <= dim <= MAX_EMBEDDING_DIM)
            ):
                raise KnowledgeError(
                    f"向量維度須為 {MIN_EMBEDDING_DIM} 至 {MAX_EMBEDDING_DIM} 的整數"
                )
        if pooling is not None:
            pooling = pooling.strip().lower()
            if pooling not in VALID_POOLING_MODES:
                raise KnowledgeError("不支援的 pooling 模式（僅支援 cls、mean、last）")

        with self._lock:
            cfg = self.active_config()
            if cfg.external:
                raise KnowledgeError(
                    "目前已設定外部嵌入服務位址（NOVA_EMBEDDING_URL），無法從控制台切換本機嵌入模型"
                )

            entry = self._find_model_entry(clean_id)
            if entry is None:
                raise KnowledgeError("找不到指定的嵌入模型")
            info, model_path = entry
            if not info.downloaded or not model_path.is_file():
                raise KnowledgeError("請先下載此嵌入模型權重後再啟用")

            effective_dim = dim if dim is not None else info.dim
            effective_pooling = pooling if pooling is not None else info.pooling
            effective_ctx = info.context_size

            if self._binary_finder() is None:
                raise KnowledgeError(
                    "找不到 llama-server 執行檔，請確認 llama.cpp 已安裝或置於 .local/llama.cpp/build/bin/"
                )
            self._stop_owned_process()
            try:
                self._start_owned_process(
                    model_id=clean_id,
                    model_path=model_path,
                    pooling=effective_pooling,
                    context_size=effective_ctx,
                )
            except KnowledgeError:
                # Nothing is saved yet, so this starts the previous model again.
                self.ensure_running()
                raise

            self._save_embedding_section(
                model_id=clean_id,
                dim=effective_dim,
                pooling=effective_pooling,
                context_size=effective_ctx,
                is_local=(info.source == "local"),
            )
            self._runtime_selection = (
                clean_id,
                effective_dim,
                effective_pooling,
                effective_ctx,
            )

        return self.list_models()

    def delete_weight(self, model_id: str) -> Outcome:
        clean_id = (model_id or "").strip()
        if not clean_id or not _SAFE_MODEL_ID_RE.fullmatch(clean_id):
            raise KnowledgeError("無效的嵌入模型識別碼")

        with self._lock:
            cfg = self.active_config()
            if clean_id == cfg.model_id or (
                self._is_owned_running() and clean_id == self._running_model_id
            ):
                raise KnowledgeError(
                    "無法刪除目前啟用中的嵌入模型，請先切換至其他模型後再試",
                    status_code=409,
                )
            dl = self._downloads.get(clean_id)
            if dl is not None and dl.get("status") == "downloading":
                raise KnowledgeError("此模型正在下載中，請稍後再試", status_code=409)

            entry = self._find_model_entry(clean_id)
            if entry is None:
                return Outcome(done=False)
            info, model_path = entry
            if not model_path.is_file():
                return Outcome(done=False)

            resolved = self._safe_weight_path(info.filename)
            move_to_trash(resolved, self._models_dir / ".deleted")
            self._downloads.pop(clean_id, None)
            return Outcome(done=True)

    def close(self) -> None:
        with self._lock:
            self._stop_owned_process()
