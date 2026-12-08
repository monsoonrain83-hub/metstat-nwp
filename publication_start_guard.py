#!/usr/bin/env python3
"""Read-only decision gate for one exact provider cycle. It never starts a job."""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ACTIVE = {"requested", "pending", "queued", "waiting", "in_progress", "running"}
COOLDOWN = timedelta(minutes=45)
MAX_ATTEMPTS = 2

def instant(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("timezone required")
    return result.astimezone(timezone.utc)

def decision(spec, now):
    target = spec["cycle"]
    current = spec.get("catalog_cycle")
    due = instant(spec["not_before"])
    key = (spec["model"], target)
    jobs = spec.get("jobs", [])
    same = [j for j in jobs if (j.get("model"), j.get("cycle")) == key]
    def outcome(state, **extra):
        return {"model": key[0], "cycle": target, "decision": state,
                "eligible_for_dispatch": state == "ready", **extra}
    if now < due:
        return outcome("not_due")
    if current is not None and current > target:
        return outcome("superseded")
    required = {(x["region"], x["parameter"], x["lead"]) for x in spec["required"]}
    actual = {(x["region"], x["parameter"], x["lead"]) for x in spec.get("verified_frames", [])
              if x.get("cycle") == target and x.get("decoded") is True}
    if not required:
        return outcome("coverage_contract_unknown")
    missing = sorted(required-actual)
    if current == target and not missing:
        return outcome("already_published")
    src = spec.get("source") or {}
    if src.get("cycle") != target or src.get("status") != "verified" or not src.get("url"):
        return outcome("waiting_for_source", missing=missing)
    if not spec.get("job_inventory_verified"):
        return outcome("job_inventory_unknown", missing=missing)
    workflow = spec.get("workflow")
    if any(j.get("state") in ACTIVE and (j in same or (workflow and j.get("workflow") == workflow)) for j in jobs):
        return outcome("already_active", missing=missing)
    if not workflow or not spec.get("exact_cycle_dispatch_verified"):
        return outcome("no_verified_run_specific_publisher", missing=missing)
    if not spec.get("lock_verified"):
        return outcome("publisher_lock_unknown", missing=missing)
    attempts = [instant(j["attempt_at"]) for j in same if j.get("attempt_at")]
    if len(attempts) >= MAX_ATTEMPTS:
        return outcome("retry_budget_exhausted", missing=missing)
    if attempts and now - max(attempts) < COOLDOWN:
        return outcome("retry_cooldown", missing=missing)
    return outcome("ready", missing=missing, workflow=workflow, idempotency_key="/".join(key))

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("evidence", type=Path)
    ap.add_argument("--now", type=instant, default=datetime.now(timezone.utc))
    ns = ap.parse_args()
    result = [decision(s, ns.now) for s in json.loads(ns.evidence.read_text())]
    print(json.dumps({"shadow_only": True, "decisions": result}, ensure_ascii=False, indent=2))
