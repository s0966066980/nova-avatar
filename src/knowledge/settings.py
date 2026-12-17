# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Per-avatar knowledge scope, strict grounding rules, and legacy migration."""
from __future__ import annotations

import fcntl
import re
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import Any, Iterator

import yaml

from src.avatars.catalog import is_safe_avatar_id
from src.config.locale import normalize_locale
from src.utils.files import atomic_write_text
from src.utils.logging import logger
from src.utils.paths import get_state_dir

_DEFAULT_SETTINGS_FILE = get_state_dir() / "knowledge_settings.yaml"
_DEFAULT_LEGACY_FILE = get_state_dir() / "ragflow_settings.yaml"
SETTINGS_FILE = _DEFAULT_SETTINGS_FILE
LEGACY_SETTINGS_FILE = _DEFAULT_LEGACY_FILE


def _settings_file(settings_path: Path | None = None) -> Path:
    if settings_path is not None:
        return Path(settings_path)
    if SETTINGS_FILE != _DEFAULT_SETTINGS_FILE:
        return Path(SETTINGS_FILE)
    return get_state_dir() / "knowledge_settings.yaml"

_LOCK = RLock()
_KNOWLEDGE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
MAX_DATASETS = 8
MAX_DOCUMENTS = 200
MAX_REFUSAL_MESSAGE_CHARS = 300
DEFAULT_REFUSAL_MESSAGE = "抱歉，目前的知識庫中找不到足夠的相關資料，無法確認此問題，建議洽詢現場或客服人員。"
DEFAULT_ENGLISH_REFUSAL_MESSAGE = (
    "Sorry, I couldn't find enough relevant information in the knowledge base to confirm this question. "
    "Please contact on-site or customer support staff."
)
DEFAULT_JAPANESE_REFUSAL_MESSAGE = (
    "申し訳ありませんが、現在のナレッジベースに関連情報が十分に見つからないため、このご質問にはお答えできません。"
    "現地スタッフまたはサポート窓口までお問い合わせください。"
)
DEFAULT_KOREAN_REFUSAL_MESSAGE = (
    "죄송합니다. 현재 지식 베이스에서 충분한 관련 정보를 찾을 수 없어 이 질문에 대해 확인해 드릴 수 없습니다. "
    "현장 직원이나 고객 지원팀에 문의해 주세요."
)
DEFAULT_REFUSAL_MESSAGES: dict[str, str] = {
    "zh-TW": DEFAULT_REFUSAL_MESSAGE,
    "en-US": DEFAULT_ENGLISH_REFUSAL_MESSAGE,
    "ja-JP": DEFAULT_JAPANESE_REFUSAL_MESSAGE,
    "ko-KR": DEFAULT_KOREAN_REFUSAL_MESSAGE,
}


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


def _atomic_write_yaml(settings_path: Path, payload: dict[str, Any], *, header: str = "") -> None:
    body = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
    atomic_write_text(settings_path, f"{header}{body}" if header else body)


def _normalize_refusal_message(value: Any, *, strict: bool = False) -> str:
    if value is None:
        return DEFAULT_REFUSAL_MESSAGE
    if not isinstance(value, str):
        if strict:
            raise ValueError("拒答訊息必須是文字")
        return DEFAULT_REFUSAL_MESSAGE
    cleaned = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", value).strip()
    if len(cleaned) > MAX_REFUSAL_MESSAGE_CHARS:
        if strict:
            raise ValueError(f"拒答訊息不可超過 {MAX_REFUSAL_MESSAGE_CHARS} 字")
        cleaned = cleaned[:MAX_REFUSAL_MESSAGE_CHARS].strip()
    return cleaned or DEFAULT_REFUSAL_MESSAGE


def resolve_refusal_message(settings_snapshot: dict[str, Any] | None, locale: str = "zh-TW") -> str:
    """Return the configured refusal message, localizing the default copy for the session locale."""
    raw = settings_snapshot.get("refusal_message") if isinstance(settings_snapshot, dict) else None
    message = _normalize_refusal_message(raw)
    if message == DEFAULT_REFUSAL_MESSAGE:
        return DEFAULT_REFUSAL_MESSAGES[normalize_locale(locale)]
    return message


def _legacy_settings_path(settings_path: Path | None = None) -> Path:
    default_target = _settings_file()
    target = Path(settings_path) if settings_path is not None else default_target
    if target == default_target and LEGACY_SETTINGS_FILE != _DEFAULT_LEGACY_FILE:
        return Path(LEGACY_SETTINGS_FILE)
    return target.with_name("ragflow_settings.yaml")


def _migrate_legacy_ragflow_settings_unlocked(settings_path: Path | None = None) -> dict[str, Any] | None:
    target = _settings_file(settings_path)
    legacy_path = _legacy_settings_path(target)
    if target.exists() or not legacy_path.is_file():
        return None
    try:
        raw = yaml.safe_load(legacy_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        logger.warning(f"讀取舊版 RAGFlow 設定以遷移失敗: {type(exc).__name__}")
        return None
    if not isinstance(raw, dict):
        return None
    legacy_avatars = raw.get("avatars")
    migrated_avatars: dict[str, Any] = {}
    if isinstance(legacy_avatars, dict):
        for avatar_id, entry in legacy_avatars.items():
            if not isinstance(avatar_id, str) or not is_safe_avatar_id(avatar_id) or len(avatar_id) > 128:
                continue
            if not isinstance(entry, dict):
                continue
            strict_raw = entry.get("strict_grounding")
            migrated_avatars[avatar_id] = {
                "enabled": False,
                "dataset_ids": [],
                "document_ids": [],
                "strict_grounding": strict_raw if isinstance(strict_raw, bool) else True,
                "refusal_message": _normalize_refusal_message(entry.get("refusal_message")),
            }
    payload: dict[str, Any] = {"avatars": migrated_avatars}
    _atomic_write_yaml(
        target,
        payload,
        header="# Per-avatar knowledge retrieval choices (migrated from ragflow_settings.yaml).\n",
    )
    logger.info("已自動從 ragflow_settings.yaml 遷移 %d 筆數位人知識庫拒答設定", len(migrated_avatars))
    return payload


def _read_yaml_unlocked(settings_path: Path | None = None) -> dict[str, Any]:
    target = _settings_file(settings_path)
    if not target.exists():
        return {"avatars": {}}
    try:
        payload = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        if not isinstance(payload, dict):
            return {"avatars": {}}
        result = dict(payload)
        avatars = result.get("avatars")
        result["avatars"] = dict(avatars) if isinstance(avatars, dict) else {}
        return result
    except Exception as exc:
        logger.warning(f"讀取知識範圍設定失敗: {type(exc).__name__}")
        return {"avatars": {}}


def _load() -> dict[str, Any]:
    target = _settings_file()
    if not target.exists() and _legacy_settings_path(target).is_file():
        with _settings_file_lock(target):
            if not target.exists():
                migrated = _migrate_legacy_ragflow_settings_unlocked(target)
                if migrated is not None:
                    return migrated
            return _read_yaml_unlocked(target)
    return _read_yaml_unlocked(target)


def load_embedding_section(settings_path: Path | None = None) -> dict[str, Any]:
    """Return the persisted ``embedding`` section from ``knowledge_settings.yaml``."""
    target = _settings_file(settings_path)
    with _LOCK:
        doc = _read_yaml_unlocked(target)
    section = doc.get("embedding")
    return dict(section) if isinstance(section, dict) else {}


def save_embedding_section(
    *,
    model_id: str,
    dim: int,
    pooling: str,
    context_size: int,
    is_local: bool = False,
    settings_path: Path | None = None,
) -> dict[str, Any]:
    """Atomically persist the active embedding model settings while preserving avatar scopes."""
    target = _settings_file(settings_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, _settings_file_lock(target):
        if not target.exists() and _legacy_settings_path(target).is_file():
            migrated = _migrate_legacy_ragflow_settings_unlocked(target)
            payload = migrated if migrated is not None else {"avatars": {}}
        else:
            payload = _read_yaml_unlocked(target)
        existing_section = payload.get("embedding")
        section: dict[str, Any] = (
            dict(existing_section) if isinstance(existing_section, dict) else {}
        )
        local_models = section.get("local_models")
        local_map: dict[str, Any] = dict(local_models) if isinstance(local_models, dict) else {}
        if is_local:
            local_map[str(model_id)] = {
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
        _atomic_write_yaml(target, payload)
    return dict(section)


def knowledge_id(value: Any) -> str:
    if not isinstance(value, str) or not _KNOWLEDGE_ID.fullmatch(value):
        raise ValueError("知識庫或文件識別碼不正確")
    return value


def model_id(value: Any) -> str:
    if not isinstance(value, str) or not _MODEL_ID.fullmatch(value) or ".." in value:
        raise ValueError("嵌入模型識別碼不正確")
    return value


def _filter_ids(raw: Any, limit: int) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [
        item for item in raw[:limit]
        if isinstance(item, str) and _KNOWLEDGE_ID.fullmatch(item)
    ]


def avatar_settings(avatar_id: str) -> dict[str, Any]:
    """Return an immutable-by-convention snapshot for one conversation turn."""
    if not is_safe_avatar_id(avatar_id):
        return {
            "enabled": False,
            "dataset_ids": [],
            "document_ids": [],
            "strict_grounding": True,
            "refusal_message": DEFAULT_REFUSAL_MESSAGE,
        }
    with _LOCK:
        data = _load()["avatars"].get(avatar_id, {})
    if not isinstance(data, dict):
        data = {}
    strict_raw = data.get("strict_grounding")
    return {
        "enabled": data.get("enabled") is True,
        "dataset_ids": _filter_ids(data.get("dataset_ids"), MAX_DATASETS),
        "document_ids": _filter_ids(data.get("document_ids"), MAX_DOCUMENTS),
        "strict_grounding": strict_raw if isinstance(strict_raw, bool) else True,
        "refusal_message": _normalize_refusal_message(data.get("refusal_message")),
    }


def _validate_id_list(ids: Any, *, limit: int, label: str) -> list[str]:
    if not isinstance(ids, list) or len(ids) > limit:
        raise ValueError(f"{label}最多只能選擇 {limit} 個")
    for item in ids:
        knowledge_id(item)
    if len(set(ids)) != len(ids):
        raise ValueError(f"{label}不可重複選擇")
    return list(ids)


def save_avatar_settings(
    avatar_id: str,
    *,
    enabled: Any,
    dataset_ids: Any,
    document_ids: Any = None,
    strict_grounding: Any = True,
    refusal_message: Any = None,
) -> dict[str, Any]:
    if not is_safe_avatar_id(avatar_id) or len(avatar_id) > 128:
        raise ValueError("數位人識別碼不正確")
    if not isinstance(enabled, bool):
        raise ValueError("啟用狀態必須是布林值")
    if not isinstance(strict_grounding, bool):
        raise ValueError("嚴格依據拒答模式必須是布林值")

    datasets = _validate_id_list(dataset_ids, limit=MAX_DATASETS, label="知識庫")
    documents = _validate_id_list(
        [] if document_ids is None else document_ids,
        limit=MAX_DOCUMENTS,
        label="指定文件",
    )
    if enabled and not datasets:
        raise ValueError("啟用檢索前請先選擇知識庫")
    if documents and not datasets:
        raise ValueError("指定文件前請先選擇所屬知識庫")
    normalized_refusal = _normalize_refusal_message(refusal_message, strict=True)

    entry = {
        "enabled": enabled,
        "dataset_ids": datasets,
        "document_ids": documents,
        "strict_grounding": strict_grounding,
        "refusal_message": normalized_refusal,
    }

    target = _settings_file()
    with _LOCK, _settings_file_lock(target):
        if not target.exists() and _legacy_settings_path(target).is_file():
            migrated = _migrate_legacy_ragflow_settings_unlocked(target)
            payload = migrated if migrated is not None else {"avatars": {}}
        else:
            payload = _read_yaml_unlocked(target)
        payload["avatars"][avatar_id] = entry
        _atomic_write_yaml(
            target,
            payload,
            header="# Per-avatar knowledge retrieval choices.\n",
        )
    return dict(entry)


def _avatars_referencing_id(target_id: str, field: str) -> list[str]:
    with _LOCK:
        avatars = _load()["avatars"]
    refs: list[str] = []
    for avatar_id, entry in avatars.items():
        if not isinstance(avatar_id, str) or not isinstance(entry, dict):
            continue
        ids = entry.get(field)
        if isinstance(ids, list) and target_id in ids:
            refs.append(avatar_id)
    return sorted(refs)


def referencing_avatars(dataset_id: str) -> list[str]:
    """Return sorted avatar IDs in knowledge_settings.yaml referencing ``dataset_id``."""
    return _avatars_referencing_id(dataset_id, "dataset_ids")


def referencing_document_avatars(document_id: str) -> list[str]:
    """Return sorted avatar IDs in knowledge_settings.yaml referencing ``document_id``."""
    return _avatars_referencing_id(document_id, "document_ids")


def validate_selection(value: Any) -> dict[str, Any]:
    """Validate an explicit dataset and document retrieval scope."""
    if not isinstance(value, dict) or set(value) - {
        "enabled",
        "dataset_ids",
        "document_scope",
        "document_ids",
    }:
        raise ValueError("知識範圍含未知欄位或格式不正確")
    enabled = value.get("enabled")
    if not isinstance(enabled, bool):
        raise ValueError("檢索啟用狀態必須是布林值")
    datasets = value.get("dataset_ids")
    documents = value.get("document_ids", [])
    for ids, limit in ((datasets, MAX_DATASETS), (documents, MAX_DOCUMENTS)):
        if not isinstance(ids, list) or len(ids) > limit:
            raise ValueError(f"知識庫最多 {MAX_DATASETS} 個、指定文件最多 {MAX_DOCUMENTS} 份")
        for item in ids:
            knowledge_id(item)
        if len(set(ids)) != len(ids):
            raise ValueError("知識庫或文件不可重複選擇")
    scope = value.get("document_scope", "selected" if documents else "all")
    if not isinstance(scope, str) or scope not in {"all", "selected"}:
        raise ValueError("請選擇全部文件或指定文件")
    if enabled and not datasets:
        raise ValueError("啟用檢索前請選擇知識庫")
    if enabled and scope == "selected" and not documents:
        raise ValueError("指定文件模式至少需選擇一份文本")
    if documents and not datasets:
        raise ValueError("指定文件前請選擇所屬知識庫")
    return {
        "enabled": enabled,
        "dataset_ids": list(datasets),
        "document_scope": scope,
        "document_ids": list(documents) if scope == "selected" else [],
    }
