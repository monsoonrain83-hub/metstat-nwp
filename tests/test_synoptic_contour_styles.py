from pathlib import Path
import ast,unittest
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import synoptic_marks as sm
class Synoptic(unittest.TestCase):
 def test_scope_never_feature_height_on_pressure_or_other_layers(self):
  self.assertEqual(sm.contour_marks('z500a'),{540:sm.BLUE,579:sm.RED})
  self.assertEqual(sm.contour_marks('thk1000'),{540:sm.BLUE,579:sm.RED})
  for p in ('p24','mslpa','thk8550','z700a','sfc'):
   self.assertEqual(sm.contour_marks(p),{})
 def test_expected_values_render_at_correct_data_field_positions(self):
  x=np.linspace(0,100,201);y=np.arange(80);z=np.broadcast_to(520+x,(len(y),len(x)))
  fig,ax=plt.subplots(figsize=(5,2.6),dpi=100)
  a=sm.draw_marks(ax,x,y,z,sm.MARKS,.6)
  self.assertEqual(list(a),[540,579])
  for target in a:
   xs=np.concatenate([line[:,0] for line in a[target].allsegs[0] if len(line)])
   self.assertTrue(np.allclose(xs,target-520))
  plt.close(fig)
 def test_cannot_draw_threshold_from_anomaly_shading_or_outside_domain(self):
  fig,ax=plt.subplots();field=np.repeat(np.linspace(-40,40,20)[None,:],10,axis=0)
  self.assertEqual(sm.draw_marks(ax,np.arange(20),np.arange(10),field,sm.MARKS,0),{})
  plt.close(fig)
 def test_missing_data_mask_survives_gaussian(self):
  A=np.tile(np.linspace(530,600,30),(20,1));A[3:15,7:17]=np.nan
  r=sm.smoothed_field(A,1.5);self.assertTrue(np.all(r.mask[3:15,7:17]))
  self.assertFalse(r.mask[0,29])
 def test_integration_only_decorates_existing_numeric_contours(self):
  code=(Path(__file__).resolve().parents[1] / 'nwp_maps.py').read_text(encoding='utf-8')
  ast.parse(code)
  self.assertIn("styles_ = contour_marks(pid) if extra.get('cont') is not None else {}",code)
  self.assertIn("return ((Z - C) / 10, dict(cont=Z / 10",code)
  self.assertIn("T_ = (I(g) - (M_ - 1000.0) * 8.0) / 10.0",code)
if __name__=='__main__':unittest.main(verbosity=2)
