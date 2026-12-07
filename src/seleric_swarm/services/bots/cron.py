"""Cron arithmetic for bot schedules. Pure, so the store can validate a schedule without importing the scheduler."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from croniter import croniter


def next_cron(expr: str, tz: str, after: datetime | None = None) -> datetime:
    """Next fire time (UTC) of a 5-field cron expression read in ``tz`` (so 0 9 * * * Asia/Kolkata is 03:30 UTC)."""
    zone = ZoneInfo(tz)
    start = (after or datetime.now(UTC)).astimezone(zone)
    return croniter(expr, start).get_next(datetime).astimezone(UTC)
