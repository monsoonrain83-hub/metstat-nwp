"""Offline integration against the retained real AIFS cycle. No network or host writes."""
import io
import json
import os
import tempfile
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from zipfile import ZipFile
from release_aifs_cycle import plan,FLAGS,HASHES,sha

@unittest.skipUnless(os.environ.get('AIFS_TEST_ARCHIVE'),'retained artifact not supplied')
class RealCycle(unittest.TestCase):
    def test_exact_review_order_and_tamper(self):
        path=Path(os.environ['AIFS_TEST_ARCHIVE'])
        evidence=b'LOCAL TEST FIXTURE ONLY; not scientific approval'
        approval={k:True for k in FLAGS}
        approval['evidence_sha256']=sha(evidence)
        rows=[]
        with ZipFile(path) as outer:
            for lead in (6,12,18,24):
                with ZipFile(io.BytesIO(outer.read(f'cycle/f{lead:03}.zip'))) as z:
                    s=json.loads(z.read('stage/manifest.json'))
                    r=json.loads(z.read('rendered/manifest.json'))
                    approval.update({k:s['source_evidence'][k] for k in HASHES})
                    run=datetime.fromisoformat(s['init_utc'])
                    approval.update(run=run.strftime('%Y%m%d%H'),domain=s['domain'])
                    valid=(run+timedelta(hours=lead)).strftime('%Y%m%d%H')
                    for p,q in r['fields'].items():
                        rows.append(dict(product=p,valid=valid,sha256=q['sha256'],
                            source_array_sha256=s['products'][p]['sha256'],
                            interval_start_hours=q['interval_start_hours'],interval_end_hours=lead,
                            units='mm',palette=q['palette'],palette_sha256='a'*64,
                            finite_fraction=q['finite_fraction'],corrected=True))
        # Deliberately reverse order; server consumes the configured order.
        approval['frames']=rows[::-1]
        rid,files=plan(path,approval,evidence)
        self.assertEqual(rid,approval['run'])
        self.assertEqual(len(files),9)
        self.assertEqual([sha(b) for _,b in files],[q['sha256'] for q in approval['frames']])
        for field,val in [('boundary_approved',False),('dem_sha256','b'*64),('run','2026120100')]:
            with self.assertRaises(ValueError):
                plan(path,{**approval,field:val},evidence)
        with self.assertRaises(ValueError):plan(path,approval,b'changed evidence')
        with self.assertRaises(ValueError):plan(path,{**approval,'frames':rows[:-1]},evidence)
        bad=[dict(r) for r in rows];bad[0]['sha256']='f'*64
        with self.assertRaises(ValueError):plan(path,{**approval,'frames':bad},evidence)
        bad=[dict(r) for r in rows];bad[1]=bad[0]
        with self.assertRaises(ValueError):plan(path,{**approval,'frames':bad},evidence)
        # Archive is not rewritten, and no approval is stored or sent.

if __name__=='__main__':unittest.main()
