"""Read-only confirmation that an exact staged AIFS cohort is live in MetStat."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Callable
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

from contract import PUBLISH_ROWS, cycle

BASE = "https://wtafkik.ir"
CATALOG = BASE + "/online/model_catalog.php"
MODEL = "aifsw"
HEIGHT = "z500h"
BLOB_LIMIT = 4 * 1024 * 1024
CATALOG_LIMIT = 32 * 1024 * 1024
SIDECAR_LIMIT = 2 * 1024 * 1024
MAX_FRAMES = 600
HEX = re.compile(r"[a-f0-9]{64}")
PRODUCTS = frozenset({"p6", "p24", "p48", "p120", "pacc", "t2m", HEIGHT})
Reader = Callable[[str, int], bytes]


@dataclass(frozen=True)
class Frame:
    product: str
    lead: int
    valid: str
    world_sha: str
    native_sha: str
    iran_sha: str | None


def digest_ok(value: object) -> bool:
    return isinstance(value, str) and HEX.fullmatch(value) is not None


class NoRedirect(HTTPRedirectHandler):
    """A public receipt may only read the named origin and path."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_public(url: str, limit: int) -> bytes:
    """Fetch a bounded public object; there are no credentials or write operations."""
    if not url.startswith(BASE + "/"):
        raise ValueError("wrong public origin")
    query = Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "MetStat-AIFS-postflight/1.0"})
    with build_opener(NoRedirect()).open(query, timeout=15) as reply:
        if reply.status != 200 or reply.geturl() != url:
            raise ValueError("not the exact requested public URL")
        payload = reply.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("public payload too large")
    return payload


def expected_frames(bundle: Path, run: str) -> tuple[dict[tuple[str, str], Frame], str]:
    """Load the exact approved cohort identities from the local review package."""
    start = cycle(run)
    frames: dict[tuple[str, str], Frame] = {}
    with ZipFile(bundle) as archive:
        members = archive.namelist()
        if len(members) != len(set(members)):
            raise ValueError("duplicate ZIP member")
        for name in ("weather", "height"):
            member = archive.getinfo("evidence/" + name + ".json")
            if member.file_size > SIDECAR_LIMIT:
                raise ValueError("oversize evidence")
            evidence = json.loads(archive.read(member))
            if (evidence["run"], evidence["model"], evidence.get("local_review_only"),
                evidence.get("published")) != (run, MODEL, True, False):
                raise ValueError("wrong bundle cycle or review mode")
            if name == "weather":
                boundary = evidence["boundary_sha256"]
                if not digest_ok(boundary) or evidence["withheld"]:
                    raise ValueError("review is incomplete or lacks boundary proof")
            for row in evidence["frames"]:
                p, h, v = row["product"], row["lead"], row["valid"]
                if (p not in PRODUCTS or (p == HEIGHT) != (name == "height") or type(h) is not int
                    or h < 0 or h > 360 or h % 6 or v != (start + timedelta(hours=h)).strftime("%Y%m%d%H")):
                    raise ValueError("invalid expected frame identity")
                keys = (p, v)
                w, n, i = row["sha256"], row["source_array_sha256"], row.get("iran_sha256")
                if keys in frames or not digest_ok(w) or not digest_ok(n) or (p != HEIGHT and not digest_ok(i)):
                    raise ValueError("duplicate frame or missing proof")
                frames[keys] = Frame(p, h, v, w, n, i if p != HEIGHT else None)
    if not (0 < len(frames) <= MAX_FRAMES) or not PUBLISH_ROWS <= {(f.product, f.lead) for f in frames.values()}:
        raise ValueError("bundle lacks required +360 cohort")
    return frames, boundary


def expected_checks(catalog: dict, sidecar: dict, run: str, previous: str,
                    frames: dict[tuple[str, str], Frame], boundary: str) -> dict[str, str]:
    """Verify matching catalogue+companion, then return exact URLs and expected hashes."""
    if cycle(previous) >= cycle(run):
        raise ValueError("invalid predecessor")
    current = catalog["models"][MODEL]
    if current.get("run") != run:
        raise ValueError(f"target cycle is not active; site shows {current.get('run')}")
    if current.get("status") != "complete" or current.get("done") != len(frames):
        raise ValueError("active model is not the complete reviewed cohort")
    retained = current.get("prev") or {}
    if retained.get("run") != previous or retained.get("status") != "complete" or not retained.get("done", 0):
        raise ValueError("expected complete previous run is not retained")
    previous_rows = [row for row in catalog["items_prev"] if row["m"] == MODEL]
    if len(previous_rows) != retained["done"] or len({(r["r"], r["p"], r["v"]) for r in previous_rows}) != len(previous_rows):
        raise ValueError("retained previous run catalogue count mismatch")

    actual = {}
    for row in catalog["items"]:
        if row.get("m") != MODEL:
            continue
        p, v = row["p"], row["v"]
        if row.get("r") != "world" or row.get("run", run) != run or (p, v) in actual:
            raise ValueError("incorrect catalogue identity")
        actual[p, v] = row
    if actual.keys() != frames.keys():
        raise ValueError("missing or unexpected active map")
    if (sidecar.get("model"), sidecar.get("run")) != (MODEL, run):
        raise ValueError("mismatched Iran catalogue identity")
    iran = sidecar["frames"]
    if set(iran) != {f"{p}|{v}" for (p, v), f in frames.items() if f.iran_sha is not None}:
        raise ValueError("Iran catalogue does not match required frames")
    checks = {}
    for (p, v), f in frames.items():
        row = actual[p, v]
        info = row["g"]
        if row.get("s") != f.lead or (info.get("sha256"), info.get("source_array_sha256")) != (f.world_sha, f.native_sha):
            raise ValueError(f"wrong world frame metadata: {p} +{f.lead}")
        checks[f"{BASE}/online/data/nwp/{MODEL}/{run}/world/{p}_{v}.webp"] = f.world_sha
        if f.iran_sha is None:
            continue
        tile = iran[f"{p}|{v}"]
        expected_path = f"/assets/metstat-terrain/{MODEL}-{run}-{p}-{v}-{f.iran_sha[:16]}.webp"
        if (tile.get("path"), tile.get("run"), tile.get("digest"), tile.get("parent"),
            tile.get("native"), tile.get("boundary")) != (expected_path, run, f.iran_sha, f.world_sha, f.native_sha, boundary):
            raise ValueError(f"wrong Iran companion metadata: {p} +{f.lead}")
        checks[BASE + expected_path] = f.iran_sha
    return checks


def verify_files(checks: dict[str, str], reader: Reader) -> None:
    """Check every advertised byte, with bounded concurrency; do not infer from labels."""
    def check(item: tuple[str, str]) -> None:
        url, expected = item
        raw = reader(url, BLOB_LIMIT)
        if raw[:4] != b"RIFF" or raw[8:16] != b"WEBPVP8L" or sha256(raw).hexdigest() != expected:
            raise ValueError(f"missing or changed WebP: {url}")
    with ThreadPoolExecutor(max_workers=4) as pool:
        for _ in pool.map(check, checks.items()):
            pass


def verify(bundle: Path, run: str, previous: str, reader: Reader = read_public) -> dict:
    """Require exact live maps and Iran layers and preserve the prior visible run."""
    frames, boundary = expected_frames(bundle, run)
    catalog = json.loads(reader(CATALOG, CATALOG_LIMIT))
    if catalog["models"].get(MODEL, {}).get("run") != run:
        raise ValueError(f"target cycle is not active; site shows {catalog['models'].get(MODEL, {}).get('run')}")
    sidecar_url = f"{BASE}/assets/metstat-terrain/catalog/{MODEL}/{run}.json"
    sidecar = json.loads(reader(sidecar_url, SIDECAR_LIMIT))
    checks = expected_checks(catalog, sidecar, run, previous, frames, boundary)
    verify_files(checks, reader)
    # A rollout advancing while the object checks ran isn't a receipt for the active run.
    final = json.loads(reader(CATALOG, CATALOG_LIMIT))
    if expected_checks(final, sidecar, run, previous, frames, boundary) != checks:
        raise ValueError("active catalogue moved during verification")
    return {"run": run, "previous": previous, "world": len(frames), "iran": len(checks) - len(frames),
            "verified": True, "production_writes": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("run")
    parser.add_argument("previous")
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.bundle, args.run, args.previous), sort_keys=True))
    except (ValueError, KeyError, TypeError, OSError, URLError, BadZipFile) as exc:
        print(json.dumps({"run": args.run, "verified": False, "reason": str(exc)}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
