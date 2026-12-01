# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for Google Cloud TTS free-tier quota guard and local usage ledger."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from nova_tts import google_quota
from nova_tts.google_quota import (
    TIER_FREE_LIMITS,
    GoogleTTSQuotaExceededError,
    GoogleTTSQuotaGuard,
    billing_period_for,
    classify_voice_tier,
    next_reset_times,
)

pytestmark = pytest.mark.speech


@pytest.mark.parametrize(
    ("voice_name", "expected_tier", "expected_limit"),
    [
        ("cmn-TW-Standard-A", "standard", 4_000_000),
        ("cmn-TW-Wavenet-A", "wavenet", 4_000_000),
        ("en-US-WaveNet-D", "wavenet", 4_000_000),
        ("en-US-Neural2-F", "neural2", 1_000_000),
        ("en-US-Polyglot-1", "polyglot", 1_000_000),
        ("en-US-Chirp3-HD-Aoede", "chirp3-hd", 1_000_000),
        ("en-US-Chirp-HD-D", "chirp3-hd", 1_000_000),
        ("en-US-Chirp 3: HD", "chirp3-hd", 1_000_000),
        ("en-US-Studio-O", "studio", 1_000_000),
        ("en-US-Instant-Custom-1", "instant-custom", 0),
        ("custom-voice-demo", "instant-custom", 0),
        ("en-US-Journey-F", "unknown", 1_000_000),
        ("", "unknown", 1_000_000),
        (None, "unknown", 1_000_000),
    ],
)
def test_classify_voice_tier_and_free_limits(
    voice_name: str | None,
    expected_tier: str,
    expected_limit: int,
) -> None:
    tier = classify_voice_tier(voice_name)
    assert tier == expected_tier
    assert TIER_FREE_LIMITS[tier] == expected_limit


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



def test_reserve_triggers_warning_at_80_pct_and_hard_stop_at_95_pct(tmp_path: Path) -> None:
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

    with pytest.raises(GoogleTTSQuotaExceededError) as exc_info:
        guard.reserve("en-US-Neural2-F", 1, now=now)
    assert exc_info.value.failure_reason == "google_tts_quota_exceeded"

    # Other tiers remain independent and usable
    standard = guard.reserve("cmn-TW-Standard-A", 1_000, now=now)
    assert standard["tier"] == "standard"
    assert standard["used"] == 1_000
    assert standard["free_limit"] == 4_000_000


def test_check_quota_does_not_mutate_and_record_usage_commits_after_success(tmp_path: Path) -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")

    checked = guard.check_quota("en-US-Studio-O", 949_990, now=now)
    assert checked["used"] == 0
    assert guard.quota_snapshot(now=now)["tiers"]["studio"]["used"] == 0

    recorded = guard.record_usage("en-US-Studio-O", 949_990, now=now)
    assert recorded["used"] == 949_990

    # Overflow check raises without mutating used
    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.check_quota("en-US-Studio-O", 11, now=now)
    assert guard.quota_snapshot(now=now)["tiers"]["studio"]["used"] == 949_990

    # Exact fit succeeds and reaching 95% hard stop blocks subsequent check_quota(voice, 0)
    guard.check_quota("en-US-Studio-O", 10, now=now)
    guard.record_usage("en-US-Studio-O", 10, now=now)
    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.check_quota("en-US-Studio-O", 0, now=now)


def test_reserve_blocks_zero_free_tier_and_rejects_invalid_char_count(tmp_path: Path) -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")

    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.check_quota("en-US-Instant-Custom-1", 1, now=now)
    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.reserve("en-US-Instant-Custom-1", 1, now=now)

    with pytest.raises(ValueError):
        guard.reserve("cmn-TW-Standard-A", -1, now=now)
    with pytest.raises(ValueError):
        guard.reserve("cmn-TW-Standard-A", True, now=now)
    with pytest.raises(ValueError):
        guard.check_quota("cmn-TW-Standard-A", -1, now=now)
    with pytest.raises(ValueError):
        guard.record_usage("cmn-TW-Standard-A", False, now=now)



def test_allow_overage_unlocks_5_pct_and_zero_tier_and_resets_on_pacific_rollover(
    tmp_path: Path,
) -> None:
    dec_now = datetime(2026, 12, 31, 23, 59, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")

    guard.reserve("en-US-Chirp3-HD-Aoede", 950_000, now=dec_now)
    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.reserve("en-US-Chirp3-HD-Aoede", 10, now=dec_now)

    snap = guard.set_allow_overage(True, now=dec_now)
    assert snap["month"] == "2026-12"
    assert snap["period"] == "2026-12"
    assert snap["warning_ratio"] == pytest.approx(0.8)
    assert snap["hard_stop_ratio"] == pytest.approx(0.95)
    assert snap["allow_overage"] is True
    assert snap["tiers"]["chirp3-hd"]["allow_overage"] is True
    assert snap["tiers"]["chirp3-hd"]["blocked"] is False

    overage_res = guard.reserve("en-US-Chirp3-HD-Aoede", 100_000, now=dec_now)
    assert overage_res["used"] == 1_050_000
    assert overage_res["remaining"] == 0
    assert overage_res["used_pct"] == pytest.approx(105.0)

    custom_res = guard.reserve("en-US-Instant-Custom-1", 500, now=dec_now)
    assert custom_res["used"] == 500

    guard.set_tier_locked("standard", True, now=dec_now)

    still_dec = datetime(2027, 1, 1, 7, 59, 59, tzinfo=timezone.utc)
    assert guard.quota_snapshot(now=still_dec)["month"] == "2026-12"
    assert guard.quota_snapshot(now=still_dec)["allow_overage"] is True

    jan_pacific = datetime(2027, 1, 1, 8, 0, 0, tzinfo=timezone.utc)
    jan_snap = guard.quota_snapshot(now=jan_pacific)
    assert jan_snap["month"] == "2027-01"
    assert jan_snap["allow_overage"] is False
    assert jan_snap["tiers"]["chirp3-hd"]["used"] == 0
    assert jan_snap["tiers"]["instant-custom"]["used"] == 0
    assert jan_snap["tiers"]["standard"]["manually_locked"] is False

    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.reserve("en-US-Instant-Custom-1", 1, now=jan_pacific)


def test_adjust_used_offset_only_allows_upward_updates(tmp_path: Path) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")
    guard.reserve("en-US-Polyglot-1", 5_000, now=now)

    with pytest.raises(ValueError):
        guard.adjust_used_offset("polyglot", 5_000, now=now)
    with pytest.raises(ValueError):
        guard.adjust_used_offset("polyglot", 1_000, now=now)
    with pytest.raises(ValueError):
        guard.adjust_used_offset("polyglot", 0, now=now)
    with pytest.raises(ValueError):
        guard.adjust_used_offset("nonexistent-tier", 10_000, now=now)

    updated = guard.adjust_used_offset("polyglot", 960_000, now=now)
    assert updated["used"] == 960_000
    assert updated["blocked"] is True

    with pytest.raises(GoogleTTSQuotaExceededError):
        guard.reserve("en-US-Polyglot-1", 1, now=now)


def test_manual_tier_lock_blocks_even_with_overage_and_can_unlock(tmp_path: Path) -> None:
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


def test_concurrent_reservations_preserve_exact_counts_and_hard_stop(tmp_path: Path) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    ledger_path = tmp_path / "usage.json"
    guard = GoogleTTSQuotaGuard(ledger_path=ledger_path)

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

    guard.adjust_used_offset("neural2", 949_000, now=now)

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

    checked = google_quota.check_quota("cmn-TW-Standard-B", 250, now=now)
    assert checked["used"] == 0
    recorded = google_quota.record_usage("cmn-TW-Standard-B", 250, now=now)
    assert recorded["used"] == 250
    snap = google_quota.quota_snapshot(now=now)
    assert snap["tiers"]["standard"]["used"] == 250
    assert (tmp_path / "tts_quota" / "google_tts_usage.json").is_file()

    updated = google_quota.update_quota_settings(
        allow_overage=True,
        tier="standard",
        used_offset=500,
        locked=True,
        now=now,
    )
    assert updated["allow_overage"] is True
    assert updated["tiers"]["standard"]["used"] == 500
    assert updated["tiers"]["standard"]["manually_locked"] is True


def test_update_quota_settings_is_atomic_on_validation_failure(tmp_path: Path) -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    guard = GoogleTTSQuotaGuard(ledger_path=tmp_path / "usage.json")
    guard.reserve("cmn-TW-Standard-A", 1_000, now=now)

    with pytest.raises(ValueError):
        guard.update_quota_settings(
            allow_overage=True,
            tier="standard",
            used_offset=500,
            locked=True,
            now=now,
        )

    snap = guard.quota_snapshot(now=now)
    assert snap["allow_overage"] is False
    assert snap["tiers"]["standard"]["used"] == 1_000
    assert snap["tiers"]["standard"]["manually_locked"] is False

    committed = guard.update_quota_settings(
        allow_overage=True,
        tier="standard",
        used_offset=2_000,
        locked=True,
        now=now,
    )
    assert committed["allow_overage"] is True
    assert committed["tiers"]["standard"]["used"] == 2_000
    assert committed["tiers"]["standard"]["manually_locked"] is True
