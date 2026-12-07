"""Bounded, read-only verification of MultiModel terminal public images."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

from mm_reconcile import LEADS, REGIONS, reconcile

BASE = "https://wtafkik.ir/online/data/nwp/mm"
MAX_BYTES = 5_000_000
FORMATS = {"png": "PNG", "webp": "WEBP", "jpeg": "JPEG", "jpg": "JPEG"}


def fetch(url):
    with urlopen(Request(url, headers={"Cache-Control": "no-cache"}), timeout=12) as r:
        if r.geturl() != url or r.status != 200:
            raise ValueError("unexpected URL or HTTP status")
        return r.read(MAX_BYTES + 1)


def inspect(data, ext, expected):
    from PIL import Image
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("empty or oversized image")
    digest = sha256(data).hexdigest()
    if expected and digest != expected:
        raise ValueError("manifest image hash mismatch")
    with Image.open(BytesIO(data)) as im:
        if im.format != FORMATS[ext] or not all(100 <= x <= 4096 for x in im.size):
            raise ValueError("unexpected image format or dimensions")
        im.load()
        return {"sha256": digest, "width": im.width, "height": im.height}


def audit(cycle, manifest, run, jobs, reader=fetch):
    report = reconcile(cycle, manifest, run, jobs)
    report["terminal_images"] = []
    terminal = {(r, p, max(steps)) for r in REGIONS for p, steps in LEADS.items()}
    indexing = {}
    for item in manifest["items"]:
        if item.get("m") != "mm":
            continue
        k = item.get("r"), item.get("p"), item.get("s")
        if k in terminal:
            indexing.setdefault(k, []).append(item)
    invalid = {tuple(k) for k in report["missing_core_frames"]}
    for k in sorted(terminal):
        region, param, lead = k
        checked = {"region": region, "parameter": param, "lead_hour": lead, "ok": False}
        try:
            if k in invalid or len(indexing.get(k, [])) != 1:
                raise ValueError("missing or invalid terminal catalog entry")
            item = indexing[k][0]
            ext = item.get("x", "png")
            if ext not in FORMATS or not re.fullmatch(r"[0-9]{10}", item["v"]):
                raise ValueError("invalid image path metadata")
            expected = (item.get("g") or {}).get("sha256")
            if expected is not None and not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise ValueError("invalid image checksum metadata")
            url = f"{BASE}/{cycle}/{region}/{param}_{item['v']}.{ext}"
            checked.update(inspect(reader(url), ext, expected))
            checked.update(ok=True, url=url, manifest_hash_verified=bool(expected))
        except Exception as e:
            checked["error"] = f"{type(e).__name__}: {e}"
        report["terminal_images"].append(checked)
    report["terminal_public_pass"] = all(item["ok"] for item in report["terminal_images"])
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycle", required=True)
    for n in ("manifest", "run", "jobs"):
        parser.add_argument("--" + n, type=Path, required=True)
    a = parser.parse_args()
    report = audit(a.cycle, *(json.loads(p.read_text(encoding="utf-8")) for p in (a.manifest,a.run,a.jobs)))
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["core_reconcile_pass"] and report["terminal_public_pass"] else 1)
