import unittest
from datetime import datetime, timedelta,timezone
from check_star_sequence import decision

START=datetime(2026,12,13,7,20,tzinfo=timezone.utc)

def frame(m,iran=1,area=1,fc=0):
    return dict(observation=(START+timedelta(minutes=m)).isoformat(),
                iran_box_fraction=iran,valid_fraction=area,fc=fc)

class SequenceTests(unittest.TestCase):
    def test_three_ten_minute_samples_pass(self):
        out=decision([frame(20),frame(0),frame(10)],START+timedelta(minutes=28))
        self.assertTrue(out['ready'])
        self.assertEqual(len(out['slots']),3)

    def test_gapped_series_does_not_drive_motion(self):
        self.assertIn('missing ten-minute',decision([frame(0),frame(10),frame(30)],
              START+timedelta(minutes=37))['reason'])

    def test_rejected_latest_does_not_relabel_older_observation(self):
        out=decision([frame(0),frame(10),frame(20),frame(30,iran=0,area=0)],
                     START+timedelta(minutes=35))
        self.assertFalse(out['ready'])
        self.assertNotEqual(out['latest_source'],out['latest_usable'])

    def test_latest_partial_iran_refuses_forecast(self):
        self.assertFalse(decision([frame(0),frame(10),frame(20,iran=.7)],
                         START+timedelta(minutes=27))['ready'])

    def test_old_covered_frames_are_not_live_forecast(self):
        out=decision([frame(0),frame(10),frame(20)],START+timedelta(minutes=90))
        self.assertIn('older than',out['reason'])

    def test_forecast_is_not_a_valid_observation(self):
        out=decision([frame(0),frame(10),frame(20,fc=1)],START+timedelta(minutes=27))
        self.assertFalse(out['ready'])

    def test_bad_or_duplicate_time_refused(self):
        for frames in ([frame(1)],[frame(0),frame(0)]):
            with self.assertRaises(ValueError):
                decision(frames,START+timedelta(minutes=27))
   
    def test_future_is_not_a_valid_observation(self):
        self.assertIn('future',decision([frame(0),frame(10),frame(20)],
                     START+timedelta(minutes=15))['reason'])
