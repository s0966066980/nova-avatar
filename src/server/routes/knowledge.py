# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Console API for local knowledge bases, documents, embedding weights, and retrieval."""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
from pathlib import Path

from aiohttp import web

from src.avatars.catalog import is_safe_avatar_id
from src.knowledge.config import DEFAULT_MAX_UPLOAD_BYTES, KnowledgeError
from src.knowledge.embedding_supervisor import (
    MAX_EMBEDDING_DIM,
    MIN_EMBEDDING_DIM,
    VALID_POOLING_MODES,
)
from src.knowledge.schemas import (
    ActivateEmbeddingModelRequest,
    CreateDatasetRequest,
    CreateTextDocumentRequest,
    DeleteDatasetRequest,
    DeleteDocumentRequest,
    DeleteEmbeddingWeightRequest,
    DocumentChunksQuery,
    DocumentContentQuery,
    DocumentsQuery,
    DownloadEmbeddingModelRequest,
    ReindexDatasetRequest,
    RetrievalRequest,
    UpdateDatasetRequest,
    UpdateDocumentRequest,
    UploadDocumentRequest,
)
from src.knowledge.service import get_knowledge_service
from src.knowledge.settings import (
    avatar_settings,
    knowledge_id,
    model_id as validate_model_id,
    referencing_avatars,
    referencing_document_avatars,
    save_avatar_settings,
    validate_selection,
)

ALLOWED_DOCUMENT_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".docx"})
MAX_DOCUMENT_BYTES = DEFAULT_MAX_UPLOAD_BYTES
MAX_NOTE_BYTES = 5 * 1024 * 1024
_MAX_DOCUMENT_B64_CHARS = ((MAX_DOCUMENT_BYTES + 2) // 3) * 4


def _json(data: dict, status: int = 200) -> web.Response:
    return web.Response(
        status=status,
        content_type="application/json",
        text=json.dumps(data, ensure_ascii=False),
    )


def _knowledge_error_status(exc: KnowledgeError) -> int:
    if exc.status_code in {404, 409}:
        return exc.status_code
    return 503


def _knowledge_error_response(
    exc: KnowledgeError, *, unavailable_data: bool = False
) -> web.Response:
    status = _knowledge_error_status(exc)
    payload: dict = {"code": -1, "msg": str(exc)}
    if unavailable_data and status == 503:
        payload["data"] = {"status": "unavailable"}
    return _json(payload, status=status)


def _avatar_id(value: object) -> str:
    avatar_id = value.strip() if isinstance(value, str) else ""
    if not is_safe_avatar_id(avatar_id) or len(avatar_id) > 128:
        raise ValueError("數位人識別碼不正確")
    return avatar_id


def _dataset_name(value: object) -> str:
    name = value.strip() if isinstance(value, str) else ""
    if not name or len(name) > 128:
        raise ValueError("知識庫名稱須為 1 至 128 字")
    return name


def _safe_document_name(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("請提供有效的文件名稱")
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
        raise ValueError("文件名稱須為 1 至 255 字且不可包含路徑或非法字元")
    return name


def _safe_document_filename(value: object) -> str:
    name = _safe_document_name(value)
    if Path(name).suffix.lower() not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise ValueError("僅支援 .txt、.md、.pdf、.docx 文件格式")
    return name


def _validate_text_content(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("文件內容必須是文字")
    if len(value) > MAX_NOTE_BYTES or len(value.encode("utf-8")) > MAX_NOTE_BYTES:
        raise ValueError("文字內容不可超過 5 MB")
    return value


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


async def _read_multipart_file_part(part) -> tuple[str, str]:
    filename = _safe_document_filename(part.filename)
    data = bytearray()
    while chunk := await part.read_chunk():
        data.extend(chunk)
        if len(data) > MAX_DOCUMENT_BYTES:
            raise ValueError("文件大小不可超過 20 MB")
    content_b64 = await asyncio.to_thread(_encode_document_b64, bytes(data))
    return filename, content_b64


async def _parse_document_upload(request: web.Request) -> tuple[str, str]:
    if request.content_type.startswith("multipart/"):
        reader = await request.multipart()
        while (part := await reader.next()) is not None:
            if part.name == "file":
                return await _read_multipart_file_part(part)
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


async def _parse_document_update(
    request: web.Request, *, dataset_id: str, document_id: str
) -> UpdateDocumentRequest:
    name: str | None = None
    content: str | None = None
    filename: str | None = None
    content_b64: str | None = None

    if request.content_type.startswith("multipart/"):
        reader = await request.multipart()
        while (part := await reader.next()) is not None:
            if part.name == "file":
                filename, content_b64 = await _read_multipart_file_part(part)
            elif part.name == "name":
                raw_name_bytes = bytearray()
                while chunk := await part.read_chunk():
                    raw_name_bytes.extend(chunk)
                    if len(raw_name_bytes) > 4096:
                        raise ValueError("文件名稱過長")
                try:
                    raw_name = raw_name_bytes.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise ValueError("文件名稱編碼不正確") from exc
                name = _safe_document_name(raw_name)
        if name is None and content_b64 is None:
            raise ValueError("請至少提供要更新的文件名稱或取代檔案")
        return UpdateDocumentRequest(
            dataset_id=dataset_id,
            document_id=document_id,
            name=name,
            filename=filename,
            content_b64=content_b64,
        )

    payload = await request.json()
    if not isinstance(payload, dict):
        raise ValueError("更新內容必須是物件")
    if payload.get("name") is not None:
        name = _safe_document_name(payload["name"])
    has_content = payload.get("content") is not None
    has_filename = payload.get("filename") is not None
    has_b64 = payload.get("content_b64") is not None
    if has_content and (has_filename or has_b64):
        raise ValueError("不可同時提供文字內容與取代檔案")
    if has_filename != has_b64:
        raise ValueError("上傳取代檔案時須同時提供 filename 與 content_b64")
    if has_content:
        content = await asyncio.to_thread(_validate_text_content, payload["content"])
    if has_b64:
        filename = _safe_document_filename(payload["filename"])
        raw_b64 = payload["content_b64"]
        if not isinstance(raw_b64, str):
            raise ValueError("文件內容編碼不正確")
        content_b64 = await asyncio.to_thread(_validate_document_b64, raw_b64)
    if name is None and content is None and content_b64 is None:
        raise ValueError("請至少提供名稱、文字內容或取代檔案其中一項")
    return UpdateDocumentRequest(
        dataset_id=dataset_id,
        document_id=document_id,
        name=name,
        content=content,
        filename=filename,
        content_b64=content_b64,
    )


_BACKGROUND_WARM_TASKS: set[asyncio.Task[None]] = set()


def _schedule_embedding_warm(service) -> None:
    """Warm the local embedding server in background without blocking the request."""

    async def _run() -> None:
        try:
            await asyncio.to_thread(service.ensure_embedding_server)
        except Exception:
            pass

    task = asyncio.create_task(_run())
    _BACKGROUND_WARM_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_WARM_TASKS.discard)


async def knowledge_status(request: web.Request) -> web.Response:
    service = get_knowledge_service()
    ensure = request.query.get("ensure", "").strip().lower() in {"1", "true", "yes"}
    if ensure:
        await asyncio.to_thread(service.ensure_embedding_server)
    status = await asyncio.to_thread(service.status)
    return _json({"code": 0, "data": status.model_dump()})


async def get_knowledge_settings(request: web.Request) -> web.Response:
    try:
        avatar_id = _avatar_id(request.query.get("avatar_id"))
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    service = get_knowledge_service()
    status = await asyncio.to_thread(service.status)
    settings = await asyncio.to_thread(avatar_settings, avatar_id)
    return _json(
        {
            "code": 0,
            "data": {
                "avatar_id": avatar_id,
                **settings,
                "configured": status.configured,
                "ready": status.ready,
                "embedding_model": status.embedding_model,
                "embedding_dim": status.embedding_dim,
            },
        }
    )


async def put_knowledge_settings(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("設定內容必須是物件")
        avatar_id = _avatar_id(payload.get("avatar_id"))
        strict_grounding = payload.get("strict_grounding")
        if strict_grounding is None:
            strict_grounding = True
        settings = await asyncio.to_thread(
            save_avatar_settings,
            avatar_id,
            enabled=payload.get("enabled"),
            dataset_ids=payload.get("dataset_ids"),
            document_ids=payload.get("document_ids"),
            strict_grounding=strict_grounding,
            refusal_message=payload.get("refusal_message"),
        )
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    if settings.get("enabled") and settings.get("dataset_ids"):
        _schedule_embedding_warm(get_knowledge_service())
    return _json({"code": 0, "data": {"avatar_id": avatar_id, **settings}})


async def list_knowledge_datasets(request: web.Request) -> web.Response:
    try:
        result = await get_knowledge_service().list_datasets()
    except KnowledgeError as exc:
        return _knowledge_error_response(exc, unavailable_data=True)
    return _json(
        {
            "code": 0,
            "data": {
                "status": "ready",
                "datasets": [dataset.model_dump() for dataset in result.datasets],
            },
        }
    )


async def create_knowledge_dataset(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("知識庫內容必須是物件")
        name = _dataset_name(payload.get("name"))
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        dataset = await get_knowledge_service().create_dataset(CreateDatasetRequest(name=name))
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": dataset.model_dump()})


async def update_knowledge_dataset(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("知識庫內容必須是物件")
        name = _dataset_name(payload.get("name"))
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        dataset = await get_knowledge_service().update_dataset(
            UpdateDatasetRequest(dataset_id=dataset_id, name=name)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": dataset.model_dump()})


def _delete_reference_conflict(resource_label: str, refs: list[str]) -> web.Response:
    labels = "、".join(f"數位人 {aid}" for aid in refs)
    return _json(
        {
            "code": -1,
            "msg": f"此{resource_label}正被以下數位人設定使用，無法刪除：{labels}。請先解除選取後再試。",
        },
        status=409,
    )


async def delete_knowledge_dataset(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    refs = await asyncio.to_thread(referencing_avatars, dataset_id)
    if refs:
        return _delete_reference_conflict("知識庫", refs)
    try:
        outcome = await get_knowledge_service().delete_dataset(
            DeleteDatasetRequest(dataset_id=dataset_id)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    if not outcome.done:
        return _json({"code": -1, "msg": "找不到指定的知識庫"}, status=404)
    return _json({"code": 0, "data": {"deleted": True}})


async def reindex_knowledge_dataset(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        result = await get_knowledge_service().reindex_dataset(
            ReindexDatasetRequest(dataset_id=dataset_id)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": result.model_dump()})


async def reindex_all_knowledge_datasets(request: web.Request) -> web.Response:
    try:
        result = await get_knowledge_service().reindex_all()
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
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
        result = await get_knowledge_service().list_documents(
            DocumentsQuery(dataset_id=dataset_id, page=page)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": result.model_dump()})


async def upload_knowledge_document(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        filename, content_b64 = await _parse_document_upload(request)
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        document = await get_knowledge_service().upload_document(
            UploadDocumentRequest(
                dataset_id=dataset_id,
                filename=filename,
                content_b64=content_b64,
            )
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": document.model_dump()})


async def create_knowledge_note(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("筆記內容必須是物件")
        name = _safe_document_name(payload.get("name"))
        content = await asyncio.to_thread(_validate_text_content, payload.get("content"))
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        document = await get_knowledge_service().create_text_document(
            CreateTextDocumentRequest(dataset_id=dataset_id, name=name, content=content)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": document.model_dump()})


async def get_knowledge_document_content(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        document_id = knowledge_id(request.match_info["document_id"])
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        result = await get_knowledge_service().get_document_content(
            DocumentContentQuery(dataset_id=dataset_id, document_id=document_id)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": result.model_dump()})


async def update_knowledge_document(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        document_id = knowledge_id(request.match_info["document_id"])
        update_req = await _parse_document_update(
            request, dataset_id=dataset_id, document_id=document_id
        )
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        document = await get_knowledge_service().update_document(update_req)
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": document.model_dump()})


async def get_knowledge_document_chunks(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        document_id = knowledge_id(request.match_info["document_id"])
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        result = await get_knowledge_service().get_document_chunks(
            DocumentChunksQuery(dataset_id=dataset_id, document_id=document_id)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": result.model_dump()})


async def delete_knowledge_document(request: web.Request) -> web.Response:
    try:
        dataset_id = knowledge_id(request.match_info["dataset_id"])
        document_id = knowledge_id(request.match_info["document_id"])
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    refs = await asyncio.to_thread(referencing_document_avatars, document_id)
    if refs:
        return _delete_reference_conflict("文件", refs)
    try:
        outcome = await get_knowledge_service().delete_document(
            DeleteDocumentRequest(dataset_id=dataset_id, document_id=document_id)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    if not outcome.done:
        return _json({"code": -1, "msg": "找不到指定的文件"}, status=404)
    return _json({"code": 0, "data": {"deleted": True}})


def _is_in_use_error(exc: KnowledgeError) -> bool:
    if exc.status_code == 409:
        return True
    text = str(exc).lower()
    return any(
        token in text
        for token in ("使用中", "啟用中", "active", "in use", "in-use", "下載中", "downloading")
    )


def _validate_direct_retrieval_scope(payload: dict) -> dict:
    raw_documents = payload.get("document_ids")
    scope_input: dict = {
        "enabled": True,
        "dataset_ids": payload.get("dataset_ids"),
        "document_ids": [] if raw_documents is None else raw_documents,
    }
    if "document_scope" in payload:
        scope_input["document_scope"] = payload.get("document_scope")
    return validate_selection(scope_input)


async def test_knowledge_retrieval(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("測試內容必須是物件")
        question = str(payload.get("question") or "").strip()
        if not question or len(question) > 2000:
            raise ValueError("測試問題須為 1 至 2000 字")
        if "dataset_ids" in payload:
            selection = _validate_direct_retrieval_scope(payload)
        else:
            avatar_id = _avatar_id(payload.get("avatar_id"))
            selection = await asyncio.to_thread(avatar_settings, avatar_id)
        if not selection["dataset_ids"]:
            raise ValueError("請先儲存知識庫選擇")
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        result = await get_knowledge_service().retrieve(
            RetrievalRequest(
                question=question,
                dataset_ids=tuple(selection["dataset_ids"]),
                document_ids=tuple(selection.get("document_ids") or ()),
            )
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc, unavailable_data=True)
    return _json({"code": 0, "data": result.model_dump(mode="json")})


async def list_knowledge_models(request: web.Request) -> web.Response:
    try:
        result = await get_knowledge_service().list_embedding_models()
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": result.model_dump()})


async def download_knowledge_model(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("下載請求必須是物件")
        mid = validate_model_id(payload.get("model_id"))
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        model = await get_knowledge_service().download_embedding_model(
            DownloadEmbeddingModelRequest(model_id=mid)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": model.model_dump()})


async def activate_knowledge_model(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("啟用請求必須是物件")
        mid = validate_model_id(payload.get("model_id"))
        dim: int | None = None
        if payload.get("dim") is not None:
            raw_dim = payload["dim"]
            if isinstance(raw_dim, bool) or not isinstance(raw_dim, int):
                raise ValueError("向量維度必須是整數")
            if not MIN_EMBEDDING_DIM <= raw_dim <= MAX_EMBEDDING_DIM:
                raise ValueError(f"向量維度須介於 {MIN_EMBEDDING_DIM} 至 {MAX_EMBEDDING_DIM}")
            dim = raw_dim
        pooling: str | None = None
        if payload.get("pooling") is not None:
            raw_pooling = payload["pooling"]
            if not isinstance(raw_pooling, str):
                raise ValueError("池化模式僅支援 cls、mean 或 last")
            pooling = raw_pooling.strip().lower()
            if pooling not in VALID_POOLING_MODES:
                raise ValueError("池化模式僅支援 cls、mean 或 last")
    except (ValueError, json.JSONDecodeError) as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        result = await get_knowledge_service().activate_embedding_model(
            ActivateEmbeddingModelRequest(model_id=mid, dim=dim, pooling=pooling)
        )
    except KnowledgeError as exc:
        return _knowledge_error_response(exc)
    return _json({"code": 0, "data": result.model_dump()})


async def delete_knowledge_model(request: web.Request) -> web.Response:
    try:
        mid = validate_model_id(request.match_info["model_id"])
    except ValueError as exc:
        return _json({"code": -1, "msg": str(exc)}, status=400)
    try:
        outcome = await get_knowledge_service().delete_embedding_weight(
            DeleteEmbeddingWeightRequest(model_id=mid)
        )
    except KnowledgeError as exc:
        status = 409 if _is_in_use_error(exc) else _knowledge_error_status(exc)
        return _json({"code": -1, "msg": str(exc)}, status=status)
    if not outcome.done:
        return _json({"code": -1, "msg": "找不到指定的嵌入模型權重"}, status=404)
    return _json({"code": 0, "data": {"deleted": True}})
