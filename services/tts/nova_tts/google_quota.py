# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Google Cloud TTS free-tier quota guard and local usage ledger."""

from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from nova_core.utils.paths import get_data_dir

SCHEMA_VERSION = 1
PACIFIC_TZ = ZoneInfo("America/Los_Angeles")
TAIPEI_TZ = ZoneInfo("Asia/Taipei")
UTC_TZ = ZoneInfo("UTC")

WARNING_RATIO = 0.80
HARD_STOP_RATIO = 0.95

TIER_FREE_LIMITS: dict[str, int] = {
    "standard": 4_000_000,
    "wavenet": 4_000_000,
    "neural2": 1_000_000,
    "polyglot": 1_000_000,
    "chirp3-hd": 1_000_000,
    "studio": 1_000_000,
    "instant-custom": 0,
    "unknown": 1_000_000,
}

_TIER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("instant-custom", re.compile(r"(?:^|[-_\s:])(?:instant[-_\s]*)?custom(?:$|[-_\s:])")),
    ("chirp3-hd", re.compile(r"(?:^|[-_\s:])chirp(?:\s*3)?[-_\s:]*hd(?:$|[-_\s:])")),
    ("standard", re.compile(r"(?:^|[-_\s:])standard(?:$|[-_\s:])")),
    ("wavenet", re.compile(r"(?:^|[-_\s:])wavenet(?:$|[-_\s:])")),
    ("neural2", re.compile(r"(?:^|[-_\s:])neural2(?:$|[-_\s:])")),
    ("polyglot", re.compile(r"(?:^|[-_\s:])polyglot(?:$|[-_\s:])")),
    ("studio", re.compile(r"(?:^|[-_\s:])studio(?:$|[-_\s:])")),
)


def classify_voice_tier(voice_name: str | None) -> str:
    """Classify a Google Cloud TTS voice name into its billing/free-quota tier."""
    if not isinstance(voice_name, str):
        return "unknown"
    normalized = voice_name.strip().lower()
    if not normalized:
        return "unknown"
    for tier, pattern in _TIER_PATTERNS:
        if pattern.search(normalized):
            return tier
    return "unknown"


def _to_pacific(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(PACIFIC_TZ)
    if now.tzinfo is None:
        return now.replace(tzinfo=PACIFIC_TZ)
    return now.astimezone(PACIFIC_TZ)


def billing_period_for(now: datetime | None = None) -> str:
    """Return the US Pacific billing cycle key (YYYY-MM) for the given instant."""
    pacific_dt = _to_pacific(now)
    return f"{pacific_dt.year:04d}-{pacific_dt.month:02d}"


def next_reset_times(now: datetime | None = None) -> dict[str, str]:
    """Return the next monthly 00:00 America/Los_Angeles reset timestamps."""
    pacific_dt = _to_pacific(now)
    if pacific_dt.month == 12:
        next_year, next_month = pacific_dt.year + 1, 1
    else:
        next_year, next_month = pacific_dt.year, pacific_dt.month + 1
    reset_pacific = datetime(next_year, next_month, 1, 0, 0, 0, tzinfo=PACIFIC_TZ)
    return {
        "pacific": reset_pacific.isoformat(),
        "utc": reset_pacific.astimezone(UTC_TZ).isoformat(),
        "taipei": reset_pacific.astimezone(TAIPEI_TZ).isoformat(),
    }



class GoogleTTSQuotaExceededError(RuntimeError):
    """Raised when a Google Cloud TTS request is blocked by the local quota guard."""

    failure_reason = "google_tts_quota_exceeded"

    def __init__(
        self,
        message: str,
        *,
        tier: str,
        voice_name: str,
        used: int,
        free_limit: int,
        hard_stop_limit: int,
        reason: str,
    ) -> None:
        super().__init__(message)
        self.tier = tier
        self.voice_name = voice_name
        self.used = used
        self.free_limit = free_limit
        self.hard_stop_limit = hard_stop_limit
        self.reason = reason


def default_ledger_path() -> Path:
    """Return the default persistent quota ledger path under data/tts_quota."""
    return get_data_dir() / "tts_quota" / "google_tts_usage.json"


def _validate_non_negative_int(value: int, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _fresh_state(period: str, now_utc_iso: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "period": period,
        "allow_overage": False,
        "tiers": {
            tier: {"used": 0, "manually_locked": False}
            for tier in TIER_FREE_LIMITS
        },
        "updated_at": now_utc_iso,
    }


def _build_tier_status(
    tier: str,
    entry: dict[str, Any],
    *,
    allow_overage: bool,
) -> dict[str, Any]:
    free_limit = TIER_FREE_LIMITS[tier]
    used = int(entry.get("used", 0))
    manually_locked = bool(entry.get("manually_locked", False))
    warning_threshold = int(free_limit * WARNING_RATIO)
    hard_stop_limit = int(free_limit * HARD_STOP_RATIO)

    if free_limit > 0:
        remaining = max(0, free_limit - used)
        remaining_pct = max(0.0, (free_limit - used) / free_limit * 100.0)
        used_pct = used / free_limit * 100.0
        warning_active = used >= warning_threshold
        hard_stop_active = used >= hard_stop_limit
    else:
        remaining = 0
        remaining_pct = 0.0
        used_pct = 100.0 if used > 0 else 0.0
        warning_active = True
        hard_stop_active = True

    blocked = manually_locked or (not allow_overage and hard_stop_active)
    return {
        "tier": tier,
        "used": used,
        "free_limit": free_limit,
        "remaining": remaining,
        "remaining_pct": remaining_pct,
        "used_pct": used_pct,
        "warning_threshold": warning_threshold,
        "hard_stop_limit": hard_stop_limit,
        "warning_active": warning_active,
        "hard_stop_active": hard_stop_active,
        "manually_locked": manually_locked,
        "blocked": blocked,
        "allow_overage": allow_overage,
    }


def _assert_quota_allowed(
    *,
    tier: str,
    voice_name: str,
    char_count: int,
    tier_entry: dict[str, Any],
    allow_overage: bool,
) -> None:
    free_limit = TIER_FREE_LIMITS[tier]
    hard_stop_limit = int(free_limit * HARD_STOP_RATIO)
    current_used = int(tier_entry["used"])
    manually_locked = bool(tier_entry["manually_locked"])

    if manually_locked:
        raise GoogleTTSQuotaExceededError(
            f"Google TTS tier '{tier}' is manually locked",
            tier=tier,
            voice_name=voice_name,
            used=current_used,
            free_limit=free_limit,
            hard_stop_limit=hard_stop_limit,
            reason="manually_locked",
        )

    if not allow_overage:
        if free_limit == 0:
            raise GoogleTTSQuotaExceededError(
                f"Google TTS tier '{tier}' has zero free quota and overage is disabled",
                tier=tier,
                voice_name=voice_name,
                used=current_used,
                free_limit=free_limit,
                hard_stop_limit=hard_stop_limit,
                reason="zero_free_tier",
            )
        if current_used >= hard_stop_limit or current_used + char_count > hard_stop_limit:
            raise GoogleTTSQuotaExceededError(
                f"Google TTS tier '{tier}' would exceed 95% hard-stop limit "
                f"({current_used + char_count} > {hard_stop_limit})",
                tier=tier,
                voice_name=voice_name,
                used=current_used,
                free_limit=free_limit,
                hard_stop_limit=hard_stop_limit,
                reason="hard_stop_exceeded",
            )


class GoogleTTSQuotaGuard:
    """Thread- and process-safe per-tier Google Cloud TTS free quota guard."""

    def __init__(self, ledger_path: Path | str | None = None) -> None:
        self.path = Path(ledger_path) if ledger_path is not None else default_ledger_path()
        self._thread_lock = threading.RLock()

    @contextmanager
    def _locked_ledger(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_suffix(f"{self.path.suffix}.lock")
        with self._thread_lock:
            with open(lock_path, "a+", encoding="utf-8") as lock_file:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _read_raw_state(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        return data

    def _normalize_state(
        self, raw: dict[str, Any] | None, *, period: str, now_utc_iso: str
    ) -> tuple[dict[str, Any], bool]:
        if raw is None or raw.get("period") != period:
            return _fresh_state(period, now_utc_iso), True

        tiers_raw = raw.get("tiers")
        if not isinstance(tiers_raw, dict):
            return _fresh_state(period, now_utc_iso), True

        changed = False
        normalized_tiers: dict[str, dict[str, Any]] = {}
        for tier in TIER_FREE_LIMITS:
            item = tiers_raw.get(tier)
            if not isinstance(item, dict):
                normalized_tiers[tier] = {"used": 0, "manually_locked": False}
                changed = True
                continue
            used = item.get("used", 0)
            if isinstance(used, bool) or not isinstance(used, int) or used < 0:
                used = 0
                changed = True
            normalized_tiers[tier] = {
                "used": used,
                "manually_locked": bool(item.get("manually_locked", False)),
            }

        state = {
            "schema_version": SCHEMA_VERSION,
            "period": period,
            "allow_overage": bool(raw.get("allow_overage", False)),
            "tiers": normalized_tiers,
            "updated_at": str(raw.get("updated_at") or now_utc_iso),
        }
        return state, changed

    def _write_state_atomic(self, state: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(state, ensure_ascii=False, indent=2)
        temporary_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary_path = handle.name
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, self.path)
        except Exception:
            if temporary_path:
                Path(temporary_path).unlink(missing_ok=True)
            raise

    def _load_for_now(self, now: datetime | None) -> tuple[dict[str, Any], datetime]:
        pacific_now = _to_pacific(now)
        period = billing_period_for(pacific_now)
        now_utc_iso = pacific_now.astimezone(UTC_TZ).isoformat()
        state, changed = self._normalize_state(
            self._read_raw_state(),
            period=period,
            now_utc_iso=now_utc_iso,
        )
        if changed:
            self._write_state_atomic(state)
        return state, pacific_now

    def _build_snapshot(self, state: dict[str, Any], pacific_now: datetime) -> dict[str, Any]:
        allow_overage = bool(state.get("allow_overage", False))
        tiers_snapshot = {
            tier: _build_tier_status(tier, state["tiers"][tier], allow_overage=allow_overage)
            for tier in TIER_FREE_LIMITS
        }
        return {
            "schema_version": SCHEMA_VERSION,
            "month": state["period"],
            "period": state["period"],
            "timezone": str(PACIFIC_TZ),
            "warning_ratio": WARNING_RATIO,
            "hard_stop_ratio": HARD_STOP_RATIO,
            "allow_overage": allow_overage,
            "next_reset_at": next_reset_times(pacific_now),
            "tiers": tiers_snapshot,
            "updated_at": state.get("updated_at"),
        }

    def check_quota(
        self,
        voice_name: str,
        char_count: int = 0,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Verify guard rules for voice_name and char_count without mutating usage."""
        _validate_non_negative_int(char_count, "char_count")
        tier = classify_voice_tier(voice_name)

        with self._locked_ledger():
            state, _ = self._load_for_now(now)
            allow_overage = bool(state.get("allow_overage", False))
            tier_entry = state["tiers"][tier]
            _assert_quota_allowed(
                tier=tier,
                voice_name=voice_name,
                char_count=char_count,
                tier_entry=tier_entry,
                allow_overage=allow_overage,
            )
            return _build_tier_status(tier, tier_entry, allow_overage=allow_overage)

    def record_usage(
        self,
        voice_name: str,
        char_count: int,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Record successfully synthesized char_count for voice_name's tier."""
        _validate_non_negative_int(char_count, "char_count")
        tier = classify_voice_tier(voice_name)

        with self._locked_ledger():
            state, pacific_now = self._load_for_now(now)
            allow_overage = bool(state.get("allow_overage", False))
            tier_entry = state["tiers"][tier]
            tier_entry["used"] = int(tier_entry["used"]) + char_count
            state["updated_at"] = pacific_now.astimezone(UTC_TZ).isoformat()
            self._write_state_atomic(state)
            return _build_tier_status(tier, tier_entry, allow_overage=allow_overage)

    def reserve(
        self,
        voice_name: str,
        char_count: int,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Atomically verify guard rules and pre-deduct char_count for voice_name's tier."""
        _validate_non_negative_int(char_count, "char_count")
        tier = classify_voice_tier(voice_name)

        with self._locked_ledger():
            state, pacific_now = self._load_for_now(now)
            allow_overage = bool(state.get("allow_overage", False))
            tier_entry = state["tiers"][tier]
            _assert_quota_allowed(
                tier=tier,
                voice_name=voice_name,
                char_count=char_count,
                tier_entry=tier_entry,
                allow_overage=allow_overage,
            )
            tier_entry["used"] = int(tier_entry["used"]) + char_count
            state["updated_at"] = pacific_now.astimezone(UTC_TZ).isoformat()
            self._write_state_atomic(state)
            return _build_tier_status(tier, tier_entry, allow_overage=allow_overage)

    def quota_snapshot(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Return a complete read-only snapshot of current monthly quota state."""
        with self._locked_ledger():
            state, pacific_now = self._load_for_now(now)
            return self._build_snapshot(state, pacific_now)


    def update_quota_settings(
        self,
        *,
        allow_overage: bool | None = None,
        tier: str | None = None,
        used_offset: int | None = None,
        locked: bool | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Atomically validate and commit allow_overage, used_offset, and tier lock."""
        if allow_overage is None and used_offset is None and locked is None:
            raise ValueError("請提供要更新的額度設定")
        if allow_overage is not None and not isinstance(allow_overage, bool):
            raise ValueError("allow_overage 必須為布林值")

        normalized_tier: str | None = None
        if tier is not None or used_offset is not None or locked is not None:
            normalized_tier = str(tier or "").strip().lower()
            _validate_tier(normalized_tier)
            if used_offset is None and locked is None:
                raise ValueError("請指定 used_offset 或 locked")
            if locked is not None and not isinstance(locked, bool):
                raise ValueError("locked 必須為布林值")
            if used_offset is not None and (
                isinstance(used_offset, bool)
                or not isinstance(used_offset, int)
                or used_offset <= 0
            ):
                raise ValueError("used_offset 必須為大於目前用量的正整數")

        with self._locked_ledger():
            state, pacific_now = self._load_for_now(now)
            if normalized_tier is not None and used_offset is not None:
                current_used = int(state["tiers"][normalized_tier]["used"])
                if used_offset <= current_used:
                    raise ValueError(
                        f"僅支援向上調整用量（須大於目前 {current_used}）"
                    )

            if allow_overage is not None:
                state["allow_overage"] = allow_overage
            if normalized_tier is not None:
                tier_entry = state["tiers"][normalized_tier]
                if used_offset is not None:
                    tier_entry["used"] = used_offset
                if locked is not None:
                    tier_entry["manually_locked"] = locked
            state["updated_at"] = pacific_now.astimezone(UTC_TZ).isoformat()
            self._write_state_atomic(state)
            return self._build_snapshot(state, pacific_now)

    def set_allow_overage(
        self,
        enabled: bool,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Toggle whether overage beyond free-tier limits is permitted for the current month."""
        with self._locked_ledger():
            state, pacific_now = self._load_for_now(now)
            state["allow_overage"] = bool(enabled)
            state["updated_at"] = pacific_now.astimezone(UTC_TZ).isoformat()
            self._write_state_atomic(state)
            return self._build_snapshot(state, pacific_now)

    def adjust_used_offset(
        self,
        tier: str,
        new_used: int,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Manually increase a tier's used character offset; downward or zero resets are rejected."""
        _validate_tier(tier)
        _validate_non_negative_int(new_used, "new_used")

        with self._locked_ledger():
            state, pacific_now = self._load_for_now(now)
            tier_entry = state["tiers"][tier]
            current_used = int(tier_entry["used"])
            if new_used <= current_used:
                raise ValueError(
                    f"new_used ({new_used}) must be strictly greater than current used ({current_used})"
                )
            tier_entry["used"] = new_used
            state["updated_at"] = pacific_now.astimezone(UTC_TZ).isoformat()
            self._write_state_atomic(state)
            return _build_tier_status(
                tier,
                tier_entry,
                allow_overage=bool(state.get("allow_overage", False)),
            )

    def set_tier_locked(
        self,
        tier: str,
        locked: bool,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Manually lock or unlock a voice tier."""
        _validate_tier(tier)

        with self._locked_ledger():
            state, pacific_now = self._load_for_now(now)
            tier_entry = state["tiers"][tier]
            tier_entry["manually_locked"] = bool(locked)
            state["updated_at"] = pacific_now.astimezone(UTC_TZ).isoformat()
            self._write_state_atomic(state)
            return _build_tier_status(
                tier,
                tier_entry,
                allow_overage=bool(state.get("allow_overage", False)),
            )


def _validate_tier(tier: str) -> None:
    if tier not in TIER_FREE_LIMITS:
        raise ValueError(f"Unknown Google TTS quota tier: {tier!r}")


_DEFAULT_GUARD_LOCK = threading.Lock()
_DEFAULT_GUARD: GoogleTTSQuotaGuard | None = None


def get_default_quota_guard() -> GoogleTTSQuotaGuard:
    """Return the process-wide default GoogleTTSQuotaGuard instance."""
    global _DEFAULT_GUARD
    with _DEFAULT_GUARD_LOCK:
        if _DEFAULT_GUARD is None or _DEFAULT_GUARD.path != default_ledger_path():
            _DEFAULT_GUARD = GoogleTTSQuotaGuard()
        return _DEFAULT_GUARD


def check_quota(
    voice_name: str,
    char_count: int = 0,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Check quota guard rules on the default quota guard without mutating usage."""
    return get_default_quota_guard().check_quota(voice_name, char_count, now=now)


def record_usage(
    voice_name: str,
    char_count: int,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record synthesized char_count on the default quota guard."""
    return get_default_quota_guard().record_usage(voice_name, char_count, now=now)


def reserve(
    voice_name: str,
    char_count: int,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Reserve char_count characters on the default quota guard."""
    return get_default_quota_guard().reserve(voice_name, char_count, now=now)


def set_allow_overage(
    enabled: bool,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Toggle monthly allow_overage on the default quota guard."""
    return get_default_quota_guard().set_allow_overage(enabled, now=now)


def adjust_used_offset(
    tier: str,
    new_used: int,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Increase a tier's used character offset on the default quota guard."""
    return get_default_quota_guard().adjust_used_offset(tier, new_used, now=now)


def set_tier_locked(
    tier: str,
    locked: bool,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Set manual lock for a tier on the default quota guard."""
    return get_default_quota_guard().set_tier_locked(tier, locked, now=now)


def update_quota_settings(
    *,
    allow_overage: bool | None = None,
    tier: str | None = None,
    used_offset: int | None = None,
    locked: bool | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Atomically update quota settings on the default quota guard."""
    return get_default_quota_guard().update_quota_settings(
        allow_overage=allow_overage,
        tier=tier,
        used_offset=used_offset,
        locked=locked,
        now=now,
    )


def quota_snapshot(*, now: datetime | None = None) -> dict[str, Any]:
    """Return the current quota snapshot from the default quota guard."""
    return get_default_quota_guard().quota_snapshot(now=now)
