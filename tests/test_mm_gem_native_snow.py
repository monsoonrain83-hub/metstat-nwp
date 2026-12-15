import ast, tempfile, unittest
from types import SimpleNamespace
from pathlib import Path
from datetime import datetime,timedelta
import os,threading,time
import numpy as np
p=ast.parse((Path(__file__).resolve().parents[1]/'mm_maps.py').read_text())
fn=next(n for n in p.body if getattr(n,'name',None)=='verified_snow_input')
cl=next(n for n in p.body if getattr(n,'name',None)=='MMCombiner')
methods=[x for x in cl.body if getattr(x,'name',None) in ('sink','combine','load')]
ns=globals(); SC_VOTE=('sigwx',); SOURCES=('gem','gfs','ecmwf9')
exec(compile(ast.Module(body=[fn,*methods],type_ignores=[]),'extract','exec'))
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
   sink(st,'gem','me','snow24',r,v,np.array([[9.]],np.float32),{})
   self.assertFalse(st.idx)
   sink(st,'gem','me','snow24',r,v,np.array([[0.]],np.float32),{'note':good})
   cached=load(st,st.idx[('me','snow24',r,v)]['gem'])
   self.assertTrue(verified_snow_input('snow24','gem',cached))
   self.assertEqual(cached['f'].item(),0.)
 def test_outlier_stops_affecting_extrema_and_weighted(self):
  chosen={'ecmwf9':np.array([[10.]]),'gfs':np.array([[20.]]),'gem':np.array([[300.]])}
  valid={m:a for m,a in chosen.items() if verified_snow_input('snow24',m,{})}
  self.assertEqual(combine(None,'max',{},valid,'snow24').item(),20.)
  self.assertEqual(combine(None,'w',{'ecmwf9':.6,'gfs':.4},valid,'snow24').item(),14.)
