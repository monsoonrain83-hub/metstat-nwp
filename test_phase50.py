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

    def test_native_preview_is_never_publication_ready(self):
        import hashlib, json
        from render_global_stage import render_accumulations
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); src=root/'stage'; src.mkdir()
            f=src/'p6.npz'
            np.savez_compressed(f,native_mm=np.ones((361,720),np.float32))
            meta={'model':'aigfs','domain':'ncep_aigfs025',
                  'init_utc':'2026-12-01T00:00:00+00:00','lead_hours':24,
                  'grid':[720,361,-180,-90,.5,.5],'publication_ready':False,
                  'products':{'p6':{'variable':'precipitation',
                    'interval_start_hours':18,'interval_end_hours':24,
                    'native_intervals':[[18,24]],'scale':'pr_h24',
                    'sha256':hashlib.sha256(f.read_bytes()).hexdigest(),
                    'correction_applied':False,'correction_error':'FileNotFoundError'}}}
            (src/'manifest.json').write_text(json.dumps(meta))
            result=render_accumulations(src,root/'rendered')
            field=result['fields']['p6']
            self.assertEqual(field['render_variant'],'native_uncorrected_preview')
            self.assertEqual(field['file'],'p6_native_preview.webp')
            self.assertFalse(field['correction_applied'])
            self.assertFalse(field['publication_ready'])
            self.assertFalse(result['publication_ready'])
            self.assertTrue((root/'rendered'/field['file']).is_file())
            meta['products']={}
            (src/'manifest.json').write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError,'no renderable accumulation fields'):
                render_accumulations(src,root/'empty')

if __name__=='__main__':unittest.main()
