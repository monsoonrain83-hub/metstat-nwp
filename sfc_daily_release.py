"""Source-pinned daily build; no writes unless expressly enabled."""
from __future__ import annotations

from argparse import ArgumentParser
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import base64
import json
import os
from pathlib import Path
import re
from types import MappingProxyType
from typing import Callable, Mapping
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from uuid import uuid4

from seasonal_pair_http import NoRedirect, SeasonalPairHTTP
from seasonal_versioned_pack import ChangeDetected, PARS, build, iso
from sfc_daily_pair_review import browser_pair, stage, validate_site

INDEX_PATH = "/index.html"
LIVE_ORIGIN = "https://wtafkik.ir"
SOURCE_PATHS = (
    "/online/data/sfc/sfc_idx.json",
    "/online/data/sfc/era5_iran.json",
    "/online/data/mjo.json",
)
ATLAS_PREFIX = "/assets/atlas_pack.js"
SFC_SCHEMA = "metstat-seasonal-daily-v1"
RENDERER_PATTERN = re.compile(r"/assets/ms_seasonal_pair_[0-9a-f]{16}\.js")
HASH_PATTERN = re.compile(r"[0-9a-f]{64}")
MAX_JSON = 12 * 1024 * 1024
MAX_JS = 18 * 1024 * 1024
MAX_HTML = 3 * 1024 * 1024
Read = Callable[[str, int], bytes]
RawPacks = Mapping[str, bytes]


class Tags(HTMLParser):
    """Collect only script tags from the pinned rendered shell."""

    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[dict[str, str | None]] = []

    def handle_starttag(self, name: str, attrs: list[tuple[str, str | None]]) -> None:
        if name == "script":
            self.scripts.append(dict(attrs))


@dataclass(frozen=True)
class FrozenSource:
    """Exact historical inputs and executable bytes for one build."""

    bodies: Mapping[str, bytes]
    digests: Mapping[str, str]
    renderer_path: str
    atlas_url: str
    issue: str

    @property
    def fingerprint(self) -> str:
        """Stable length-delimited digest of sorted path/digest pairs."""
        return sha256(json.dumps(dict(self.digests), sort_keys=True,
                                 separators=(",", ":")).encode()).hexdigest()


def safe_reader(origin: str) -> Read:
    """Read bounded first-party bodies; never follow redirects or request secrets."""
    base = validate_site(origin)
    opener = build_opener(NoRedirect())

    def read(path: str, cap: int) -> bytes:
        req = Request(base + path + ("&" if "?" in path else "?") + "sfc_daily=" + uuid4().hex,
                      headers={"Cache-Control": "no-cache, no-store", "Accept-Encoding": "identity"})
        try:
            with opener.open(req, timeout=24) as res:
                raw = res.read(cap + 1)
                if res.status != 200 or not raw or len(raw) > cap:
                    raise RuntimeError(f"Forecast source response outside contract: {path.split('?')[0]}")
                return raw
        except (OSError, HTTPError):
            raise RuntimeError(f"Forecast source not readable: {path.split('?')[0]}") from None
    return read


def capture(read: Read, renderer_hash: str) -> FrozenSource:
    """Fail closed unless the configured renderer is the exact one served by the site."""
    if not HASH_PATTERN.fullmatch(renderer_hash):
        raise ValueError("Expected exact approved full renderer SHA-256")
    html = read(INDEX_PATH, MAX_HTML)
    h = html.decode("utf-8")
    scripts = Tags()
    scripts.feed(h)
    candidates = [(str(row["src"]), row.get("integrity")) for row in scripts.scripts
                  if RENDERER_PATTERN.fullmatch(str(row.get("src", "")))]
    sri = "sha256-" + base64.b64encode(bytes.fromhex(renderer_hash)).decode()
    expected_path = "/assets/ms_seasonal_pair_" + renderer_hash[:16] + ".js"
    if candidates != [(expected_path, sri)]:
        raise ChangeDetected("The approved scientific renderer is not the unique active renderer")
    atlases = re.findall(r"""clim\s*:\s*['"]/?(assets/atlas_pack\.js\?v=[a-f0-9]{6,64})['"]""", h)
    if len(atlases) != 1:
        raise ChangeDetected("The active Atlas version cannot be identified")
    atlas_url = "/" + atlases[0]
    bodies = {INDEX_PATH: html, expected_path: read(expected_path, MAX_JS),
              ATLAS_PREFIX: read(atlas_url, MAX_JS)}
    if sha256(bodies[expected_path]).hexdigest() != renderer_hash:
        raise ChangeDetected("Renderer bytes did not match their approved hash")
    bodies.update({path: read(path, MAX_JSON) for path in SOURCE_PATHS})
    raw = json.loads(bodies[SOURCE_PATHS[0]])
    fc = raw.get("fc")
    if raw.get("ver") != 1 or not raw.get("v") or not isinstance(fc, dict) or not fc.get("z") or fc.get("mock"):
        raise ValueError("Missing real seasonal climate inputs")
    issue = iso(raw["issued"]).astimezone(timezone.utc).isoformat()
    era = json.loads(bodies[SOURCE_PATHS[1]])
    mjo = json.loads(bodies[SOURCE_PATHS[2]])
    if era.get("v") != 1 or not era.get("pr") or not era.get("t2") or not era.get("pts") or not mjo.get("v"):
        raise ValueError("Incomplete ERA5 or MJO inputs")
    digests = {k: sha256(v).hexdigest() for k, v in bodies.items()}
    return FrozenSource(MappingProxyType(bodies), MappingProxyType(digests), expected_path, atlas_url, issue)


def transport_overrides(page, snapshot: FrozenSource, origin: str) -> set[str]:
    """Serve pinned inputs through the browser's normal fetch/script requests."""
    served: set[str] = set()

    def route(r):
        u = urlsplit(r.request.url)
        if f"{u.scheme}://{u.netloc}" != origin or r.request.method != "GET":
            return r.abort()
        if u.path not in snapshot.bodies:
            return r.fallback()
        served.add(u.path)
        c = "text/html" if u.path == INDEX_PATH else "application/javascript" if u.path.endswith(".js") else "application/json"
        return r.fulfill(body=snapshot.bodies[u.path], content_type=c + "; charset=utf-8")

    page.route("**/*", route)
    return served


def frozen_browser(snapshot: FrozenSource, origin: str) -> RawPacks:
    """Run both parameters inside one real browser using only the pinned inputs."""
    served: set[str] = set()
    def configure(page):
        capture_hits = transport_overrides(page, snapshot, origin)
        require_all = set(snapshot.bodies)
        def finish_verify():
            if not require_all.issubset(capture_hits):
                missed = sorted(require_all - capture_hits)
                raise ChangeDetected("Renderer did not request every pinned input: " + ", ".join(missed))
            served.update(capture_hits)
        checks.append(finish_verify)
    checks: list[Callable[[], None]] = []
    packs = browser_pair(origin, configure=configure)
    for check in checks:
        check()
    if served != set(snapshot.bodies):
        raise ChangeDetected("Renderer input coverage not proven")
    return packs


def run_daily(*, origin: str, out: Path, renderer_hash: str, read: Read,
              render: Callable[[FrozenSource, str], RawPacks] = frozen_browser,
              now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
              publisher: SeasonalPairHTTP | None = None) -> dict:
    """Build, verify, and optionally commit both files from the same source snapshot."""
    origin = validate_site(origin)
    snapshot = capture(read, renderer_hash)
    raws = render(snapshot, origin)
    now_at_build = now()
    _, result = build(raws, now_at_build)
    if iso(result["issued"]) != iso(snapshot.issue):
        raise ChangeDetected("Rendered forecasts are not from the captured input issue")

    def verify_current(_: dict) -> None:
        if capture(read, renderer_hash).digests != snapshot.digests:
            raise ChangeDetected("One or more pinned inputs changed; active index left unchanged")

    verify_current(result)
    metadata = {"protocol": SFC_SCHEMA, "origin": origin, "source_sha256": snapshot.fingerprint,
                "renderer_sha256": renderer_hash, "issued": snapshot.issue, "months": result["months"],
                "inputs": dict(snapshot.digests), "published": False}
    stage(raws, out, now=now_at_build, expected_issuance=snapshot.issue, origin=origin)
    before_publish = out / "daily_release_receipt.json"
    before_publish.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    if publisher is not None:
        new = publisher.release(raws, now(), verify_source=verify_current)
        if new != result:
            raise ChangeDetected("Publisher returned a different verified pair")
        metadata["published"] = True
        temp = out / ".daily_release_receipt.new"
        temp.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        temp.replace(before_publish)
    return metadata


def main() -> None:
    p = ArgumentParser(description=__doc__)
    p.add_argument("--origin", default=LIVE_ORIGIN)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--renderer-sha256", required=True)
    p.add_argument("--publish", action="store_true")
    args = p.parse_args()
    origin = validate_site(args.origin)
    publisher = None
    if args.publish:
        if origin != LIVE_ORIGIN or os.getenv("SFC_PAIR_PUBLISH_APPROVED") != "enabled":
            p.error("Production requires the authorized environment and exact first-party origin")
        publisher = SeasonalPairHTTP(origin, os.environ.get("SFC_PAIR_UPLOAD_KEY", ""),
                                     upload_path="/online/nwp_upload.php")
    receipt = run_daily(origin=origin, out=args.out, renderer_hash=args.renderer_sha256,
                        read=safe_reader(origin), publisher=publisher)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
