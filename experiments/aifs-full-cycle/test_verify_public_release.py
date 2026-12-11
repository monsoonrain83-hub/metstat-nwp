"""Regression tests for the read-only full AIFS publication receipt."""
from datetime import timedelta
from hashlib import sha256
import unittest

from contract import cycle
from verify_public_release import BASE, Frame, expected_checks, verify_files


class PublicationReceipt(unittest.TestCase):
    def setUp(self):
        self.run = "2026120912"
        self.previous = "2026120900"
        self.valid = (cycle(self.run) + timedelta(hours=360)).strftime("%Y%m%d%H")
        self.raw = b"RIFFxxxxWEBPVP8Lfake-fixture-only"
        self.sha = sha256(self.raw).hexdigest()
        self.native = "f" * 64
        self.boundary = "d" * 64
        self.frame = Frame("p24", 360, self.valid, self.sha, self.native, self.sha)
        self.frames = {("p24", self.valid): self.frame}
        self.path = f"/assets/metstat-terrain/aifsw-{self.run}-p24-{self.valid}-{self.sha[:16]}.webp"
        self.tile = {"run":self.run,"path":self.path,"digest":self.sha,"parent":self.sha,
                     "native":self.native,"boundary":self.boundary}
        self.sidecar = {"model":"aifsw","run":self.run,"frames":{f"p24|{self.valid}":self.tile}}
        self.model = {"run": self.run, "status": "complete", "done": 1,
                      "prev":{"run": self.previous, "status": "complete", "done": 1}}
        self.row = {"m":"aifsw","r":"world","p":"p24","v":self.valid,"s":360,
                    "g":{"sha256":self.sha,"source_array_sha256":self.native}}
        self.catalog = {"models":{"aifsw":self.model}, "items":[self.row], "items_prev":[self.row.copy()]}

    def checks(self):
        return expected_checks(self.catalog, self.sidecar, self.run, self.previous, self.frames, self.boundary)

    def test_exact_active_frames_and_actual_bytes(self):
        checks = self.checks()
        self.assertEqual(len(checks), 2)
        self.assertEqual(checks[BASE + self.path], self.sha)
        verify_files(checks, lambda *_: self.raw)

    def test_old_cycle_and_label_only_are_rejected(self):
        self.model["run"] = self.previous
        with self.assertRaisesRegex(ValueError, "not active"):
            self.checks()
        self.model["run"] = self.run
        self.catalog["items"] = []
        with self.assertRaisesRegex(ValueError, "missing or unexpected active map"):
            self.checks()

    def test_previous_run_must_have_rows(self):
        self.catalog["items_prev"] = []
        with self.assertRaisesRegex(ValueError, "previous run catalogue count"):
            self.checks()

    def test_duplicate_and_unexpected_current_rows_fail(self):
        self.catalog["items"].append(self.row)
        with self.assertRaisesRegex(ValueError, "incorrect catalogue identity"):
            self.checks()

    def test_sidecar_with_wrong_parent_fails(self):
        self.tile["parent"] = "c" * 64
        with self.assertRaisesRegex(ValueError, "wrong Iran companion"):
            self.checks()

    def test_sidecar_from_wrong_cycle_fails(self):
        self.sidecar["run"] = self.previous
        with self.assertRaisesRegex(ValueError, "mismatched Iran catalogue"):
            self.checks()

    def test_supplied_sidecar_url_cannot_change(self):
        self.tile["path"] = "//other.invalid/image.webp"
        with self.assertRaisesRegex(ValueError, "wrong Iran companion"):
            self.checks()

    def test_proper_riff_header_without_expected_bytes_fails(self):
        with self.assertRaisesRegex(ValueError, "missing or changed WebP"):
            verify_files(self.checks(), lambda *_: self.raw + b"altered")


if __name__ == "__main__":
    unittest.main()
