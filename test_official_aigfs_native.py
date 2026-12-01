import unittest
from datetime import datetime,timezone
from official_aigfs_native import url,grid_array
import numpy as np

class Tests(unittest.TestCase):
    def test_url(self):
        r=datetime(2026,12,1,12,tzinfo=timezone.utc)
        self.assertTrue(url(r,6).endswith('aigfs.20261201/12/model/atmos/grib2/aigfs.t12z.sfc.f006.grib2'))
        with self.assertRaises(ValueError):url(r,3)
    def test_grid_orientation_and_duplicate(self):
        lon,lat=np.meshgrid(np.arange(1440)*.25,np.arange(720,-1,-1)*.25-90)
        v=lat*2+lon*.1
        a=grid_array(lat.ravel(),lon.ravel(),v.ravel())
        self.assertAlmostEqual(float(a[0,0]),-162.,places=4)
        self.assertAlmostEqual(float(a[-1,720]),180.,places=4)
        lon.flat[0]=lon.flat[1]
        with self.assertRaises(ValueError):grid_array(lat.ravel(),lon.ravel(),v.ravel())
if __name__=='__main__':unittest.main()
