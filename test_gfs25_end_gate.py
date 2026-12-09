from datetime import datetime, timedelta
import io
import os
import json
from pathlib import Path
import unittest

from icon_end_gate import GFS25_HEIGHT_LEADS, GFS25_REGIONS, inspect_pacc_completion

RUN = '2026120912'

def make_doc():
    start = datetime.strptime(RUN, '%Y%m%d%H')
    return {'models':{'gfs25':{'run':RUN}},
            'items':[{'m':'gfs25','r':r,'p':'z500','s':t,
                      'v':(start+timedelta(hours=t)).strftime('%Y%m%d%H')}
                     for r in GFS25_REGIONS for t in GFS25_HEIGHT_LEADS]}

def gate(d,regions=GFS25_REGIONS):
    return inspect_pacc_completion('https://example.test/online','gfs25',RUN,regions,
                                      get=lambda req,timeout:io.BytesIO(json.dumps(d).encode()))

class Gfs25Gate(unittest.TestCase):
    def test_full(self):
        self.assertEqual(len(make_doc()['items']),340)
        self.assertTrue(gate(make_doc())[0])

    def test_late_tail_and_partial_regions(self):
        d=make_doc()
        d['items']=[i for i in d['items'] if i['r']!='me' or i['s']!=384]
        self.assertIn('me:384…384h (1 missing)',gate(d)[1])
        self.assertFalse(gate(make_doc(),('iran','fars','me'))[0])

    def test_wrong_validity_old_run_and_interior(self):
        d=make_doc()
        d['items'][0]['v']='2026120906'
        d['items'][3]['run']='2026120906'
        d['items'][9]['m']='gfs'
        self.assertIn('iran:0…27h (3 missing)',gate(d)[1])

    def test_early_complete_not_enough(self):
        d=make_doc()
        d['models']['gfs25']['status']='complete'
        d['items']=[i for i in d['items'] if i['s']<=282]
        self.assertFalse(gate(d)[0])

    @unittest.skipUnless(os.getenv('GFS25_REPLAY'), 'optional pair of local public catalog snapshots')
    def test_real_catalog_before_after(self):
        p=os.environ['GFS25_REPLAY'].split(os.pathsep)
        old,new=(json.loads(Path(f).read_bytes()) for f in p)
        self.assertFalse(gate(old)[0])
        self.assertTrue(gate(new)[0])

if __name__=='__main__':
    unittest.main()
