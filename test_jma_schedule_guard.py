"""Tests for exact JMA staging eligibility; no network or host credentials."""
from datetime import timedelta
import unittest
from jma_schedule_guard import decide, stamp, REQUIRED

EARLY = stamp("2026-12-08T00:00Z")
MID = stamp("2026-12-08T06:00Z")
END = stamp("2026-12-08T14:00Z")
LIVE = {"models": {"jmag": {"run": "2026120800"}}}
def meta(init, horizon, ready=True):
    fmt = lambda t: t.strftime("%Y-%m-%dT%H:%MZ")
    return {"reference_time": fmt(init), "completed": ready,
            "valid_times": [fmt(init+timedelta(hours=h)) for h in range(0,horizon+1,6)],
            "variables": sorted(REQUIRED)}

class ScheduleTests(unittest.TestCase):
    def test_no_relaunch_current(self):
        self.assertEqual(decide(meta(EARLY,264),LIVE,END)["state"],"no_new_cycle")
    def test_no_rollback(self):
        old = EARLY-timedelta(hours=12)
        self.assertEqual(decide(meta(old,264),LIVE,END)["state"],"no_new_cycle")
    def test_incomplete_short(self):
        self.assertEqual(decide(meta(MID,60,False),LIVE,END)["state"],"source_in_progress")
    def test_exact_short_only(self):
        r=decide(meta(MID,132),LIVE,END)
        self.assertEqual((r["state"],r["source_run"],r["required_hours"][-1]),("stage_exact_cycle","2026120806",132))
        self.assertFalse(r["may_publish"])
    def test_exact_long_only(self):
        r=decide(meta(EARLY+timedelta(hours=12),264),LIVE,END)
        self.assertEqual((r["state"],len(r["required_hours"])),("stage_exact_cycle",45))
    def test_wrong_horizon(self):
        self.assertEqual(decide(meta(MID,264),LIVE,END)["state"],"incorrect_forecast_boundaries")
    def test_duplicate_and_hole(self):
        m=meta(MID,132)
        m["valid_times"][2]=m["valid_times"][1]
        r=decide(m,LIVE,END)
        self.assertEqual((r["state"],r["missing_hours"]),("incorrect_forecast_boundaries",[12]))
    def test_required_variable(self):
        m=meta(MID,132)
        m["variables"].remove("temperature_2m")
        self.assertEqual(decide(m,LIVE,END)["missing"],["temperature_2m"])
    def test_future_source(self):
        with self.assertRaises(ValueError):
            decide(meta(MID+timedelta(hours=12),132),LIVE,END)
    def test_stale(self):
        self.assertEqual(decide(meta(MID,132),LIVE,END+timedelta(hours=36))["state"],"source_stale")
    def test_non_utc(self):
        m=meta(MID,132)
        m["reference_time"]="2026-12-08T09:30:00+03:30"
        with self.assertRaises(ValueError):
            decide(m,LIVE,END)

if __name__ == "__main__":
    unittest.main()
