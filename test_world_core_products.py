import unittest
from datetime import datetime,timedelta,timezone
from dataclasses import replace
import numpy as np
from world_core_products import *

class Tests(unittest.TestCase):
    def setUp(self):
        self.r=datetime(2026,11,30,0,tzinfo=UTC)
        self.i=Identity('gfs','ncep_gfs025',self.r,(720,361,-180,-90,.5,.5))
        self.a=np.full(self.i.shape,2,dtype=np.float32)
        self.f=Interval(self.i,'precipitation','mm',0,3,self.a)
        self.g=replace(self.f,start=3,end=6)
    def test_exact(self):
        self.assertTrue(np.all(sum_window(self.i,'precipitation',0,6,[self.f,self.g])==4))
    def test_nan(self):
        self.a[0,0]=np.nan
        self.assertTrue(np.isnan(sum_window(self.i,'precipitation',0,6,[self.f,self.g])[0,0]))
    def test_gap(self):
        with self.assertRaises(ValueError):sum_window(self.i,'precipitation',0,6,[self.f,replace(self.g,start=4)])
    def test_overlap(self):
        with self.assertRaises(ValueError):sum_window(self.i,'precipitation',0,6,[self.f,replace(self.g,start=2)])
    def test_missing(self):
        with self.assertRaises(ValueError):sum_window(self.i,'precipitation',0,6,[self.f])
    def test_mixed_run(self):
        with self.assertRaises(ValueError):sum_window(self.i,'precipitation',0,6,[self.f,replace(self.g,identity=replace(self.i,run=self.r-timedelta(hours=6)))])
    def test_snow_not_guessed(self):
        with self.assertRaises(ValueError):sum_window(self.i,'snowfall_water_equivalent',0,6,[self.f,self.g])
    def test_wrong_unit(self):
        with self.assertRaises(ValueError):sum_window(self.i,'precipitation',0,6,[replace(self.f,unit='m'),self.g])
    def test_cumulative(self):
        after=replace(self.f,end=6,values=self.a*3)
        self.assertTrue(np.all(cumulative_difference(self.i,'precipitation',self.f,after)==4))
        with self.assertRaises(ValueError):cumulative_difference(self.i,'precipitation',self.f,replace(after,values=self.a*0))
        with self.assertRaises(ValueError):cumulative_difference(self.i,'precipitation',self.f,replace(after,identity=replace(self.i,run=self.r-timedelta(hours=6))))
    def test_schedule(self):
        p=[('p6',6,6,999,'h24'),('p48',48,24,999,'h24'),('pacc',0,6,999,'h24')]
        self.assertIn(('p48',6,54,'pr_h24'),due_windows(self.r,54,p))
        self.assertNotIn('p48',[x[0] for x in due_windows(self.r,48,p)])
        self.assertIn(('pacc',0,54,'pr_h24'),due_windows(self.r,54,p))
    def test_units(self):
        self.assertAlmostEqual(float(t2m_c(self.i,self.a*0+273.15,'K')[0,0]),0,places=3)
        self.assertAlmostEqual(float(height_dam(self.i,self.a*0+5500,'m')[0,0]),550)
        self.assertAlmostEqual(float(height_dam(self.i,self.a*0+5500*9.80665,'m2 s-2')[0,0]),550,places=3)
    def test_climatology(self):
        v=self.r+timedelta(hours=6);a,b=z500_anomaly(self.i,v,self.a*0+5600,self.a*0+5500,self.i.grid,v,(1991,2020),'ERA5')
        self.assertTrue(np.all(a==10));self.assertTrue(np.all(b==560))
        with self.assertRaises(ValueError):z500_anomaly(self.i,v,self.a*0+5600,self.a*0+5500,self.i.grid,v-timedelta(hours=6),(1991,2020),'ERA5')
    def test_regional_rejected(self):
        with self.assertRaises(ValueError):replace(self.i,grid=(720,361,0,0,.5,.5))

if __name__=='__main__':unittest.main()
