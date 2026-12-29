# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Modified by HongXian0903, 2026. See LICENSE and NOTICE.

"""路徑解析工具"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

# 專案根目錄
PROJECT_ROOT = Path(__file__).parent.parent.parent.absolute()

# 各資源目錄
MODELS_DIR = PROJECT_ROOT / "models"
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = PROJECT_ROOT / "config"

# MuseTalk 硬體快取路徑欄位（由 config loader 與 avatar factory 共用）
MUSETALK_CACHE_PATH_FIELDS: tuple[str, ...] = (
    "vae_engine_path",
    "tiny_vae_path",
    "tiny_vae_engine_path",
    "unet_engine_path",
)


def get_project_root() -> Path:
    """獲取專案根目錄"""
    return PROJECT_ROOT


def get_models_dir() -> Path:
    """獲取模型目錄"""
    return MODELS_DIR


def get_data_dir() -> Path:
    """獲取資料目錄"""
    return DATA_DIR


def get_config_dir() -> Path:
    """獲取配置目錄"""
    return CONFIG_DIR


def _resolve_env_dir(
    env_var: str,
    default: Path,
    *,
    getenv: Callable[[str], str] | None = None,
) -> Path:
    raw = (getenv(env_var) if getenv is not None else os.getenv(env_var, "")).strip()
    if not raw:
        return default
    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        return candidate
    return (PROJECT_ROOT / candidate).resolve()


def get_state_dir(*, getenv: Callable[[str], str] | None = None) -> Path:
    """獲取可變執行期覆蓋設定目錄（未設定時回退至 config/）。"""
    return _resolve_env_dir("NOVA_AVATAR_STATE_DIR", get_config_dir(), getenv=getenv)


def get_secrets_dir() -> Path:
    """獲取伺服器端機密憑證目錄（未設定時回退至 config/）。"""
    return _resolve_env_dir("NOVA_AVATAR_SECRETS_DIR", get_config_dir())


def resolve_secret_file(
    relpath: Path | str,
    *,
    project_root: Path | None = None,
) -> tuple[Path, str, Path | None]:
    """解析伺服器端機密檔案路徑，回傳 ``(file_path, source_label, active_secrets_dir)``。"""
    rel = Path(relpath)
    if project_root is not None:
        return Path(project_root) / rel, str(rel), None
    if os.getenv("NOVA_AVATAR_SECRETS_DIR", "").strip():
        secrets_dir = get_secrets_dir()
        return secrets_dir / rel.name, f"secrets/{rel.name}", secrets_dir
    return get_project_root() / rel, str(rel), None


def get_cache_dir() -> Path:
    """獲取硬體綁定快取目錄（未設定時回退至 .local/jetson/）。"""
    return _resolve_env_dir("NOVA_AVATAR_CACHE_DIR", PROJECT_ROOT / ".local" / "jetson")


def resolve_cache_path(path: str) -> str:
    """將指向 .local/jetson/ 的預設快取路徑重導向至 NOVA_AVATAR_CACHE_DIR（若已設定）。"""
    if not path:
        return ""
    if not os.getenv("NOVA_AVATAR_CACHE_DIR", "").strip():
        return path
    normalized = path.strip()
    if normalized.startswith("./"):
        normalized = normalized[2:]
    prefix = ".local/jetson"
    if normalized == prefix:
        return str(get_cache_dir())
    if normalized.startswith(f"{prefix}/"):
        rel = normalized[len(prefix) + 1:]
        return str(get_cache_dir() / rel)
    return path
