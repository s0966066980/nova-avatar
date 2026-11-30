# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Console API for local knowledge bases, documents, and retrieval."""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
from pathlib import Path

from aiohttp import web

from nova_contracts.common import ServiceError
from nova_contracts.llm import (
    CreateDatasetRequest,
    DeleteDatasetRequest,
    DeleteDocumentRequest,
    DocumentsQuery,
    ReindexDatasetRequest,
    RetrievalRequest,
    UploadDocumentRequest,
)
from nova_core.profiles.knowledge_scope import (
    avatar_settings,
    knowledge_id,
    referencing_avatars,
    save_avatar_settings,
    validate_selection,
)
from nova_core.server.state import state
from nova_core.utils.avatar_ids import is_safe_avatar_id

ALLOWED_DOCUMENT_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".docx"})
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
_MAX_DOCUMENT_B64_CHARS = ((MAX_DOCUMENT_BYTES + 2) // 3) * 4


def _json(data: dict, status: int = 200) -> web.Response:
    return web.Response(
        status=status,
        content_type="application/json",
        text=json.dumps(data, ensure_ascii=False),
    )


def _avatar_id(value: object) -> str:
    avatar_id = value.strip() if isinstance(value, str) else ""
    if not is_safe_avatar_id(avatar_id) or len(avatar_id) > 128:
        raise ValueError("數位人識別碼不正確")
    return avatar_id


def _safe_document_filename(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("請提供有效的文件檔名")
    name = value.strip()
    if (
        not name
        or len(name) > 255
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or "\x00" in name
        or Path(name).name != name
    ):
        raise ValueError("文件檔名不可包含路徑或非法字元")
    if Path(name).suffix.lower() not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise ValueError("僅支援 .txt、.md、.pdf、.docx 文件格式")
    return name


def _encode_document_b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _validate_document_b64(raw_b64: str) -> str:
    if len(raw_b64) > _MAX_DOCUMENT_B64_CHARS:
        raise ValueError("文件大小不可超過 20 MB")
    try:
        decoded = base64.b64decode(raw_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("文件內容編碼不正確") from exc
    if len(decoded) > MAX_DOCUMENT_BYTES:
        raise ValueError("文件大小不可超過 20 MB")
    return raw_b64


def _collect_profiles() -> list[dict]:
    roles = getattr(state, "roles", None)
    if roles is None:
        return []
    seen: dict[str, dict] = {}
    store = getattr(roles, "store", None)
    if store is not None and hasattr(store, "load"):
        for profile in store.load().get("profiles") or []:
            if isinstance(profile, dict) and isinstance(profile.get("id"), str):
                seen[profile["id"]] = profile
    live_profiles = getattr(roles, "profiles", None)
    if isinstance(live_profiles, dict):
        for profile_id, profile in live_profiles.items():
            if isinstance(profile, dict) and profile_id not in seen:
                seen[str(profile_id)] = profile
    return list(seen.values())


def _find_dataset_references(dataset_id: str) -> list[str]:
    refs: list[str] = []
    for profile in _collect_profiles():
        rag = profile.get("rag")
        if isinstance(rag, dict) and dataset_id in (rag.get("dataset_ids") or []):
            label = str(profile.get("name") or profile.get("id") or "未命名角色")
            if label not in refs:
                refs.append(label)
    for avatar_id in referencing_avatars(dataset_id):
        label = f"數位人 {avatar_id}"
        if label not in refs:
            refs.append(label)
    return refs


def _find_document_references(document_id: str) -> list[str]:
    refs: list[str] = []
    for profile in _collect_profiles():
        rag = profile.get("rag")
        if isinstance(rag, dict) and document_id in (rag.get("document_ids") or []):
            label = str(profile.get("name") or profile.get("id") or "未命名角色")
            if label not in refs:
                refs.append(label)
    return refs


async def _parse_document_upload(request: web.Request) -> tuple[str, str]:
    if request.content_type.startswith("multipart/"):
        reader = await request.multipart()
        while (part := await reader.next()) is not None:
            if part.name != "file":
                continue
            filename = _safe_document_filename(part.filename)
            data = bytearray()
            while chunk := await part.read_chunk():
                data.extend(chunk)
                if len(data) > MAX_DOCUMENT_BYTES:
                    raise ValueError("文件大小不可超過 20 MB")
            content_b64 = await asyncio.to_thread(_encode_document_b64, bytes(data))
            return filename, content_b64
        raise ValueError("請以 file 欄位上傳文件")

    payload = await request.json()
    if not isinstance(payload, dict):
        raise ValueError("上傳內容必須是物件")
    filename = _safe_document_filename(payload.get("filename"))
    raw_b64 = payload.get("content_b64")
    if not isinstance(raw_b64, str):
        raise ValueError("文件內容編碼不正確")
    content_b64 = await asyncio.to_thread(_validate_document_b64, raw_b64)
    return filename, content_b64


async def knowledge_status(request: web.Request) -> web.Response:
    status = await asyncio.to_thread(state.llm.knowledge_status)
    return _json({"code": 0, "data": status.model_dump()})


async def get_knowledge_settings(request: web.Request) -> web.Response:
    try:
        avatar_id = _avatar_id(request.query.get("avatar_id"))
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    status = await asyncio.to_thread(state.llm.knowledge_status)
    settings = await asyncio.to_thread(avatar_settings, avatar_id)
    return _json({
        "code": 0,
        "data": {
            "avatar_id": avatar_id,
            **settings,
            "configured": status.configured,
            "ready": status.ready,
            "embedding_model": status.embedding_model,
            "embedding_dim": status.embedding_dim,
        },
    })


async def put_knowledge_settings(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("設定內容必須是物件")
        avatar_id = _avatar_id(payload.get("avatar_id"))
        settings = await asyncio.to_thread(
            save_avatar_settings,
            avatar_id,
            enabled=payload.get("enabled"),
            dataset_ids=payload.get("dataset_ids"),
        )
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    return _json({"code": 0, "data": {"avatar_id": avatar_id, **settings}})


async def list_knowledge_datasets(request: web.Request) -> web.Response:
    try:
        result = await state.llm.list_datasets()
    except ServiceError as exc:
        return _json({"code": -1, "msg": str(exc), "data": {"status": "unavailable"}}, status=503)
    return _json({
        "code": 0,
        "data": {
            "status": "ready",
            "datasets": [dataset.model_dump() for dataset in result.datasets],
        },
    })


async def create_knowledge_dataset(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("知識庫內容必須是物件")
        raw_name = payload.get("name")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        if not name or len(name) > 128:
            raise ValueError("知識庫名稱須為 1 至 128 字")
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        dataset = await state.llm.create_dataset(CreateDatasetRequest(name=name))
    except ServiceError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=503)
    return _json({"code": 0, "data": dataset.model_dump()})


async def delete_knowledge_dataset(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    refs = await asyncio.to_thread(_find_dataset_references, dataset_id)
    if refs:
        return _json(
            {
                "code": -1,
                "msg": f"此知識庫正被以下角色或設定使用，無法刪除：{'、'.join(refs)}。請先解除選取後再試。",
            },
            status=409,
        )
    try:
        outcome = await state.llm.delete_dataset(DeleteDatasetRequest(dataset_id=dataset_id))
    except ServiceError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=503)
    if not outcome.done:
        return _json({"code": -1, "msg": "找不到指定的知識庫"}, status=404)
    return _json({"code": 0, "data": {"deleted": True}})


async def reindex_knowledge_dataset(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        result = await state.llm.reindex_dataset(ReindexDatasetRequest(dataset_id=dataset_id))
    except ServiceError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=503)
    return _json({"code": 0, "data": result.model_dump()})


async def list_knowledge_documents(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        page = int(request.query.get("page", "1"))
        if not 1 <= page <= 10000:
            raise ValueError("文件頁碼不正確")
    except (ValueError, TypeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        result = await state.llm.list_documents(DocumentsQuery(dataset_id=dataset_id, page=page))
    except ServiceError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=503)
    return _json({"code": 0, "data": result.model_dump()})


async def upload_knowledge_document(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        filename, content_b64 = await _parse_document_upload(request)
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        document = await state.llm.upload_document(
            UploadDocumentRequest(
                dataset_id=dataset_id,
                filename=filename,
                content_b64=content_b64,
            )
        )
    except ServiceError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=503)
    return _json({"code": 0, "data": document.model_dump()})


async def delete_knowledge_document(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        document_id = knowledge_id(request.match_info["document_id"])
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    refs = await asyncio.to_thread(_find_document_references, document_id)
    if refs:
        return _json(
            {
                "code": -1,
                "msg": f"此文件正被以下角色設定使用，無法刪除：{'、'.join(refs)}。請先解除選取後再試。",
            },
            status=409,
        )
    try:
        outcome = await state.llm.delete_document(
            DeleteDocumentRequest(dataset_id=dataset_id, document_id=document_id)
        )
    except ServiceError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=503)
    if not outcome.done:
        return _json({"code": -1, "msg": "找不到指定的文件"}, status=404)
    return _json({"code": 0, "data": {"deleted": True}})


async def test_knowledge_retrieval(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("測試內容必須是物件")
        question = str(payload.get("question") or "").strip()
        if not question or len(question) > 2000:
            raise ValueError("測試問題須為 1 至 2000 字")
        if "profile_id" in payload:
            _avatar_id(payload["profile_id"])
            if "selection" in payload:
                selection = validate_selection(payload["selection"])
            else:
                roles = getattr(state, "roles", None)
                if roles is None:
                    raise ValueError("角色設定服務尚未初始化")
                loaded = await asyncio.to_thread(roles.store.load)
                profile = next(
                    (p for p in loaded["profiles"] if p["id"] == payload["profile_id"]),
                    None,
                )
                if profile is None:
                    raise ValueError("找不到數位人設定檔")
                selection = validate_selection(profile["rag"])
        else:
            avatar_id = _avatar_id(payload.get("avatar_id"))
            selection = await asyncio.to_thread(avatar_settings, avatar_id)
        if not selection["dataset_ids"]:
            raise ValueError("請先儲存知識庫選擇")
        if selection.get("document_scope") == "selected" and not selection.get("document_ids"):
            raise ValueError("指定文件模式至少需選擇一份文本")
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        result = await state.llm.retrieve(
            RetrievalRequest(
                question=question,
                dataset_ids=tuple(selection["dataset_ids"]),
                document_ids=(
                    tuple(selection["document_ids"])
                    if selection.get("document_scope") == "selected"
                    else ()
                ),
            )
        )
    except ServiceError as exc:
        return _json({"code": -1, "msg": str(exc), "data": {"status": "unavailable"}}, status=503)
    return _json({"code": 0, "data": result.model_dump(mode="json")})
