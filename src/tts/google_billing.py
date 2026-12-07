# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Google Cloud Billing Export (BigQuery) usage query for Cloud TTS quota reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

import requests

from src.tts import google_auth
from src.tts.google_quota import TIER_FREE_LIMITS

BIGQUERY_QUERY_URL_TEMPLATE = (
    "https://bigquery.googleapis.com/bigquery/v2/projects/{project_id}/queries"
)
DEFAULT_BIGQUERY_TIMEOUT_SECONDS = 15.0
ENV_BILLING_TABLE = "NOVA_GOOGLE_TTS_BILLING_TABLE"
ENV_BILLING_PROJECT = "NOVA_GOOGLE_TTS_BILLING_PROJECT"
ENV_BILLING_LOCATION = "NOVA_GOOGLE_TTS_BILLING_DATASET_LOCATION"

_SAFE_TABLE_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9_:-]{1,120}\.[A-Za-z0-9_]{1,128}\.[A-Za-z0-9_*$]{1,128}$"
)
_SAFE_PROJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_:-]{1,120}$")
_CHARACTER_UNITS = frozenset({"count", "character", "characters", "token", "tokens"})

_SKU_TIER_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("chirp3-hd", re.compile(r"chirp(?:\s*3)?(?:\s*[:_-]?\s*hd)?", re.I)),
    ("studio", re.compile(r"\bstudio\b", re.I)),
    ("neural2", re.compile(r"\b(?:neural2|casual|news)\b", re.I)),
    ("polyglot", re.compile(r"\bpolyglot\b", re.I)),
    ("wavenet", re.compile(r"\bwavenet\b", re.I)),
    ("standard", re.compile(r"\bstandard\b", re.I)),
)


@dataclass(frozen=True)
class BillingExportConfig:
    """Validated server-side BigQuery Billing Export configuration."""

    configured: bool
    table: str = ""
    query_project_id: str = ""
    location: str = ""


def classify_sku_tier(sku_description: str | None) -> str | None:
    """Map a Google Cloud Text-to-Speech Billing SKU description into a quota tier."""
    text = str(sku_description or "").strip()
    if not text:
        return None
    for tier, pattern in _SKU_TIER_RULES:
        if pattern.search(text):
            return tier
    return None


def resolve_billing_config(*, project_root: Path | None = None) -> BillingExportConfig:
    """Resolve optional BigQuery Billing Export settings from server env or config/google_tts.env."""
    raw_table = google_auth.read_env_setting(ENV_BILLING_TABLE, project_root=project_root)
    if not raw_table:
        return BillingExportConfig(configured=False)

    table = raw_table.strip().strip("`")
    if not _SAFE_TABLE_RE.match(table):
        raise ValueError(
            "BigQuery 匯出表名稱格式無效，預期為 project.dataset.gcp_billing_export_v1_XXXXXX"
        )

    table_project = table.split(".", 1)[0]
    raw_project = google_auth.read_env_setting(ENV_BILLING_PROJECT, project_root=project_root)
    if raw_project:
        query_project_id = raw_project.strip()
        if not _SAFE_PROJECT_RE.match(query_project_id):
            raise ValueError("BigQuery 專案 ID 格式無效")
    else:
        query_project_id = (
            google_auth.read_service_account_project_id(project_root=project_root)
            or table_project
        )

    location = google_auth.read_env_setting(ENV_BILLING_LOCATION, project_root=project_root)
    return BillingExportConfig(
        configured=True,
        table=table,
        query_project_id=query_project_id,
        location=location,
    )


def _format_bigquery_error(status_code: int, payload: Any, raw_text: str) -> str:
    message = ""
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            message = str(err.get("message") or "").strip()
    lowered = f"{message} {raw_text}".lower()
    if status_code == 403:
        if "bigquery.googleapis.com" in lowered and (
            "disabled" in lowered or "has not been used" in lowered
        ):
            return "GCP 專案尚未啟用 BigQuery API（bigquery.googleapis.com）"
        return f"缺乏 BigQuery 查詢權限（HTTP 403）：{message or '請授予 bigquery.dataViewer 與 bigquery.jobUser'}"
    if status_code == 404:
        return f"找不到指定的 BigQuery 帳單匯出資料表（HTTP 404）：{message}"
    return f"BigQuery 帳單查詢失敗（HTTP {status_code}）：{message or raw_text[:160]}"


def _invoice_month_from_period(period: str) -> str:
    compact = str(period or "").replace("-", "").strip()
    if not re.match(r"^\d{6}$", compact):
        raise ValueError(f"無效的帳務週期：{period!r}")
    return compact


def fetch_cloud_tts_usage(
    *,
    period: str,
    project_root: Path | None = None,
    timeout_seconds: float = DEFAULT_BIGQUERY_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Query BigQuery Cloud Billing Export for monthly Cloud TTS usage per tier."""
    cfg = resolve_billing_config(project_root=project_root)
    if not cfg.configured:
        raise RuntimeError("尚未設定 NOVA_GOOGLE_TTS_BILLING_TABLE")

    invoice_month = _invoice_month_from_period(period)
    sql = (
        "SELECT sku.description AS sku_description, "
        "usage.unit AS usage_unit, "
        "SUM(usage.amount) AS total_amount "
        f"FROM `{cfg.table}` "
        "WHERE service.description = 'Cloud Text-to-Speech API' "
        "AND invoice.month = @invoice_month "
        "GROUP BY 1, 2"
    )
    body: dict[str, Any] = {
        "query": sql,
        "useLegacySql": False,
        "parameterMode": "NAMED",
        "timeoutMs": int(max(1.0, float(timeout_seconds)) * 1000),
        "queryParameters": [
            {
                "name": "invoice_month",
                "parameterType": {"type": "STRING"},
                "parameterValue": {"value": invoice_month},
            }
        ],
    }
    if cfg.location:
        body["location"] = cfg.location

    url = BIGQUERY_QUERY_URL_TEMPLATE.format(project_id=cfg.query_project_id)
    response = None
    for attempt in range(2):
        if attempt > 0:
            google_auth.clear_token_cache()
        token = google_auth.get_access_token(force_refresh=(attempt > 0))
        response = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=utf-8",
            },
            json=body,
            timeout=timeout_seconds,
        )
        status_code = getattr(response, "status_code", 0)
        if status_code == 401 and attempt == 0:
            continue
        break

    status_code = getattr(response, "status_code", 0)
    try:
        payload = response.json()
    except Exception:
        payload = {}
    if status_code != 200:
        raise RuntimeError(
            _format_bigquery_error(status_code, payload, str(getattr(response, "text", "") or ""))
        )

    if not payload.get("jobComplete", True):
        raise RuntimeError("BigQuery 帳單查詢逾時尚未完成，請稍後再試")

    tiers: dict[str, int] = {tier: 0 for tier in TIER_FREE_LIMITS}
    for row in payload.get("rows") or []:
        fields = row.get("f") if isinstance(row, dict) else None
        if not isinstance(fields, list) or len(fields) < 3:
            continue
        sku_desc = str((fields[0] or {}).get("v") or "").strip()
        usage_unit = str((fields[1] or {}).get("v") or "").strip().lower()
        raw_amount = (fields[2] or {}).get("v")
        if usage_unit and usage_unit not in _CHARACTER_UNITS:
            continue
        try:
            amount = max(0, int(round(float(raw_amount))))
        except (TypeError, ValueError):
            continue
        tier = classify_sku_tier(sku_desc)
        if tier in tiers:
            tiers[tier] = tiers.get(tier, 0) + amount

    return {
        "table": cfg.table,
        "period": period,
        "tiers": tiers,
    }
