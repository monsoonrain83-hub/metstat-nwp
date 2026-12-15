import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np

from mm_maps import MMCombiner, verified_snow_input

good='ECCC native 24h snow water equivalent (mm) · terrain adjusted'
class Provenance(unittest.TestCase):
 def test_missing_gem_proof(self):
  for x in ({},{'note':'estimate'},{'note':np.array([good])},{'note':good+' contaminated'}):
   self.assertFalse(verified_snow_input('snow24','gem',x))
 def test_other_inputs_untouched(self):
  self.assertTrue(verified_snow_input('snow24','gfs',{}));self.assertTrue(verified_snow_input('p24','gem',{}))
 def test_official_round_trip(self):
  with tempfile.TemporaryDirectory() as d:
   st=SimpleNamespace(dir=d,idx={},first={},done=set(),lock=threading.Lock(),nm=SimpleNamespace(PARAMS={'snow24':{}}),pmm={'snow24':{}})
   r=datetime(2026,12,15);v=r+timedelta(hours=120)
   MMCombiner.sink(st,'gem','me','snow24',r,v,np.array([[9.]],np.float32),{})
   self.assertFalse(st.idx)
   MMCombiner.sink(st,'gem','me','snow24',r,v,np.array([[0.]],np.float32),{'note':good})
   cached=MMCombiner.load(st,st.idx[('me','snow24',r,v)]['gem'])
   self.assertTrue(verified_snow_input('snow24','gem',cached))
   self.assertEqual(cached['f'].item(),0.)
 def test_outlier_stops_affecting_extrema_and_weighted(self):
  chosen={'ecmwf9':np.array([[10.]]),'gfs':np.array([[20.]]),'gem':np.array([[300.]])}
  valid={m:a for m,a in chosen.items() if verified_snow_input('snow24',m,{})}
  self.assertEqual(MMCombiner.combine(None,'max',{},valid,'snow24').item(),20.)
  self.assertEqual(MMCombiner.combine(None,'w',{'ecmwf9':.6,'gfs':.4},valid,'snow24').item(),14.)
