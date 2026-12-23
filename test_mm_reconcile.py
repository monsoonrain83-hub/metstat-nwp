from copy import deepcopy
from datetime import datetime, timedelta, timezone
import unittest
from mm_reconcile import CORE, SHARDS, reconcile

RUN = {"id": 9, "run_attempt": 2, "path": ".github/workflows/nwp.yml", "head_branch": "main"}
JOBS = {"jobs": [{"id": n, "name": name, "run_id": 9, "run_attempt": 2, "status": "completed",
                  "conclusion": "success", "steps": [{"name": "multimodel", "status": "completed",
                                                       "conclusion": "success"}]}
                 for n, name in enumerate(sorted(SHARDS), 1)]}
START = datetime(2026, 12, 7, tzinfo=timezone.utc)
CAT = {"models": {"mm": {"run": "2026120700"}}, "items": [
    {"m": "mm", "r": r, "p": p, "s": h, "v": (START+timedelta(hours=h)).strftime("%Y%m%d%H"),
     "w": "ecmwf9:53,gfs25:35,icon:12"}
    for r, p, h in sorted(CORE)]}


class TestReconcile(unittest.TestCase):
    def assertReport(self, cat=CAT, jobs=JOBS):
        return reconcile("2026120700", cat, RUN, jobs)

    def test_exact_core_pass_is_not_host_end_authority(self):
        r=self.assertReport()
        self.assertEqual(r["core_verified"],294)
        self.assertTrue(r["core_reconcile_pass"])
        self.assertFalse(r["host_end_authorized"])

    def test_missing_frame_does_not_pass_even_with_same_count(self):
        c=deepcopy(CAT); c["items"][3]=c["items"][4]
        r=self.assertReport(c)
        self.assertFalse(r["core_reconcile_pass"])
        self.assertEqual(r["core_verified"],292)

    def test_foreign_cycle_and_bad_sources(self):
        c=deepcopy(CAT); c["items"][0]["v"]="2025120800"
        c["items"][1]["w"]="ecmwf:90,gfs:0,icon:10"
        c["items"][2]["w"]="ecmwf:70,gfs:30,gfs:30"
        c["items"][3]["w"]="ecmwf:70,gem:30"
        self.assertEqual(self.assertReport(c)["core_verified"],290)
        c["models"]["mm"]["run"]="2026120712"
        self.assertEqual(self.assertReport(c)["core_verified"],0)

    def test_running_failed_or_skipped_shards_are_not_success(self):
        for status in ("in_progress","failed","skipped"):
            j=deepcopy(JOBS); j["jobs"][1]["steps"][0]["conclusion"]=status
            self.assertFalse(self.assertReport(jobs=j)["core_reconcile_pass"])
        j=deepcopy(JOBS); j["jobs"].pop()
        self.assertFalse(self.assertReport(jobs=j)["shards_pass"])

    def test_duplicate_job_and_foreign_attempt_rejected(self):
        for second in ("duplicate", "foreign_attempt"):
            j=deepcopy(JOBS)
            if second=="duplicate":
                j["jobs"][1]["id"]=j["jobs"][0]["id"]
            else:
                j["jobs"][1]["run_attempt"]=1
            with self.assertRaises(ValueError):
                self.assertReport(jobs=j)


if __name__ == "__main__":
    unittest.main()
