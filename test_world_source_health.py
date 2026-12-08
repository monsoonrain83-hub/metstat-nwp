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

    def jma_rain_rows(self, run, end):
        return [dict(m="jmag",r="world",p=p,s=h,v=(run+timedelta(hours=h)).strftime("%Y%m%d%H"))
                for p,start in (("p6",6),("pacc",6),("p24",24)) for h in range(start,end+1,6)]

    def test_equal_counts_with_duplicates_wrong_region_and_run_do_not_pass(self):
        rows=self.jma_rain_rows(R,264)
        removed=rows.pop()
        rows.extend([rows[0],dict(removed,r="iran"),dict(removed,run="2026120718"),dict(removed,v="2026121800")])
        c=cat("jmag","2026120800",rows)
        c["models"]["jmag"]["status"]="complete"
        audit=inspect("jmag",meta(range(0,265,6)),c,NOW)
        self.assertTrue(audit["false_public_completion"])
        self.assertEqual(audit["public_precipitation"]["missing"],{"p6":[],"pacc":[],"p24":[264]})

    def test_real_coverage_long_and_short_cycles(self):
        for run,end,expected in [(R,264,129),(R-timedelta(hours=6),132,63)]:
            c=cat("jmag",run.strftime("%Y%m%d%H"),self.jma_rain_rows(run,end))
            c["models"]["jmag"]["status"]="complete"
            audit=inspect("jmag",meta(range(0,265,6)),c,NOW)
            self.assertFalse(audit["false_public_completion"])
            info=audit["public_precipitation"]
            self.assertEqual(sum(info["present"].values()),expected)
            self.assertTrue(info["complete"])

    def test_in_progress_is_not_false_completion(self):
        c=cat("jmag","2026120800")
        c["models"]["jmag"]["status"]="downloading"
        audit=inspect("jmag",meta([],False),c,NOW)
        self.assertFalse(audit["false_public_completion"])
        self.assertFalse(audit["public_precipitation"]["complete"])
