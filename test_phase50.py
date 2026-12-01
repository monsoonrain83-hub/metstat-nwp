import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
import numpy as np
from world_accumulation_stage import schedule
from render_global_stage import scale_rgba,save_webp,contours
import styles
from nwp_maps import classify

class Phase50Tests(unittest.TestCase):
    def test_aigfs_initial_boundary(self):
        run=datetime(2026,12,1,tzinfo=timezone.utc)
        def meta(hours):
            return {'completed':True,'reference_time':run.isoformat(),'valid_times':[(run+timedelta(hours=h)).isoformat() for h in hours]}
        self.assertEqual(schedule(meta([6,12,18,24]),run,'ncep_aigfs025'),[0,6,12,18,24])
        with self.assertRaises(ValueError):schedule(meta([6,18,24]),run,'ncep_aigfs025')
        with self.assertRaises(ValueError):schedule(meta([6,6,12]),run,'ncep_aigfs025')
        with self.assertRaises(ValueError):schedule(meta([6,12]),run,'other')
    def test_exact_palette_and_transparent_missing(self):
        v=np.array([[0,np.nan],[10,-20]],np.float32)
        rgba=scale_rgba(v,'temp')
        self.assertEqual(tuple(rgba[1,1]),(0,0,0,0))
        idx=classify(v,styles.SC['temp']['edges'])
        self.assertEqual(tuple(rgba[0,0,:3]),styles.hex2rgb(styles.SC['temp']['colors'][idx[1,0]]))
        self.assertEqual(rgba[0,0,3],255)
        with tempfile.TemporaryDirectory() as d:
            h=save_webp(rgba,Path(d)/'test.webp')
            self.assertEqual(len(h),64)
    def test_contour_dimensions(self):
        v=np.tile(np.linspace(490,605,144,dtype=np.float32),(72,1))
        v[:3,:]=np.nan
        a=contours(v)
        self.assertEqual(a.shape,(72,144,4))
        self.assertTrue(np.all(a[-3:]==0))
        self.assertTrue(np.any(a[:,:,3]>0))

if __name__=='__main__':unittest.main()
