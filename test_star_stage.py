from datetime import datetime,timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
from stage_noaa_star_review import pick_files, stage

NOW=datetime(2026,12,13,10,25,tzinfo=timezone.utc)
A='RRQPE-INST-GLB_v1r1_blend_s202612130740000_e202612130749599_c202612130752396.nc'
B='RRQPE-INST-GLB_v1r1_blend_s202612130750000_e202612130759599_c202612130802488.nc'
NEW=A.replace('0752396','0753000')
def page(*names):
    return ''.join(f'<a href="{n}">download</a>' for n in names)

class Stage(TestCase):
    def test_bounded_select_prefers_latest_revision_and_real_observation(self):
        too_old=A.replace('20261213','20261212')
        future=B.replace('20261213','20261214')
        self.assertEqual(pick_files(page(future,too_old,A,NEW,B,B.replace('INST','001HR')),NOW),
                         [NEW,B])
        self.assertEqual(pick_files(page(B,A,NEW),NOW,limit=1),[B])

    def test_external_links_and_subpaths_not_used(self):
        self.assertEqual(pick_files(page('https://example.invalid/'+A,'../'+B),NOW),[])

    def test_transport_failure_cannot_be_marked_coverage_or_make_forecast(self):
        def get(name,cap):
            if name.startswith('?'):return page(A).encode()
            raise HTTPError('https://example.invalid',404,'not found',None,None)
        with TemporaryDirectory() as tmp, patch('stage_noaa_star_review.render',
             return_value={'observations':[],'rejected':[]}) as render:
            a=stage(Path(tmp),NOW,get=get)
            self.assertFalse(a['forecast_gate']['ready'])
            self.assertEqual(len(a['rejected']),1)
            self.assertEqual(render.call_args.args[0],[])
