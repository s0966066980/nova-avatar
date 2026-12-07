# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.tts import google_quota
from src.tts.google_quota import (
    TIER_FREE_LIMITS,
    GoogleTTSQuotaExceededError,
    GoogleTTSQuotaGuard,
    billing_period_for,
    classify_voice_tier,
    next_reset_times,
)


@pytest.mark.parametrize(
    ("voice_name", "expected_tier", "expected_limit"),
    [
        ("cmn-TW-Standard-A", "standard", 4_000_000),
        ("cmn-TW-Wavenet-A", "wavenet", 4_000_000),
        ("en-US-WaveNet-D", "wavenet", 4_000_000),
        ("en-US-Neural2-F", "neural2", 1_000_000),
        ("en-US-Casual-K", "neural2", 1_000_000),
        ("en-US-News-K", "neural2", 1_000_000),
        ("en-US-Polyglot-1", "polyglot", 1_000_000),
        ("en-US-Chirp3-HD-Aoede", "chirp3-hd", 1_000_000),
        ("en-US-Chirp-HD-D", "chirp3-hd", 1_000_000),
        ("en-US-Chirp 3: HD", "chirp3-hd", 1_000_000),
        ("en-US-Studio-O", "studio", 1_000_000),
    ],
)
def test_classify_voice_tier_and_free_limits(
    voice_name: str,
    expected_tier: str,
    expected_limit: int,
) -> None:
    tier = classify_voice_tier(voice_name)
    assert tier == expected_tier
    assert TIER_FREE_LIMITS[tier] == expected_limit


@pytest.mark.parametrize(
    "voice_name",
    [
        "en-US-Instant-Custom-1",
        "custom-voice-demo",
        "en-US-Journey-F",
        "",
        None,
    ],
)
def test_classify_voice_tier_returns_none_for_unused_or_unknown_voices(
    voice_name: str | None,
) -> None:
    assert classify_voice_tier(voice_name) is None
    assert "instant-custom" not in TIER_FREE_LIMITS
    assert "unknown" not in TIER_FREE_LIMITS


def test_billing_period_and_next_reset_follow_us_pacific_midnight() -> None:
    before_pacific_midnight = datetime(2026, 12, 1, 7, 59, 59, tzinfo=timezone.utc)
    assert billing_period_for(before_pacific_midnight) == "2026-11"
    reset_before = next_reset_times(before_pacific_midnight)
    assert reset_before == {
        "pacific": "2026-12-01T00:00:00-08:00",
        "utc": "2026-12-01T08:00:00+00:00",
        "taipei": "2026-12-01T16:00:00+08:00",
    }

    at_pacific_midnight = datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)
    assert billing_period_for(at_pacific_midnight) == "2026-12"
    reset_after = next_reset_times(at_pacific_midnight)
    assert reset_after == {
        "pacific": "2027-01-01T00:00:00-08:00",
        "utc": "2027-01-01T08:00:00+00:00",
        "taipei": "2027-01-01T16:00:00+08:00",
    }


def test_billing_period_and_next_reset_handle_pacific_dst() -> None:
    before_pdt_midnight = datetime(2026, 7, 1, 6, 59, 59, tzinfo=timezone.utc)
    assert billing_period_for(before_pdt_midnight) == "2026-06"
    assert next_reset_times(before_pdt_midnight) == {
        "pacific": "2026-07-01T00:00:00-07:00",
        "utc": "2026-07-01T07:00:00+00:00",
        "taipei": "2026-07-01T15:00:00+08:00",
    }


def test_reserve_triggers_warning_at_20_pct_remaining_and_hard_stop_at_5_pct(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")

    below_warning = guard.reserve("en-US-Neural2-F", 799_999, now=now)
    assert below_warning["tier"] == "neural2"
    assert below_warning["used"] == 799_999
    assert below_warning["warning_active"] is False

    at_warning = guard.reserve("en-US-Neural2-F", 1, now=now)
    assert at_warning["used"] == 800_000
    assert at_warning["remaining"] == 200_000
    assert at_warning["remaining_pct"] == pytest.approx(20.0)
    assert at_warning["warning_active"] is True

    at_hard_stop = guard.reserve("en-US-Neural2-F", 150_000, now=now)
    assert at_hard_stop["used"] == 950_000
    assert at_hard_stop["remaining_pct"] == pytest.approx(5.0)
    assert at_hard_stop["hard_stop_limit"] == 950_000

    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.reserve("en-US-Neural2-F", 1, now=now)

    # Other tiers remain independent and usable
    standard = guard.reserve("cmn-TW-Standard-A", 1_000, now=now)
    assert standard["tier"] == "standard"
    assert standard["used"] == 1_000
    assert standard["free_limit"] == 4_000_000


def test_reserve_blocks_pre_deduction_overflow_without_mutating_used(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")

    guard.reserve("en-US-Studio-O", 949_990, now=now)
    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.reserve("en-US-Studio-O", 11, now=now)

    snap = guard.quota_snapshot(now=now)
    assert snap["tiers"]["studio"]["used"] == 949_990

    # A request that fits within the remaining budget before 5% still succeeds
    after = guard.reserve("en-US-Studio-O", 10, now=now)
    assert after["used"] == 950_000


def test_reserve_blocks_unsupported_tier_and_rejects_invalid_char_count(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")

    with pytest.raises(GoogleTTSQuotaExceededError) as exc_info:
        guard.reserve("en-US-Instant-Custom-1", 1, now=now)
    assert exc_info.value.reason == "unsupported_tier"

    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.reserve("en-US-Journey-F", 1, now=now)

    with pytest.raises(ValueError):
        guard.reserve("cmn-TW-Standard-A", -1, now=now)

    with pytest.raises(ValueError):
        guard.reserve("cmn-TW-Standard-A", True, now=now)


def test_allow_overage_unlocks_5_pct_and_resets_on_pacific_rollover(
    tmp_path: Path,
) -> None:
    dec_now = datetime(2026, 12, 31, 23, 59, 0, tzinfo=timezone.utc)
    # 2026-12-31 23:59 UTC is 2026-12-31 15:59 PST -> 2026-12
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")

    guard.reserve("en-US-Chirp3-HD-Aoede", 950_000, now=dec_now)
    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.reserve("en-US-Chirp3-HD-Aoede", 10, now=dec_now)

    snap = guard.set_allow_overage(True, now=dec_now)
    assert snap["allow_overage"] is True
    assert snap["tiers"]["chirp3-hd"]["blocked"] is False

    overage_res = guard.reserve("en-US-Chirp3-HD-Aoede", 100_000, now=dec_now)
    assert overage_res["used"] == 1_050_000
    assert overage_res["remaining"] == 0
    assert overage_res["used_pct"] == pytest.approx(105.0)

    guard.set_tier_locked("standard", True, now=dec_now)

    # Just before Pacific New Year (2027-01-01 07:59 UTC = 2026-12-31 23:59 PST): still 2026-12
    still_dec = datetime(2027, 1, 1, 7, 59, 59, tzinfo=timezone.utc)
    assert guard.quota_snapshot(now=still_dec)["period"] == "2026-12"
    assert guard.quota_snapshot(now=still_dec)["allow_overage"] is True

    # At Pacific New Year (2027-01-01 08:00 UTC = 2027-01-01 00:00 PST): auto-reset!
    jan_pacific = datetime(2027, 1, 1, 8, 0, 0, tzinfo=timezone.utc)
    jan_snap = guard.quota_snapshot(now=jan_pacific)
    assert jan_snap["period"] == "2027-01"
    assert jan_snap["allow_overage"] is False
    assert jan_snap["tiers"]["chirp3-hd"]["used"] == 0
    assert jan_snap["tiers"]["standard"]["manually_locked"] is False
    assert set(jan_snap["tiers"]) == {"standard", "wavenet", "neural2", "polyglot", "chirp3-hd", "studio"}


def test_manual_tier_lock_blocks_even_with_overage_and_can_unlock(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")
    guard.set_allow_overage(True, now=now)

    locked_status = guard.set_tier_locked("wavenet", True, now=now)
    assert locked_status["manually_locked"] is True
    assert locked_status["blocked"] is True

    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.reserve("cmn-TW-Wavenet-A", 10, now=now)

    unlocked_status = guard.set_tier_locked("wavenet", False, now=now)
    assert unlocked_status["manually_locked"] is False
    assert unlocked_status["blocked"] is False

    res = guard.reserve("cmn-TW-Wavenet-A", 10, now=now)
    assert res["used"] == 10

    with pytest.raises(ValueError):
        guard.set_tier_locked("invalid-tier", True, now=now)


def test_atomic_persistence_survives_reload_without_temp_files(tmp_path: Path) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    ledger_path = tmp_path / "tts_quota" / "google_tts_usage.json"

    guard_a = GoogleTTSQuotaGuard(ledger_path=ledger_path)
    guard_a.reserve("cmn-TW-Standard-A", 12_345, now=now)
    guard_a.set_tier_locked("studio", True, now=now)
    guard_a.set_allow_overage(True, now=now)

    guard_b = GoogleTTSQuotaGuard(ledger_path=ledger_path)
    snap = guard_b.quota_snapshot(now=now)
    assert snap["allow_overage"] is True
    assert snap["tiers"]["standard"]["used"] == 12_345
    assert snap["tiers"]["studio"]["manually_locked"] is True

    raw = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert raw["period"] == "2026-12"
    tmp_files = list(ledger_path.parent.glob("*.tmp"))
    assert tmp_files == []


def test_concurrent_reservations_preserve_exact_counts_and_hard_stop(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    ledger_path = tmp_path / "usage.json"
    guard = GoogleTTSQuotaGuard(ledger_path=ledger_path)

    # 12 threads * 25 reserves * 100 chars = 30,000 chars across multiple guard instances
    def worker(worker_id: int) -> None:
        local_guard = guard if worker_id % 2 == 0 else GoogleTTSQuotaGuard(ledger_path=ledger_path)
        for _ in range(25):
            local_guard.reserve("cmn-TW-Standard-A", 100, now=now)

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(worker, idx) for idx in range(12)]
        for fut in futures:
            fut.result()

    snap = guard.quota_snapshot(now=now)
    assert snap["tiers"]["standard"]["used"] == 30_000

    # Concurrent race at the 5% hard stop boundary must never exceed 950,000
    guard.reserve("en-US-Neural2-F", 949_000, now=now)

    def race_worker() -> int:
        succeeded = 0
        for _ in range(5):
            try:
                guard.reserve("en-US-Neural2-F", 100, now=now)
                succeeded += 1
            except GoogleTTSQuotaExceededError:
                pass
        return succeeded

    with ThreadPoolExecutor(max_workers=8) as pool:
        total_ok = sum(fut.result() for fut in [pool.submit(race_worker) for _ in range(8)])

    assert total_ok == 10
    final_snap = guard.quota_snapshot(now=now)
    assert final_snap["tiers"]["neural2"]["used"] == 950_000


def test_module_level_convenience_api_uses_data_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(google_quota, "get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(google_quota, "_DEFAULT_GUARD", None)

    res = google_quota.reserve("cmn-TW-Standard-B", 250, now=now)
    assert res["used"] == 250
    snap = google_quota.quota_snapshot(now=now)
    assert snap["tiers"]["standard"]["used"] == 250
    assert (tmp_path / "tts_quota" / "google_tts_usage.json").is_file()

    updated = google_quota.update_quota_settings(
        allow_overage=True,
        tier="standard",
        locked=True,
        now=now,
    )
    assert updated["allow_overage"] is True
    assert updated["tiers"]["standard"]["used"] == 250
    assert updated["tiers"]["standard"]["manually_locked"] is True


def test_update_quota_settings_is_atomic_on_validation_failure(tmp_path: Path) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")
    guard.reserve("cmn-TW-Standard-A", 1_000, now=now)

    # Invalid tier/lock combination must reject before mutating allow_overage
    with pytest.raises(ValueError):
        guard.update_quota_settings(
            allow_overage=True,
            tier="nonexistent",
            locked=True,
            now=now,
        )

    snap = guard.quota_snapshot(now=now)
    assert snap["allow_overage"] is False
    assert snap["tiers"]["standard"]["used"] == 1_000
    assert snap["tiers"]["standard"]["manually_locked"] is False

    # Valid combined update commits both fields together
    committed = guard.update_quota_settings(
        allow_overage=True,
        tier="standard",
        locked=True,
        now=now,
    )
    assert committed["allow_overage"] is True
    assert committed["tiers"]["standard"]["used"] == 1_000
    assert committed["tiers"]["standard"]["manually_locked"] is True


def test_normalize_prunes_removed_instant_custom_and_unknown_tiers(tmp_path: Path) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    ledger_path = tmp_path / "usage.json"
    ledger_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "period": "2026-12",
                "allow_overage": False,
                "tiers": {
                    "standard": {"used": 123, "manually_locked": False},
                    "instant-custom": {"used": 0, "manually_locked": False},
                    "unknown": {"used": 50, "manually_locked": False},
                },
                "cloud_sync": {
                    "status": "synced",
                    "period": "2026-12",
                    "table": "proj.ds.tbl",
                    "cloud_tiers": {
                        "standard": 100,
                        "instant-custom": 0,
                        "unknown": 10,
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    guard = GoogleTTSQuotaGuard(ledger_path=ledger_path)
    snap = guard.quota_snapshot(now=now)
    assert set(snap["tiers"]) == {"standard", "wavenet", "neural2", "polyglot", "chirp3-hd", "studio"}
    assert set(snap["cloud_sync"]["cloud_tiers"]) == set(snap["tiers"])
    assert snap["tiers"]["standard"]["used"] == 123

    persisted = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert "instant-custom" not in persisted["tiers"]
    assert "unknown" not in persisted["tiers"]
    assert "instant-custom" not in persisted["cloud_sync"]["cloud_tiers"]
    assert "unknown" not in persisted["cloud_sync"]["cloud_tiers"]
