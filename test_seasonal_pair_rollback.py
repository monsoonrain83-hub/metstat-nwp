"""Exercise committed reversal using native PHP; storage and paths are disposable."""
from base64 import b64decode
from hashlib import sha256
import concurrent.futures
import json
from pathlib import Path
import subprocess
import unittest

from seasonal_versioned_pack import INDEX, encode_manifest
import test_seasonal_pair_guard_php as base
from test_seasonal_pair_guard_php import NOW, PHP

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "tests" / "seasonal_pair_rollback_fixture.php"


@unittest.skipUnless(PHP, "Native PHP is required")
class Restore(unittest.TestCase):
    setUp = base.Guard.setUp
    post = base.Guard.post
    put = base.Guard.put
    plan = base.Guard.plan
    tag = base.Guard.tag
    install = base.Guard.install

    def install_two(self):
        files_old, old = self.install()
        files_new, new = self.plan(2, 3)
        self.put(files_new)
        result = self.post(INDEX, encode_manifest(new), match=self.tag())
        self.assertEqual(result["code"], "stored", result)
        return files_old, files_new, encode_manifest(old), encode_manifest(new)

    def restore(self, current, commit=False, after_hours=0):
        p = subprocess.run([PHP, "-n", str(FIXTURE), str(self.dir), current,
                            "commit" if commit else "dry-run",
                            str(int(NOW.timestamp()) + 3600 * after_hours)],
                           stdout=subprocess.PIPE, check=True, timeout=8)
        return json.loads(p.stdout)

    def test_no_previous_on_first_install(self):
        self.install()
        r = self.restore(self.tag()[1:-1], True)
        self.assertEqual(r["code"], "previous-pair-absent-invalid-or-expired")

    def test_dry_run_only_and_next_commit_restore_exact_bytes(self):
        a, b, old, new = self.install_two()
        digest = sha256(new).hexdigest()
        backup = self.dir.parent / f"seasonal-previous-{digest}.json"
        rec = json.loads(backup.read_bytes())
        self.assertEqual(rec["active_sha256"], digest)
        self.assertEqual(b64decode(rec["predecessor_b64"]), old)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        r = self.restore(digest)
        self.assertEqual(r["code"], "rollback-verified-dry-run")
        self.assertEqual((self.dir / INDEX).read_bytes(), new)
        self.assertFalse(list(self.dir.parent.glob("seasonal-rejected-*")))
        r = self.restore(digest, True)
        self.assertEqual(r["code"], "rolled-back")
        self.assertEqual((self.dir / INDEX).read_bytes(), old)
        for name, data in (a | b).items():
            self.assertEqual((self.dir / name).read_bytes(), data)
        # Formatting changes cannot bypass quarantine of the same content pair.
        changed_format = json.dumps(json.loads(new), indent=2).encode()
        self.assertEqual(self.post(INDEX, changed_format, match=self.tag())["code"],
                         "quarantined-generation")
        files, manifest = self.plan(3, 4)
        self.put(files)
        self.assertEqual(self.post(INDEX, encode_manifest(manifest), match=self.tag())["code"], "stored")

    def test_previous_missing_or_expired_does_not_change_site(self):
        a, _, _, new = self.install_two()
        digest = sha256(new).hexdigest()
        self.assertEqual(self.restore(digest, True, 41)["status"], 409)
        (self.dir / next(iter(a))).unlink()
        self.assertEqual(self.restore(digest, True)["status"], 409)
        self.assertEqual((self.dir / INDEX).read_bytes(), new)
        self.assertFalse(list(self.dir.parent.glob("seasonal-rejected-*")))

    def test_wrong_backup_hash_never_changes_pointer(self):
        _, _, _, new = self.install_two()
        digest = sha256(new).hexdigest()
        f = self.dir.parent / f"seasonal-previous-{digest}.json"
        rec = json.loads(f.read_bytes())
        rec["predecessor_sha256"] = "f" * 64
        f.write_text(json.dumps(rec))
        self.assertEqual(self.restore(digest, True)["status"], 409)
        self.assertEqual((self.dir / INDEX).read_bytes(), new)

    def test_missing_current_asset_does_not_prevent_safe_recovery(self):
        _, b, old, new = self.install_two()
        (self.dir / next(iter(b))).unlink()
        self.assertEqual(self.restore(sha256(new).hexdigest(), True)["code"], "rolled-back")
        self.assertEqual((self.dir / INDEX).read_bytes(), old)

    def test_live_advance_wins_against_stale_restore(self):
        _, _, _, new = self.install_two()
        digest = sha256(new).hexdigest()
        files, manifest = self.plan(3, 4)
        self.put(files)
        posted = self.post(INDEX, encode_manifest(manifest), match=self.tag())
        self.assertEqual(posted["status"], 200)
        self.assertEqual(self.restore(digest, True)["status"], 412)
        self.assertEqual((self.dir / INDEX).read_bytes(), encode_manifest(manifest))

    def test_publish_and_rollback_race_never_mix_pairs(self):
        _, _, old, new = self.install_two()
        digest = sha256(new).hexdigest()
        files, manifest = self.plan(3, 4)
        self.put(files)
        before = self.tag()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            revoke = pool.submit(self.restore, digest, True)
            update = pool.submit(self.post, INDEX, encode_manifest(manifest), before)
            self.assertEqual(sorted([revoke.result()["status"], update.result()["status"]]),
                             [200, 412])
        self.assertIn((self.dir / INDEX).read_bytes(), [old, encode_manifest(manifest)])

    def test_failed_private_snapshot_never_changes_pointer(self):
        self.install()
        current = self.tag()
        files, manifest = self.plan(2, 3)
        self.put(files)
        body = encode_manifest(manifest)
        dest = self.dir.parent / f"seasonal-previous-{sha256(body).hexdigest()}.json"
        dest.mkdir()
        self.assertEqual(self.post(INDEX, body, match=current)["code"], "predecessor-backup-failed")
        self.assertEqual(self.tag(), current)


if __name__ == "__main__":
    unittest.main()
