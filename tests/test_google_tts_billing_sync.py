# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for Google Cloud Billing Export (BigQuery) quota synchronization."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from aiohttp.test_utils import TestClient, TestServer

from src.config.schema import Config
from src.server.server import create_app
from src.server.state import state
from src.tts import google_auth, google_billing, google_quota
from src.tts.google_billing import BillingExportConfig
from src.tts.google_quota import GoogleTTSQuotaGuard

pytestmark = pytest.mark.runtime


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text or json.dumps(payload)

    def json(self) -> dict:
        return self._payload


def test_billing_config_validation_and_env_file_lookup(tmp_path: Path, monkeypatch) -> None:
    from src.tts.google_billing import resolve_billing_config

    monkeypatch.delenv("NOVA_GOOGLE_TTS_BILLING_TABLE", raising=False)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_BILLING_PROJECT", raising=False)
    monkeypatch.delenv("NOVA_GOOGLE_TTS_BILLING_DATASET_LOCATION", raising=False)

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "google_tts.env").write_text(
        "NOVA_GOOGLE_TTS_CREDENTIALS=/tmp/sa.json\n"
        'NOVA_GOOGLE_TTS_BILLING_TABLE="my-bill-proj.billing_ds.gcp_billing_export_v1_01ABCD_EF2345"\n'
        "NOVA_GOOGLE_TTS_BILLING_DATASET_LOCATION=US\n",
        encoding="utf-8",
    )

    cfg = resolve_billing_config(project_root=tmp_path)
    assert cfg.configured is True
    assert cfg.table == "my-bill-proj.billing_ds.gcp_billing_export_v1_01ABCD_EF2345"
    assert cfg.query_project_id == "my-bill-proj"
    assert cfg.location == "US"

    # Reject unsafe/SQL-injectable table identifiers
    monkeypatch.setenv("NOVA_GOOGLE_TTS_BILLING_TABLE", "proj.ds.tbl; DROP TABLE x")
    with pytest.raises(ValueError, match="BigQuery"):
        resolve_billing_config(project_root=tmp_path)


def test_classify_sku_tier_maps_cloud_tts_skus() -> None:
    from src.tts.google_billing import classify_sku_tier

    assert classify_sku_tier("Standard Voices") == "standard"
    assert classify_sku_tier("WaveNet Voices (Text-to-Speech)") == "wavenet"
    assert classify_sku_tier("Neural2 Voices") == "neural2"
    assert classify_sku_tier("Casual Voices") == "neural2"
    assert classify_sku_tier("News Voices") == "neural2"
    assert classify_sku_tier("Polyglot Voices") == "polyglot"
    assert classify_sku_tier("Chirp 3: HD Voices") == "chirp3-hd"
    assert classify_sku_tier("Chirp HD Voices") == "chirp3-hd"
    assert classify_sku_tier("Studio Voices") == "studio"
    assert classify_sku_tier("Instant Custom Voice") is None
    assert classify_sku_tier("Cloud Text-to-Speech Unclassified") is None


def test_fetch_cloud_tts_usage_queries_bigquery_and_handles_401_retry(tmp_path: Path, monkeypatch) -> None:
    from src.tts.google_billing import fetch_cloud_tts_usage

    monkeypatch.setenv(
        "NOVA_GOOGLE_TTS_BILLING_TABLE",
        "proj-1.billing.gcp_billing_export_v1_AAAAAA_BBBBBB",
    )
    monkeypatch.delenv("NOVA_GOOGLE_TTS_BILLING_PROJECT", raising=False)

    calls: list[dict] = []

    def _fake_post(url: str, *, headers=None, json=None, timeout=None):
        calls.append({"url": url, "headers": headers, "json": json})
        if len(calls) == 1:
            return _FakeResponse(401, {"error": {"message": "expired"}})
        return _FakeResponse(
            200,
            {
                "jobComplete": True,
                "schema": {
                    "fields": [
                        {"name": "sku_description", "type": "STRING"},
                        {"name": "usage_unit", "type": "STRING"},
                        {"name": "total_amount", "type": "FLOAT"},
                    ]
                },
                "rows": [
                    {"f": [{"v": "Standard Voices"}, {"v": "count"}, {"v": "1200"}]},
                    {"f": [{"v": "Chirp 3: HD Voices"}, {"v": "characters"}, {"v": "900"}]},
                    {"f": [{"v": "WaveNet Voices"}, {"v": "count"}, {"v": "350"}]},
                    {"f": [{"v": "Network Egress"}, {"v": "gibibyte"}, {"v": "5"}]},
                ],
            },
        )

    with patch.object(google_auth, "get_access_token", side_effect=["tok-1", "tok-2"]), patch.object(
        google_auth, "clear_token_cache"
    ) as clear_tok, patch("src.tts.google_billing.requests.post", side_effect=_fake_post):
        result = fetch_cloud_tts_usage(period="2026-12", project_root=tmp_path)

    assert clear_tok.call_count == 1
    assert len(calls) == 2
    assert calls[1]["url"] == "https://bigquery.googleapis.com/bigquery/v2/projects/proj-1/queries"
    assert calls[1]["json"]["useLegacySql"] is False
    assert calls[1]["json"]["queryParameters"] == [
        {
            "name": "invoice_month",
            "parameterType": {"type": "STRING"},
            "parameterValue": {"value": "202612"},
        }
    ]
    assert result["table"] == "proj-1.billing.gcp_billing_export_v1_AAAAAA_BBBBBB"
    assert result["tiers"]["standard"] == 1200
    assert result["tiers"]["chirp3-hd"] == 900
    assert result["tiers"]["wavenet"] == 350


def test_quota_guard_sync_from_cloud_reconciles_upward_and_keeps_local_on_error(
    tmp_path: Path,
) -> None:
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    dec_now = datetime(2026, 12, 2, 10, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
    guard.reserve("cmn-TW-Standard-A", 500, now=dec_now)
    guard.reserve("en-US-Neural2-C", 2_000, now=dec_now)

    # First sync: standard higher in cloud (1200 > 500), neural2 higher locally (2000 > 400)
    with patch(
        "src.tts.google_billing.resolve_billing_config"
    ) as mock_cfg, patch(
        "src.tts.google_billing.fetch_cloud_tts_usage",
        return_value={
            "table": "proj-1.billing.gcp_billing_export_v1_TEST",
            "tiers": {"standard": 1200, "neural2": 400, "chirp3-hd": 850},
        },
    ) as mock_fetch:
        mock_cfg.return_value = type(
            "Cfg", (), {"configured": True, "table": "proj-1.billing.gcp_billing_export_v1_TEST"}
        )()
        snap = guard.sync_from_cloud(force=True, now=dec_now)

        assert mock_fetch.call_count == 1
        assert snap["tiers"]["standard"]["used"] == 1200
        assert snap["tiers"]["neural2"]["used"] == 2000
        assert snap["tiers"]["chirp3-hd"]["used"] == 850
        assert snap["cloud_sync"]["status"] == "synced"
        assert snap["cloud_sync"]["cloud_tiers"]["standard"] == 1200
        assert snap["cloud_sync"]["cloud_tiers"]["neural2"] == 400
        assert snap["cloud_sync"]["last_synced_at"] is not None

        # Non-forced sync within explicit TTL returns cached snapshot; default sync queries live
        cached_snap = guard.sync_from_cloud(force=False, max_age_seconds=300.0, now=dec_now)
        assert mock_fetch.call_count == 1
        assert cached_snap["cloud_sync"]["status"] == "synced"

        live_snap = guard.sync_from_cloud(force=False, now=dec_now)
        assert mock_fetch.call_count == 2
        assert live_snap["cloud_sync"]["status"] == "synced"

    # Error handling: keep existing used numbers cleanly and report cloud_sync error
    with patch(
        "src.tts.google_billing.resolve_billing_config"
    ) as mock_cfg, patch(
        "src.tts.google_billing.fetch_cloud_tts_usage",
        side_effect=RuntimeError("BigQuery API 尚未啟用或缺乏權限"),
    ):
        mock_cfg.return_value = type(
            "Cfg", (), {"configured": True, "table": "proj-1.billing.gcp_billing_export_v1_TEST"}
        )()
        err_snap = guard.sync_from_cloud(force=True, now=dec_now)

    assert err_snap["tiers"]["standard"]["used"] == 1200
    assert err_snap["tiers"]["neural2"]["used"] == 2000
    assert err_snap["cloud_sync"]["status"] == "error"
    assert "BigQuery API" in err_snap["cloud_sync"]["error"]


def test_get_google_tts_quota_endpoint_syncs_when_sync_param_present(tmp_path: Path) -> None:
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    prev_cfg = state.config
    state.config = Config()

    async def run() -> None:
        with patch.object(google_quota, "get_default_quota_guard", return_value=guard), patch.object(
            google_billing,
            "resolve_billing_config",
            return_value=BillingExportConfig(configured=False),
        ), patch.object(
            google_auth,
            "credentials_status",
            return_value={"configured": True, "ready": True, "source": "config/google_tts.env", "error": None},
        ), patch.object(
            guard,
            "sync_from_cloud",
            wraps=guard.sync_from_cloud,
        ) as spy_sync:
            app = create_app()
            async with TestClient(TestServer(app)) as client:
                r1 = await client.get("/api/tts/google/quota")
                assert r1.status == 200
                spy_sync.assert_called_with(force=False)

                r2 = await client.get("/api/tts/google/quota?sync=1")
                assert r2.status == 200
                spy_sync.assert_called_with(force=True)
                body = await r2.json()
                assert body["data"]["quota"]["cloud_sync"]["status"] == "unconfigured"

    try:
        import asyncio

        asyncio.run(run())
    finally:
        state.config = prev_cfg


def test_speech_snapshot_and_voice_refresh_sync_live_from_cloud(tmp_path: Path) -> None:
    from src.server.runtime_settings import speech_snapshot
    from src.tts.engines.google import clear_google_voices_cache

    clear_google_voices_cache()
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "quota.json")
    cfg = Config()

    with patch.object(google_quota, "get_default_quota_guard", return_value=guard), patch.object(
        google_quota, "sync_from_cloud", wraps=guard.sync_from_cloud
    ) as spy_module_sync, patch.object(
        google_auth,
        "credentials_status",
        return_value={"configured": True, "ready": True, "source": "config/google_tts.env", "error": None},
    ), patch.object(
        google_auth, "get_access_token", return_value="tok-live"
    ), patch(
        "src.tts.engines.google.requests.get",
        side_effect=RuntimeError("offline"),
    ), patch.object(
        google_billing,
        "resolve_billing_config",
        return_value=BillingExportConfig(
            configured=True,
            table="proj-1.billing.gcp_billing_export_v1_TEST",
            query_project_id="proj-1",
            location="US",
        ),
    ), patch.object(
        google_billing,
        "fetch_cloud_tts_usage",
        return_value={"table": "proj-1.billing.gcp_billing_export_v1_TEST", "tiers": {"standard": 250}},
    ):
        snap = speech_snapshot(cfg)["tts"]

    spy_module_sync.assert_called_once_with(force=True)
    assert snap["google_quota"]["cloud_sync"]["status"] == "synced"
    assert snap["google_quota"]["tiers"]["standard"]["cloud_used"] == 250
    assert snap["google_quota"]["tiers"]["standard"]["used"] == 250
    assert "instant-custom" not in snap["google_quota"]["tiers"]
    assert "unknown" not in snap["google_quota"]["tiers"]
