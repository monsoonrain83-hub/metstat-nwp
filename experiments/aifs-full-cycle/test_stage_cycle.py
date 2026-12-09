import json
import os
import unittest
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import stage_cycle as s

class StageInputTest(unittest.TestCase):
    def test_long_products_are_selected_by_valid_clock_not_lead_modulus(self):
        from render import long_window_slots
        a=s.cycle('2026120818');b=s.cycle('2026120806')
        self.assertEqual(sorted(long_window_slots(a,360,48)),list(range(60,349,24)))
        self.assertEqual(sorted(long_window_slots(a,360,120)),list(range(132,349,24)))
        self.assertEqual(sorted(long_window_slots(b,360,48)),list(range(48,361,24)))

    def test_exact_products(self):
        req=s.requests()
        self.assertEqual(len(req),61)
        self.assertEqual(sum(('tp','sfc') in q for q in req.values()),60)
        self.assertEqual(sum(('2t','sfc') in q for q in req.values()),19)
        self.assertEqual(sum(('z','pl') in q for q in req.values()),6)

    def test_terminal_is_checked_before_download(self):
        calls=[]
        def reject(cycle,lead,folder,fields):
            calls.append((lead,fields))
            raise ValueError('source not ready')
        with self.assertRaisesRegex(ValueError,'source not ready'):
            s.download('2026120818',Path('.'),reject)
        self.assertEqual(calls,[(360,[('tp','sfc')])])

    def test_refuse_backwards_or_future(self):
        now=datetime(2026,12,9,5,tzinfo=timezone.utc)
        cat={'models':{'aifsw':{'run':'2026120806'}}}
        self.assertEqual(s.validate_run('2026120818',cat,now).hour,18)
        for run in ('2026120806','2026120800','2026120912','2026120817'):
            with self.assertRaises(ValueError):s.validate_run(run,cat,now)

    @unittest.skipUnless(os.environ.get('AIFS_REAL_STAGED'), 'optional genuine staged integration verification')
    def test_exact_real_integration_bundle(self):
        work=Path(os.environ['AIFS_REAL_STAGED'])
        live=json.loads(Path(os.environ['AIFS_CATALOG']).read_bytes())
        with TemporaryDirectory() as t:
            out=Path(t)/'candidate.zip'
            r=s.assemble(work/'render',work/'z500',live,out)
            self.assertEqual(r['world_maps'],225)
            self.assertEqual(r['iran_maps'],219)
            self.assertFalse(r['publication_authorized'])
            with ZipFile(out) as z:
                manifest=json.loads(z.read('REVIEW_ONLY.json'))
                self.assertEqual(len(manifest['members']),444)
                self.assertTrue(manifest['needs_exact_current_host_approval'])
                self.assertFalse(manifest['published'])

if __name__=='__main__':unittest.main()
