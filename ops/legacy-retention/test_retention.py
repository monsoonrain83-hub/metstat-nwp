"""Compare the original and guarded publisher with synthetic data on loopback."""

from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
from typing import Iterator

from prepare import BEGIN, END, build_candidate

CURRENT = "2026120906"
OLD = "2026120900"
NEXT = "2026120912"
FOREIGN = "2026120800"
ORPHAN = "2026120806"
FUTURE = "2026120918"
MARKER = "iran/p24_2026121012.png"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a7XQAAAAASUVORK5CYII="
)


def write_json(path: Path, content: object) -> None:
    """Write fixture state, never a live resource."""
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(content), encoding="utf-8")


def make_state(run: str, status: str = "complete", **extra: object) -> dict:
    """Construct a publisher state with one identifiable local raster."""
    return {"run": run, "status": status, "items": {
        MARKER: {"r": "iran", "p": "p24", "s": 24, "v": "2026121012"}
    }, **extra}


class Fixture:
    """An isolated PHP document root and synthetic header."""

    def __init__(self, root: Path, binary: bytes, port: int, previous_status: str):
        self.root = root
        self.port = port
        self.data = root / "data"
        self.model = self.data / "nwp" / "gfs"
        self.key = secrets.token_hex(32)
        (root / "nwp_upload.php").write_bytes(binary)
        write_json(root / "mx_config.json", {"upload_key": self.key})
        write_json(self.model / "state.json", make_state(CURRENT, previous_status))
        for run, state in (
            (CURRENT, None), (OLD, make_state(OLD)), (FUTURE, make_state(FUTURE)),
            (ORPHAN, None), (FOREIGN, make_state(FOREIGN, publisher="separate")),
        ):
            path = self.model / run / MARKER
            path.parent.mkdir(parents=True)
            path.write_bytes(PNG)
            if state is not None:
                write_json(self.model / run / "state.json", state)
        self.other = self.data / "nwp" / "icon" / OLD / MARKER
        self.other.parent.mkdir(parents=True)
        self.other.write_bytes(PNG)
        self.catalog_initial = {"models": {"gfs": {
            "run": CURRENT, "prev": {"run": OLD}
        }}}
        write_json(self.data / "manifest.json", self.catalog_initial)

    def begin(self, run: str = NEXT, **body: object) -> tuple[int, dict]:
        """Exercise the real begin route with fixture authorization only."""
        c = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            fields = json.dumps({"model": "gfs", "run": run, **body})
            c.request("POST", "/nwp_upload.php?a=begin", fields, {
                "X-Upload-Key": self.key, "Content-Type": "application/json"
            })
            r = c.getresponse()
            return r.status, json.loads(r.read())
        finally:
            c.close()

    def get(self, path: str) -> tuple[int, bytes]:
        """Read a published fixture asset from the same local web server."""
        c = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.request("GET", path)
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def raster(self, run: str) -> tuple[int, bytes]:
        """Return exact bytes and status of one archived raster."""
        return self.get(f"/data/nwp/gfs/{run}/{MARKER}")

    def catalog(self) -> tuple[int, bytes]:
        """Fetch the same catalog a web client would receive."""
        return self.get("/data/manifest.json")


@contextmanager
def server(php: str, binary: bytes, status: str = "complete") -> Iterator[Fixture]:
    """Start a local PHP server with no credentials besides the synthetic key."""
    with TemporaryDirectory(prefix="metstat-legacy-retention-test-") as tmp:
        root = Path(tmp)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        f = Fixture(root, binary, port, status)
        proc = subprocess.Popen(
            [php, "-n", "-S", f"127.0.0.1:{port}", "-t", str(root)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=os.environ.copy(),
        )
        try:
            for _ in range(60):
                if proc.poll() is not None:
                    raise RuntimeError("PHP loopback server exited")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                raise RuntimeError("PHP loopback did not start")
            yield f
        finally:
            proc.terminate()
            proc.wait(timeout=6)


def fault(php: str, binary: bytes, expected_status: int) -> None:
    """Prove a metadata write/read failure cannot break the existing catalog."""
    with server(php, binary) as f:
        code, original = f.catalog()
        assert code == 200 and f.raster(OLD) == (200, PNG)
        # A directory at the scales file produces a deterministic storage failure
        # after archive/state handling but before the new manifest is committed.
        (f.data / "nwp" / "scales.json").mkdir()
        assert f.begin(scales={"rain": {"c": [], "e": []}}) == (500, {"error": "state read"})
        assert f.catalog() == (200, original)
        code, body = f.raster(OLD)
        assert code == expected_status
        if expected_status == 200:
            assert body == PNG
            assert all(f.raster(run) == (200, PNG) for run in (CURRENT, FOREIGN, ORPHAN, FUTURE))
            assert f.other.read_bytes() == PNG


def manifest_write_fault(php: str, binary: bytes, expected_status: int) -> None:
    """Exercise the production atomic-write error branch on a fixture."""
    with server(php, binary) as f:
        catalog = f.data / "manifest.json"
        catalog.rename(f.data / "last-public.json")
        catalog.mkdir()
        assert f.begin() == (507, {"error": "disk"})
        assert f.raster(OLD)[0] == expected_status
        assert f.raster(CURRENT) == (200, PNG)


def success(php: str, candidate: bytes) -> None:
    """Demonstrate a normal rollout and prune exactly one eligible old run."""
    with server(php, candidate) as f:
        code, body = f.begin()
        assert code == 200 and body["run"] == NEXT and body["have"] == []
        assert json.loads(f.catalog()[1])["models"]["gfs"]["prev"]["run"] == CURRENT
        assert f.raster(OLD)[0] == 404
        assert all(f.raster(run) == (200, PNG) for run in (CURRENT, FOREIGN, ORPHAN, FUTURE))
        assert f.other.read_bytes() == PNG
        exact = f.catalog()
        assert f.begin()[0] == 200
        assert f.begin(CURRENT) == (409, {"error": "older run", "run": NEXT})
        assert f.catalog() == exact and f.raster(CURRENT) == (200, PNG)
        assert f.begin(NEXT, model="jmag") == (409, {"error": "reserved world model namespace"})


def incomplete(php: str, candidate: bytes) -> None:
    """Retain an older complete archive when the predecessor is downloading."""
    with server(php, candidate, status="downloading") as f:
        assert f.begin()[0] == 200
        assert json.loads(f.catalog()[1])["models"]["gfs"]["prev"]["status"] == "downloading"
        assert f.raster(OLD) == (200, PNG) and f.raster(CURRENT) == (200, PNG)


def main() -> None:
    """Run all cases on a reviewed, externally supplied baseline."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--php", default="php")
    args = p.parse_args()
    php = shutil.which(args.php)
    if php is None:
        p.error("PHP CLI 8.x is required")
    raw = args.source.read_bytes()
    candidate = build_candidate(raw)
    assert raw[:raw.index(BEGIN)] == candidate[:candidate.index(BEGIN)]
    assert raw[raw.index(END, raw.index(BEGIN)):] == candidate[candidate.index(END, candidate.index(BEGIN)):]
    print("PASS: unrelated legacy/world/satellite PHP sections byte-identical")
    try:
        build_candidate(raw + b"\n")
    except ValueError:
        print("PASS: unknown baseline refused")
    else:
        raise AssertionError("modified baseline accepted")
    fault(php, raw, 404)
    print("PASS: baseline fault reproduced (unchanged catalog refers to a deleted raster)")
    fault(php, candidate, 200)
    print("PASS: candidate fault preserves the original catalog and every protected raster")
    manifest_write_fault(php, raw, 404)
    manifest_write_fault(php, candidate, 200)
    print("PASS: failed atomic catalog write cannot trigger archive deletion")
    success(php, candidate)
    print("PASS: normal rollover, scoped prune, duplicate, old cycle and world namespace")
    incomplete(php, candidate)
    print("PASS: incomplete predecessor does not remove earlier complete fallback")


if __name__ == "__main__":
    main()
