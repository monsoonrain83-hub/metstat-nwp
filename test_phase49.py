import unittest
from datetime import datetime,timezone,timedelta
import numpy as np
from world_core_products import Identity
from world_accumulation_stage import schedule,boundaries,accumulate
from world_iran_adapter import correct_iran
from test_world_iran_adapter import POLY
import nwp_maps as N

class Phase49Tests(unittest.TestCase):
    def setUp(self):
        self.run=datetime(2026,12,1,tzinfo=timezone.utc)
        self.i=Identity('gfs','ncep_gfs025',self.run,(1440,721,-180,-90,.25,.25))
        self.leads=[0,1,2,3,6,12,18,24]
        self.meta={'completed':True,'reference_time':self.run.isoformat(),'valid_times':[(self.run+timedelta(hours=x)).isoformat() for x in self.leads]}
    def test_evidence_fingerprint_includes_shape_and_values(self):
        from world_accumulation_stage import evidence_array_sha256, correction_version_sha256
        a=np.arange(12,dtype=np.float32).reshape(3,4)
        h=evidence_array_sha256(a)
        self.assertEqual(len(h),64)
        self.assertEqual(h,evidence_array_sha256(a.astype('>f4')))
        self.assertEqual(h,evidence_array_sha256(np.asfortranarray(a)))
        self.assertNotEqual(h,evidence_array_sha256(a.reshape(4,3)))
        b=a.copy();b[0,0]=.1
        self.assertNotEqual(h,evidence_array_sha256(b))
        self.assertEqual(len(correction_version_sha256()),64)
    def test_native_mixed_step_accumulation(self):
        self.assertEqual(schedule(self.meta,self.run),self.leads)
        self.assertEqual(boundaries(self.leads,3,12),[(3,6),(6,12)])
        a=accumulate(self.i,'precipitation',self.leads,0,24,lambda v,end:np.full(self.i.shape,1,np.float32))
        self.assertEqual(float(a[0,0]),7)
        with self.assertRaises(ValueError):boundaries(self.leads,4,24)
        with self.assertRaises(ValueError):schedule({**self.meta,'completed':False},self.run)
        with self.assertRaises(ValueError):schedule({**self.meta,'valid_times':self.meta['valid_times']+[self.meta['valid_times'][0]]},self.run)
    def test_reject_negative_or_missing(self):
        with self.assertRaises(ValueError):
            accumulate(self.i,'precipitation',self.leads,0,24,lambda v,end:np.full(self.i.shape,-1,np.float32))
        def missing(v,end):
            if end==6:raise ValueError('missing source')
            return np.ones(self.i.shape,np.float32)
        with self.assertRaises(ValueError):accumulate(self.i,'precipitation',self.leads,0,24,missing)
    def test_explicit_water_flag_and_negative_land(self):
        r=N.Region('iran');r.dem[:]=1500
        a=np.full(self.i.shape,10,np.float32)
        oro=np.full(self.i.shape,-999,np.float32)
        world,_,qa=correct_iran(self.i,'temperature_2m',a,oro,POLY,r)
        self.assertAlmostEqual(float(world[488,928]),1.75,places=4)
        self.assertTrue(qa['outside_iran_unchanged'])
        self.assertGreater(qa['water_flag_cells_in_iran'],0)
        r=N.Region('iran');r.dem[:]=1500
        oro[:]=-200
        world,_,qa=correct_iran(self.i,'temperature_2m',a,oro,POLY,r)
        self.assertAlmostEqual(float(world[488,928]),.65,places=4)
        self.assertEqual(qa['water_flag_cells_in_iran'],0)
if __name__=='__main__':unittest.main()
