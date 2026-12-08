"""Choose an exact JMA run for isolated generation; this never publishes."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import fcntl
import json
from pathlib import Path
import re

HORIZONS = {0: 264, 6: 132, 12: 264, 18: 132}
REQUIRED = {"precipitation", "temperature_2m", "geopotential_height_500hPa"}
MAX_AGE = timedelta(hours=36)
MODEL = "jmag"

def stamp(value: str) -> datetime:
    """Parse a UTC source time; never silently interpret a timezone."""
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("expected UTC timestamp")
    return datetime.fromisoformat(value[:-1] + "+00:00").astimezone(timezone.utc)

def cycle(value: str) -> datetime:
    """Parse a ten-digit run ID on a GSM synoptic cycle."""
    if not isinstance(value, str) or not re.fullmatch(r"20\d{8}", value):
        raise ValueError("invalid JMA cycle identifier")
    result = datetime.strptime(value, "%Y%m%d%H").replace(tzinfo=timezone.utc)
    if result.hour not in HORIZONS:
        raise ValueError("not a supported JMA cycle")
    return result

def decide(meta: dict, catalog: dict, now: datetime) -> dict:
    """Admit only a newer, complete, fresh exact source run for staging."""
    if now.utcoffset() != timedelta(0):
        raise ValueError("now must be UTC")
    live = cycle(catalog["models"][MODEL]["run"])
    init = stamp(meta["reference_time"])
    run_id = init.strftime("%Y%m%d%H")
    if cycle(run_id) != init or max(init, live) > now:
        raise ValueError("misaligned or future JMA cycle")
    horizon = HORIZONS[init.hour]
    receipt = {"model": MODEL, "source_run": run_id, "public_run": live.strftime("%Y%m%d%H"),
               "horizon_hours": horizon, "may_publish": False}
    if init <= live:
        return dict(receipt, state="no_new_cycle")
    if now - init > MAX_AGE:
        return dict(receipt, state="source_stale")
    if meta.get("completed") is not True:
        return dict(receipt, state="source_in_progress")
    times = meta.get("valid_times")
    variables = meta.get("variables")
    if not isinstance(times, list) or not 1 <= len(times) <= 90:
        raise ValueError("invalid exact valid-time list")
    if not isinstance(variables, list) or len(variables) > 1000 or any(not isinstance(v, str) for v in variables):
        raise ValueError("invalid variable list")
    parsed = [stamp(t) for t in times]
    lead_hours = list(range(0, horizon + 1, 6))
    expected = [init + timedelta(hours=h) for h in lead_hours]
    if parsed != expected:
        return dict(receipt, state="incorrect_forecast_boundaries",
                    missing_hours=[h for h,t in zip(lead_hours, expected) if t not in parsed])
    missing = sorted(REQUIRED - set(variables))
    if missing:
        return dict(receipt, state="source_missing_variables", missing=missing)
    return dict(receipt, state="stage_exact_cycle", required_hours=lead_hours,
                pending_checks=["independent GRIB2 comparison", "mandatory rain windows",
                                "Iran elevation-aware rain and temperature rasters", "public release authorization"])

def main() -> None:
    """Emit a private dry-run receipt under a single-caller lock."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--now", type=stamp)
    args = parser.parse_args()
    with args.lock.open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({"model": MODEL, "state": "already_checking", "may_publish": False}))
            return
        metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
        catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
        result = decide(metadata, catalog, args.now or datetime.now(timezone.utc))
        print(json.dumps(result, sort_keys=True))

if __name__ == "__main__":
    main()
