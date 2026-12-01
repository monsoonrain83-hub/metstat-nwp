import unittest
import numpy as np
from lr_maps import decode_target_months

class TargetTests(unittest.TestCase):
    def test_relative(self):
        self.assertEqual(decode_target_months([.5,1.5,2.5],'months','standard',2026,11),[0,1,2])
    def test_absolute(self):
        self.assertEqual(decode_target_months([802.5,803.5,804.5],'months since 1960-01-01','360_day',2026,11),[0,1,2])
    def test_cf_days(self):
        self.assertEqual(decode_target_months([0,30,61],'days since 2026-11-01','standard',2026,11),[0,1,2])
    def test_reject(self):
        for values,unit in [([802.5],''),([.5,.5],'months'),([900.5],'months since 1960-01-01'),([.5],'unknown'),([-1.5],'months')]:
            with self.assertRaises(ValueError):
                decode_target_months(values,unit,'standard',2026,11)
