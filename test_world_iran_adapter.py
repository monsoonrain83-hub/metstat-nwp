import unittest
from datetime import datetime, timezone
import numpy as np
import nwp_maps as N
from world_core_products import Identity
from world_iran_adapter import correct_iran, polygon_mask

# Synthetic inland polygon, not a political boundary or operational mask.
POLY = [[[[50,30],[54,30],[54,34],[50,34],[50,30]]]]

class TestAdapter(unittest.TestCase):
    def setUp(self):
        self.i=Identity('gfs','ncep_gfs025',datetime(2026,12,1,tzinfo=timezone.utc),(1440,721,-180,-90,.25,.25))
        self.oro=np.full(self.i.shape,500,np.float32)
        self.raw=np.full(self.i.shape,10,np.float32)
        nx,ny,lo,la,dx,dy=self.i.grid
        self.mask=polygon_mask((lo+np.arange(nx)*dx)[None,:],(la+np.arange(ny)*dy)[:,None],POLY)
    def test_temperature_real_engine(self):
        r=N.Region('iran')
        r.dem[:]=1500
        world,iran,q=correct_iran(self.i,'temperature_2m',self.raw,self.oro,POLY,r)
        np.testing.assert_array_equal(world[~self.mask],self.raw[~self.mask])
        self.assertAlmostEqual(float(world[488,928]),4.5,places=4)
        self.assertTrue(q['outside_iran_unchanged'])
        self.assertFalse(q['publication_ready'])
        self.assertTrue(np.isnan(iran[~polygon_mask(r.lon,r.lat,POLY)]).all())
    def test_precip_and_snow_zero(self):
        self.raw[488,928]=0
        for variable in ('precipitation','snowfall_water_equivalent'):
            r=N.Region('iran');r.dem[:]=1500
            world,_,q=correct_iran(self.i,variable,self.raw,self.oro,POLY,r)
            self.assertEqual(float(world[488,928]),0)
            self.assertTrue(np.nanmin(world)>=0)
            self.assertFalse(q['mass_conservation_verified'])
            np.testing.assert_array_equal(world[~self.mask],self.raw[~self.mask])
    def test_polygon_does_not_change_legacy_calculation(self):
        from types import SimpleNamespace
        from scipy.ndimage import distance_transform_edt
        # Use the actual original DEM, including its NaN footprint.
        for variable in ('temperature_2m','precipitation'):
            r=N.Region('iran')
            original=r.dem.copy()
            src=SimpleNamespace(dom=self.i.domain,lo0=-180,la0=-90,dx=.25,dy=.25,i0=0,j0=0,hsurf=lambda:self.oro)
            st=SimpleNamespace(srcs={'main':src})
            engine=object.__new__(N.Engine)
            r.taper=np.clip(distance_transform_edt(np.isfinite(r.dem))/25.,0,1).astype(np.float32)
            base=r.interp(src,self.raw)
            legacy=engine.lapse(st,r,lambda:self.raw) if variable=='temperature_2m' else base*engine.precip_factor(st,r)
            world,iran,q=correct_iran(self.i,variable,self.raw,self.oro,POLY,r,allow_partial=True)
            np.testing.assert_array_equal(r.dem,original)
            support=np.isfinite(original)&polygon_mask(r.lon,r.lat,POLY)&np.isfinite(base)
            self.assertTrue(support.any())
            np.testing.assert_array_equal(iran[support],legacy[support])
            self.assertTrue(np.isnan(iran[~support]).all())
            np.testing.assert_array_equal(world[~self.mask],self.raw[~self.mask])
            self.assertTrue(q['legacy_dem_mask_preserved'])
    def test_missing_oro_rejected(self):
        self.oro[475:500,910:950]=np.nan
        with self.assertRaises(ValueError):
            correct_iran(self.i,'temperature_2m',self.raw,self.oro,POLY)
if __name__=='__main__': unittest.main()
