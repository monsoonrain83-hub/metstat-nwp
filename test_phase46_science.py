import unittest
from datetime import datetime, timezone
import numpy as np
from world_core_products import Identity, merge_iran_correction
from era5_z500_reference import expected_times

class Phase46ScienceTests(unittest.TestCase):
    def setUp(self):
        self.i = Identity('gfs','ncep_gfs025',datetime(2026,12,1,tzinfo=timezone.utc),(1440,721,-180,-90,.25,.25))
        self.native = np.full(self.i.shape, 10, np.float32)
        self.corrected = np.full(self.i.shape, 20, np.float32)
        self.mask = np.zeros(self.i.shape, bool)
        self.mask[480:485,920:925] = True

    def test_only_iran_cells_change(self):
        for variable in ('temperature_2m','precipitation','snowfall_water_equivalent'):
            out = merge_iran_correction(self.i,variable,self.native,self.corrected,self.mask)
            np.testing.assert_array_equal(out[~self.mask],self.native[~self.mask])
            self.assertTrue(np.all(out[self.mask] == 20))

    def test_no_missing_replacement_or_z500_correction(self):
        self.native[480,920] = np.nan
        out = merge_iran_correction(self.i,'temperature_2m',self.native,self.corrected,self.mask)
        self.assertTrue(np.isnan(out[480,920]))
        with self.assertRaises(ValueError):
            merge_iran_correction(self.i,'geopotential_height_500hPa',self.native,self.corrected,self.mask)
        self.mask[0,0] = True
        with self.assertRaises(ValueError):
            merge_iran_correction(self.i,'temperature_2m',self.native,self.corrected,self.mask)

    def test_reference_dates(self):
        normal = expected_times(12,1,12)
        self.assertEqual(len(normal),30)
        self.assertEqual(str(normal[0]),'1991-12-01T12:00:00')
        self.assertEqual(str(normal[-1]),'2020-12-01T12:00:00')
        self.assertEqual(len(expected_times(2,29,0)),8)

if __name__ == '__main__': unittest.main()
