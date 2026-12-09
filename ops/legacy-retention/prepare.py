"""Build an offline candidate and exact rollback from a reviewed PHP baseline."""

from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path


BASELINES = {
    "ffc5b46e26a67101688632122b43a4e210639cbe4b5cb286edf9050cdb0ade4f",
    "6812e5dfa33bbd1cd6ef91dded0ec78b0fe631211b6dda570692a8edaee441b3",
}
LEGACY_DELETE = b"""        foreach (glob("$MD/20*", GLOB_ONLYDIR) ?: [] as $d) { $b = basename($d); if (!ms14_run($b) || $b === $run || $b === $prev) continue; rrmdir($d); logl("\xd8\xad\xd8\xb0\xd9\x81 $model/$b"); }
"""
BEGIN = b"if ($a === 'begin') {"
END = b"if ($a === 'worldsync') {"
PUBLISHED = b"        manifest(true);\n"
GUARD = b"""        // Keep the last completed run on disk across interrupted/empty cycles.
        $previousComplete = $prev !== null && ($S['status'] ?? '') === 'complete' && $S['items'] !== [];
"""
AFTER_PUBLICATION = b"""        // Prune only once the new catalog is committed, under the same model lock.
        // Unknown, future and separately published archives are not cleanup candidates.
        if ($previousComplete && !in_array($model, NWP_DROP(), true)) {
            $archiveMax = 64 * 1048576;
            foreach (glob("$MD/20*/state.json") ?: [] as $old) {
                $dir = dirname($old); $id = basename($dir);
                if (!ms14_run($id) || $id >= $prev || is_link($dir) || is_link($old) || !is_file($old)) continue;
                $raw = @file_get_contents($old, false, null, 0, $archiveMax + 1);
                if ($raw === false || strlen($raw) > $archiveMax) continue;
                $archived = json_decode($raw, true, 128);
                unset($raw);
                $owned = is_array($archived) && ($archived['run'] ?? null) === $id
                    && is_array($archived['items'] ?? null) && !array_key_exists('publisher', $archived);
                unset($archived);
                if (!$owned) continue;
                try {
                    rrmdir($dir);
                } catch (UnexpectedValueException $e) {
                    // Publication already succeeded. Optional cleanup can wait for the next cycle.
                }
                clearstatcache(true, $dir);
                logl(is_dir($dir) ? "deferred archive cleanup $model/$id" : "pruned legacy archive $model/$id");
            }
        }
"""


def build_candidate(raw: bytes) -> bytes:
    """Change only legacy begin ordering and deletion eligibility."""
    if sha256(raw).hexdigest() not in BASELINES:
        raise ValueError("unreviewed PHP baseline; no candidate produced")
    start = raw.index(BEGIN)
    stop = raw.index(END, start)
    begin = raw[start:stop]
    if begin.count(LEGACY_DELETE) != 1 or begin.count(PUBLISHED) != 1:
        raise ValueError("unexpected publisher contract; no candidate produced")
    begin = begin.replace(LEGACY_DELETE, GUARD).replace(PUBLISHED, PUBLISHED + AFTER_PUBLICATION)
    return raw[:start] + begin + raw[stop:]


def prepare(source: Path, output: Path) -> None:
    """Write the guarded candidate and its existing byte-identical rollback."""
    raw = source.read_bytes()
    candidate = build_candidate(raw)
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    (output / "nwp_upload.php").write_bytes(candidate)
    (output / "rollback.php").write_bytes(raw)
    for label, payload in (("baseline", raw), ("candidate", candidate)):
        print(f"{label}: {sha256(payload).hexdigest()}")


def main() -> None:
    """Run locally; this command never sends requests or modifies the input."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="reviewed, separately downloaded PHP file")
    parser.add_argument("output", type=Path, help="new private output directory")
    args = parser.parse_args()
    try:
        prepare(args.source, args.output)
    except (OSError, ValueError) as err:
        parser.exit(1, f"{err}\n")


if __name__ == "__main__":
    main()
