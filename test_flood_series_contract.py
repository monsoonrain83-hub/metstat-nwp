import unittest
from flood_series_contract import DailyQuota, hourly_mm, quota_recovery_seconds, rolling_complete

def packet(values,*,times=None,unit='mm',offset=0):
    return dict(utc_offset_seconds=offset,hourly_units={'precipitation':unit},
                hourly={'time':times or ['2026-12-14T00:00','2026-12-14T01:00','2026-12-14T02:00'], 'precipitation':values})

class SourceTest(unittest.TestCase):
    def test_rate_limits_respect_provider_wait_and_stop(self):
        for msg, wait in (("Minutely limit; try in one minute", None), ("Minutely limit","20"), ("Minutely limit","80")):
            with self.subTest(msg=msg,wait=wait):
                self.assertEqual(quota_recovery_seconds(msg,wait),max(65,int(wait or 65)))
        for msg,wait in (("Daily limit exceeded",None),("Hourly limit exceeded",None),("Minute limit","125"),("Minute limit","unknown")):
            with self.subTest(msg=msg,wait=wait), self.assertRaises(DailyQuota):
                quota_recovery_seconds(msg,wait)

    def test_none_and_true_zero(self):
        _, a=hourly_mm(packet([0,None,2.3]),3)
        self.assertEqual(a,(0,None,2.3))
        self.assertEqual(rolling_complete(a,1),(2.3,2))
        self.assertIsNone(rolling_complete(a,2))
    def test_maximum_ignores_only_incomplete_windows(self):
        self.assertEqual(rolling_complete((None,1,2,None,3,5,1),2),(8,4))
        self.assertIsNone(rolling_complete((1,2),3))
    def test_gap_duplicate_and_wrong_unit_rejected(self):
        for p in [packet([0,0,0],times=['2026-12-14T00:00','2026-12-14T01:00','2026-12-14T01:00']),
                  packet([0,0],times=['2026-12-14T00:00','2026-12-14T02:00']),
                  packet([0,0,0],unit='inch'),packet([0,0,0],offset=12600)]:
            with self.subTest(p=p),self.assertRaises(ValueError):
                hourly_mm(p,len(p['hourly']['time']))
    def test_no_data_is_preserved_for_degraded_values(self):
        _, a=hourly_mm(packet([float('nan'),-1,float('inf')]),3)
        self.assertIsNone(rolling_complete(a,1))

if __name__=='__main__':unittest.main(verbosity=2)
