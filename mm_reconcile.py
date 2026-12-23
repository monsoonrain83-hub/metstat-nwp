"""Read-only post-shard gate for MetStat MultiModel core products.

This is not a publisher. Core coverage and Actions shard success are necessary
but insufficient for the host's unrestricted 'complete' flag: optional product
availability and image bytes need their own verification.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import re
from pathlib import Path

REGIONS = ("iran", "fars", "me")
LEADS = {
    "t2m": range(0, 121, 3),
    "pacc": range(6, 121, 6),
    "p6": range(6, 121, 6),
    "p24": range(24, 121, 6),
}
CORE = {(region, param, hour) for region in REGIONS
        for param, hours in LEADS.items() for hour in hours}
SHARDS = {f"multimodel {i}/3" for i in range(3)}


def rain_and_temperature_sources(w):
    if not isinstance(w, str):
        return False
    rows = w.split(",")
    if any(not re.fullmatch(r"[a-z0-9]+:[0-9]{1,3}", row) for row in rows):
        return False
    weights = dict((src, int(weight)) for src, weight in (row.split(":") for row in rows))
    if len(weights) != len(rows) or any(x > 100 for x in weights.values()):
        return False
    return (any(weights.get(src, 0) > 0 for src in ("ecmwf9", "ecmwf"))
            and any(weights.get(src, 0) > 0 for src in ("gfs", "gfs25")))


def reconcile(cycle, manifest, action_run, jobs):
    if not re.fullmatch(r"[0-9]{10}", cycle):
        raise ValueError("explicit 10-digit UTC cycle required")
    start = datetime.strptime(cycle, "%Y%m%d%H").replace(tzinfo=timezone.utc)
    if start.hour not in (0, 12):
        raise ValueError("MultiModel runs on 00Z and 12Z")
    rid, attempt = action_run.get("id"), action_run.get("run_attempt")
    if action_run.get("path") != ".github/workflows/nwp.yml" or action_run.get("head_branch") != "main":
        raise ValueError("expected classic main-branch NWP workflow")
    if type(rid) is not int or rid <= 0 or type(attempt) is not int or attempt <= 0:
        raise ValueError("explicit positive run and attempt IDs required")
    shard = {}
    seen_job_ids = set()
    for j in jobs["jobs"]:
        name = j.get("name")
        if name not in SHARDS:
            continue
        jid = j.get("id")
        if (j.get("run_id") != rid or j.get("run_attempt") != attempt
                or name in shard or type(jid) is not int or jid <= 0 or jid in seen_job_ids):
            raise ValueError("duplicate or foreign shard job/attempt")
        seen_job_ids.add(jid)
        shard[name] = (
            j.get("status") == "completed" and j.get("conclusion") == "success"
            and sum(step.get("name") == "multimodel"
                    and step.get("status") == "completed"
                    and step.get("conclusion") == "success"
                    for step in j.get("steps", [])) == 1
        )
    host = manifest["models"].get("mm", {})
    valid, bad, seen = set(), set(), set()
    if host.get("run") == cycle:
        for i in manifest["items"]:
            if i.get("m") != "mm" or type(i.get("s")) is not int:
                continue
            key = i.get("r"), i.get("p"), i["s"]
            if key not in CORE:
                continue
            want = (start + timedelta(hours=i["s"])).strftime("%Y%m%d%H")
            if key in seen or i.get("v") != want or not rain_and_temperature_sources(i.get("w")):
                bad.add(key)
            else:
                valid.add(key)
            seen.add(key)
    valid -= bad
    shard_ok = all(shard.get(name) is True for name in SHARDS)
    catalog_ok = host.get("run") == cycle and valid == CORE
    return {"cycle_utc": cycle, "workflow_run_id": rid, "workflow_attempt": attempt,
            "shards_success": {name: shard.get(name, False) for name in sorted(SHARDS)},
            "catalog_cycle": host.get("run"), "core_required": len(CORE), "core_verified": len(valid),
            "missing_core_frames": sorted(CORE-valid), "invalid_or_duplicate_core_frames": sorted(bad),
            "catalog_pass": catalog_ok, "shards_pass": shard_ok,
            "core_reconcile_pass": catalog_ok and shard_ok,
            "host_end_authorized": False}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cycle", required=True)
    for name in ("manifest", "run", "jobs"):
        p.add_argument("--"+name, type=Path, required=True)
    a = p.parse_args()
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))
    report = reconcile(a.cycle, read(a.manifest), read(a.run), read(a.jobs))
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["core_reconcile_pass"] else 1)
