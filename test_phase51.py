import unittest
from datetime import datetime,timezone
import numpy as np
from stage_world_iran import align_era5_reference
from world_core_products import Identity

class TestPhase51(unittest.TestCase):
    def setUp(self):
        self.run=datetime(2026,12,1,tzinfo=timezone.utc)
        self.raw=np.broadcast_to(np.arange(1440,dtype=np.float32),(721,1440)).copy()
    def test_exact_nodes(self):
        i=Identity('jma','jma_gsm',self.run,(720,361,-180,-90,.5,.5))
        a,method=align_era5_reference(i,self.raw)
        self.assertEqual(method,'exact_nodes')
        np.testing.assert_array_equal(a,self.raw[::2,::2])
    def test_periodic_seam(self):
        i=Identity('fixture','fixture',self.run,(2880,1441,-179.9375,-90,.125,.125))
        a,method=align_era5_reference(i,self.raw)
        self.assertEqual(method,'bilinear_periodic_longitude')
        self.assertAlmostEqual(float(a[0,0]),.25)
        self.assertAlmostEqual(float(a[0,-1]),1439*.25,places=4)
    def test_latitude_linear(self):
        i=Identity('fixture','fixture',self.run,(2880,1441,-180,-90,.125,.125))
        raw=np.broadcast_to(np.arange(721,dtype=np.float32)[:,None],(721,1440))
        a,_=align_era5_reference(i,raw)
        self.assertEqual(float(a[1,0]),.5)
        self.assertEqual(float(a[-1,0]),720)
        raw=raw.copy();raw[1,1]=np.nan
        with self.assertRaises(ValueError):align_era5_reference(i,raw)
    def test_no_polar_extrapolation(self):
        i=Identity('fixture','fixture',self.run,(1440,721,-180,-90.1,.25,.25))
        with self.assertRaises(ValueError):align_era5_reference(i,self.raw)
if __name__=='__main__':unittest.main()
