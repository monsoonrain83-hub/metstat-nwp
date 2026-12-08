import unittest
from datetime import datetime,timedelta,timezone
from world_source_health import inspect
R=datetime(2026,12,8,0,tzinfo=timezone.utc)
NOW=R+timedelta(hours=8)
def meta(leads,complete=True):
    return dict(completed=complete,reference_time=R.isoformat(),valid_times=[(R+timedelta(hours=h)).isoformat() for h in leads])
def cat(model,public="2026120718",items=None):
    return dict(models={model:dict(run=public)},items=items or [])
class Readiness(unittest.TestCase):
    def test_newer_source(self):
        x=inspect("arpegew",meta(range(25)),cat("arpegew"),NOW)
        self.assertEqual((x["state"],x["lag_h"]),("newer_source_metadata_than_site",6))
    def test_aigfs_missing_analysis_boundary_is_documented_exception(self):
        self.assertEqual(inspect("aigfsw",meta(range(6,25,6)),cat("aigfsw"),NOW)["state"],"newer_source_metadata_than_site")
        self.assertEqual(inspect("jmag",meta(range(6,25,6)),cat("jmag"),NOW)["state"],"source_missing_first_day_boundaries")
    def test_duplicate_validity_is_not_ready(self):
        with self.assertRaises(ValueError):
            inspect("arpegew",meta([0,6,12,18,24,24]),cat("arpegew"),NOW)
    def test_public_horizon_never_counts_wrong_run_or_date(self):
        rows=[dict(m="jmag",r="world",p="pacc",s=24,v="2026120818"),
              dict(m="jmag",r="world",p="pacc",s=48,v="2026120918",run="2026120712"),
              dict(m="jmag",r="world",p="pacc",s=72,v="2026120918")]
        self.assertEqual(inspect("jmag",meta(range(0,25,6)),cat("jmag",items=rows),NOW)["public_pacc_max_h"],24)
    def test_incomplete_source_does_not_claim_publication_lag(self):
        self.assertEqual(inspect("jmag",meta([],False),cat("jmag"),NOW)["state"],"source_cycle_not_complete")
    def test_slow_source_and_up_to_date_are_distinct(self):
        self.assertEqual(inspect("jmag",meta(range(0,25,6)),cat("jmag","2026120800"),NOW)["state"],"site_cycle_current_metadata_only")
        self.assertEqual(inspect("jmag",meta(range(0,25,6)),cat("jmag","2026120800"),R+timedelta(hours=48))["state"],"completed_source_is_stale")
