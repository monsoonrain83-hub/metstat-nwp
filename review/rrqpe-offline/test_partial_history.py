import datetime as d,unittest
from unittest.mock import Mock
from rrqpe_ingest import accepted_manifest_frames,finish_publication
from rrqpe_public_verify import reusable_observations
now=d.datetime(2026,12,13,18,0,tzinfo=d.timezone.utc)
def row(t,fc=0):
    dt=now-d.timedelta(minutes=t)
    return dict(t=dt.isoformat(),file=f'{"nc" if fc else "rr"}_{dt:%Y%m%d%H%M}.png',fc=fc)
a,b,c,new,nc=[row(50),row(40),row(30),row(20),row(10,1)]
def manifest(*rows):return dict(frames=list(rows))
class HistoryTests(unittest.TestCase):
    def test_older_failure_cannot_block_newest(self):
        m=manifest(a,b,c,new,nc)
        self.assertEqual(accepted_manifest_frames(m,{a['file'],c['file'],new['file'],nc['file']},now,True),[c,new])
    def test_latest_failure_makes_no_manifest_request(self):
        p=Mock()
        with self.assertRaisesRegex(RuntimeError,'Latest RRQPE observation upload failed'):
            finish_publication(p,'https://example.invalid',{},manifest(a,b,c,new),{a['file'],b['file'],c['file']},now,True)
        p.assert_not_called()
    def test_with_contiguous_history_keep_linked_nowcast(self):
        m=manifest(a,b,c,new,nc)
        self.assertEqual(accepted_manifest_frames(m,{b['file'],c['file'],new['file'],nc['file']},now,True),[b,c,new,nc])
    def test_existing_observations_not_forecast_may_be_reused(self):
        self.assertEqual(reusable_observations([a,b,c,new,nc],[a,b,nc]),{a['file'],b['file']})
    def test_public_wrong_time_does_not_qualify_existing_file(self):
        bad=dict(a,t=b['t'])
        self.assertFalse(reusable_observations([a],[bad]))
    def test_existing_legacy_workflow_stays_strict(self):
        with self.assertRaisesRegex(RuntimeError,'observation upload incomplete'):
            accepted_manifest_frames(manifest(a,c,new),{c['file'],new['file']},now,False)
