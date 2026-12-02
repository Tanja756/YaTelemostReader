"""Timestamps: Telemost stores microseconds (``ts_mcs``), humans read local time."""

from __future__ import annotations

import time
from datetime import datetime


def iso(ts_mcs: int | None) -> str | None:
    """ISO 8601 in the local timezone, second precision."""
    if not ts_mcs:
        return None
    return datetime.fromtimestamp(ts_mcs / 1e6).astimezone().isoformat(timespec="seconds")


def human(ts_mcs: int | None) -> str:
    """``2026-09-23 14:05`` in local time, or an empty string."""
    if not ts_mcs:
        return ""
    return datetime.fromtimestamp(ts_mcs / 1e6).astimezone().strftime("%Y-%m-%d %H:%M")


def clock(ts_mcs: int | None) -> str:
    """``14:05`` in local time, for a transcript already grouped by day."""
    if not ts_mcs:
        return ""
    return datetime.fromtimestamp(ts_mcs / 1e6).astimezone().strftime("%H:%M")


def day(ts_mcs: int | None) -> str:
    """``2026-09-23`` in local time, for grouping a transcript by day."""
    if not ts_mcs:
        return ""
    return datetime.fromtimestamp(ts_mcs / 1e6).astimezone().strftime("%Y-%m-%d")


def to_mcs(value: str | int) -> int:
    """Accept an exact ``ts_mcs`` or an ISO 8601 timestamp."""
    if isinstance(value, int):
        return value
    text = value.strip()
    if text.isdigit():
        return int(text)
    return int(datetime.fromisoformat(text).timestamp() * 1e6)


def now_mcs() -> int:
    return int(time.time() * 1e6)
