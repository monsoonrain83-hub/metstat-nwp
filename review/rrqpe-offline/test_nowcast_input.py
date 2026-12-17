import datetime as d
import unittest
import numpy as np
from rrqpe_ingest import nowcast_input
t=d.datetime(2026,12,13,13,0,tzinfo=d.timezone.utc)
l=lambda n:t+d.timedelta(minutes=n)
x=[np.full((4,4),i,dtype='float32') for i in (1,2,3,4)]
class Qa(unittest.TestCase):
    def test_real_published_time_sequence_and_preserved_means(self):
        out=nowcast_input(x, [l(10),l(20),l(30),l(40)])
        self.assertEqual([float(v[0,0]) for v in out],[2.,3.,4.])
    def test_missing_current_scan_is_not_assumed_ten_minutes(self):
        self.assertEqual(nowcast_input(x,[l(10),l(20),l(30),l(50)]),[])
    def test_missing_prior_scan_inside_latest_window(self):
        self.assertEqual(nowcast_input(x,[l(0),l(10),l(30),l(40)]),[])
    def test_older_missing_scan_does_not_gate_contiguous_end(self):
        self.assertEqual(len(nowcast_input(x,[l(0),l(20),l(30),l(40)])),3)
    def test_duplicate_out_of_order_and_mismatched_fail_closed(self):
        for ts in ([l(10),l(20),l(20),l(30)],[l(10),l(40),l(30),l(50)],[l(20),l(30),l(40)]):
            self.assertEqual(nowcast_input(x,ts),[])
