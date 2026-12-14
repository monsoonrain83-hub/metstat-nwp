"""Validate Open-Meteo forecast series; never turn absent hours into dry hours."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import isfinite

HOUR = timedelta(hours=1)


class DailyQuota(RuntimeError):
    """The provider will not accept more calls today."""


def quota_recovery_seconds(message: str, retry_after: str | None) -> int:
    """For a short rate limit, honor at least 65s. Never retry a daily/hourly cap."""
    text=message.lower()
    if "limit" in text and ("daily" in text or "hourly" in text):
        raise DailyQuota("Open-Meteo hourly/daily quota exhausted")
    try:
        wait=int(retry_after or "65")
    except ValueError:
        raise DailyQuota("Unclear Retry-After; preserve the last complete forecast") from None
    if wait>120:
        raise DailyQuota("Retry-After exceeds the publisher's short retry budget")
    return max(65,wait)


def hourly_mm(observation: dict, horizon: int) -> tuple[tuple[str, ...], tuple[float | None, ...]]:
    """Read one UTC, evenly spaced, millimetre rainfall series of the requested length."""
    time = observation["hourly"]["time"]
    values = observation["hourly"]["precipitation"]
    units = observation["hourly_units"]
    if units["precipitation"] != "mm" or observation.get("utc_offset_seconds") != 0:
        raise ValueError("unexpected UTC offset or precipitation unit")
    if not isinstance(time, list) or not isinstance(values, list) or len(time) != horizon or len(values) != horizon:
        raise ValueError("incomplete hourly series")
    clock = [datetime.fromisoformat(t.replace("Z", "+00:00")) for t in time]
    clock = [t if t.tzinfo else t.replace(tzinfo=timezone.utc) for t in clock]
    if any(t.utcoffset() != timedelta(0) or t.minute or t.second or t.microsecond for t in clock):
        raise ValueError("non-UTC hour")
    if any(b - a != HOUR for a, b in zip(clock, clock[1:])):
        raise ValueError("non-contiguous source clock")
    valid = (float(v) if type(v) in (int, float) and isfinite(v) and v >= 0 else None for v in values)
    return tuple(t.strftime("%Y-%m-%dT%H:%M") for t in clock), tuple(valid)


def rolling_complete(values: tuple[float | None, ...], window: int) -> tuple[float, int] | None:
    """Take the maximum complete window using an O(n) sliding sum."""
    if not 1 <= window <= len(values):
        return None
    total = 0.0
    missing = 0
    best = None
    for i, value in enumerate(values):
        if value is None:
            missing += 1
        else:
            total += value
        if i >= window:
            old = values[i - window]
            if old is None:
                missing -= 1
            else:
                total -= old
        if i >= window - 1 and missing == 0:
            # Allow only round-off drift; actual input was checked nonnegative.
            candidate = max(0.0, total)
            if best is None or candidate > best[0] + 1e-9:
                best = (candidate, i - window + 1)
    return best
