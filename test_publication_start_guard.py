import unittest
from publication_start_guard import decision, instant

NOW=instant("2026-12-08T05:00:00+00:00")
class Gate(unittest.TestCase):
    def setUp(self):
        self.s=dict(model="aigfsw",cycle="2026120800",catalog_cycle="2026120406",
                not_before="2026-12-08T04:30:00+00:00",workflow="aigfs.yml",
                required=[dict(region="world",parameter="pacc",lead=384)],
                source=dict(cycle="2026120800",status="verified",url="https://example.test/index"),
                exact_cycle_dispatch_verified=True,lock_verified=True,job_inventory_verified=True)
    def result(self,k,**edits):
        self.assertEqual(decision(self.s|edits,NOW)["decision"],k)
    def test_ready(self):
        self.result("ready")
    def test_not_due(self):
        self.result("not_due",not_before="2026-12-08T05:15:00+00:00")
    def test_prior_cycle_source(self):
        self.result("waiting_for_source",source=self.s["source"]|{"cycle":"2026120718"})
    def test_catalog_is_not_image(self):
        self.result("ready",catalog_cycle="2026120800",status="complete")
    def test_live_confirmed(self):
        self.result("already_published",catalog_cycle="2026120800",
                verified_frames=[self.s["required"][0]|{"cycle":"2026120800","decoded":True}])
    def test_inventory_unknown(self):
        self.result("job_inventory_unknown",job_inventory_verified=False)
    def test_workflow_active_on_other_cycle(self):
        self.result("already_active",jobs=[dict(model="aigfsw",cycle="2026120718",workflow="aigfs.yml",state="queued")])
    def test_does_not_dispatch_stage(self):
        self.result("no_verified_run_specific_publisher",exact_cycle_dispatch_verified=False)
    def test_lock_is_required(self):
        self.result("publisher_lock_unknown",lock_verified=False)
    def test_cooldown(self):
        self.result("retry_cooldown",jobs=[dict(model="aigfsw",cycle="2026120800",state="failed",attempt_at="2026-12-08T04:56:00+00:00")])
    def test_cannot_rewind(self):
        self.result("superseded",catalog_cycle="2026120812")
    def test_retry_budget(self):
        self.result("retry_budget_exhausted",jobs=[dict(model="aigfsw",cycle="2026120800",state="failed",attempt_at=t) for t in ("2026-12-08T03:00:00+00:00","2026-12-08T04:00:00+00:00")])
