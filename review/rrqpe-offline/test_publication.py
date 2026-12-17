import datetime as d
import unittest
from unittest.mock import Mock
from rrqpe_ingest import finish_publication, observation_guard
now=d.datetime(2026,12,13,16,tzinfo=d.timezone.utc)
def f(t,n=0):
    ts=d.datetime.fromisoformat('2026-12-13T'+t+':00+00:00')
    return dict(t=ts.isoformat(),file=f'{"nc" if n else "rr"}_{ts:%Y%m%d%H%M}.png',fc=n)
def conf(*f): return dict(frames=list(f), source='same', levels=[.1])
class Test(unittest.TestCase):
    def invoke(self, m, files=None, code=200, receipt=None):
        body=receipt if receipt is not None else dict(ok=True,n=len(m['frames']))
        res=Mock(status_code=code)
        if isinstance(body, Exception): res.json.side_effect=body
        else: res.json.return_value=body
        p=Mock(return_value=res)
        keys={x['file'] for x in m['frames']} if files is None else set(files)
        return p, lambda: finish_publication(p,'https://example.invalid/nwp_upload.php',{'key':'dummy'},m,keys,now)
    def test_observed_live_failure_do_not_replace(self):
        p,run=self.invoke(conf(f('13:40'),f('14:40',1)))
        with self.assertRaisesRegex(RuntimeError,'outside live window'): run()
        p.assert_not_called()
    def test_future_forecast_cannot_refresh_observation(self):
        with self.assertRaisesRegex(RuntimeError,'at least one observation'):
            observation_guard([f('16:00',1)],now)
    def test_future_observation_rejected(self):
        with self.assertRaisesRegex(RuntimeError,'outside live window'):
            observation_guard([f('16:20')],now)
    def test_missing_latest_preserves_previous(self):
        a,b=f('15:30'),f('15:40')
        p,run=self.invoke(conf(a,b),[a['file']])
        with self.assertRaisesRegex(RuntimeError,'incomplete'): run()
        p.assert_not_called()
    def test_missing_older_observations_also_preserve_previous(self):
        a,b=f('15:30'),f('15:40')
        p,run=self.invoke(conf(a,b),[b['file']])
        with self.assertRaisesRegex(RuntimeError,'incomplete'): run()
        p.assert_not_called()
    def test_server_rejection_is_not_success(self):
        for code,receipt in ((503,{'ok':True,'n':1}),(200,{'ok':False,'n':1}),(200,{'ok':True,'n':0}),(200,ValueError('bad body'))):
            with self.subTest(code=code,receipt=receipt):
                p,run=self.invoke(conf(f('15:40')),code=code,receipt=receipt)
                with self.assertRaises(RuntimeError) as t: run()
                self.assertNotIn('dummy',str(t.exception))
    def test_uncertain_request_does_not_expose_secrets(self):
        p,run=self.invoke(conf(f('15:40')))
        p.side_effect=Exception('a private URL may contain dummy')
        with self.assertRaisesRegex(RuntimeError,'check public state') as t: run()
        self.assertNotIn('dummy',str(t.exception))
    def test_can_publish_actual_if_nowcast_missing(self):
        a,b=f('15:40'),f('15:50',1)
        p,run=self.invoke(conf(a,b),[a['file']],receipt=dict(ok=True,n=1))
        self.assertEqual(run(),1)
        self.assertEqual(p.call_args.kwargs['json'],conf(a))
    def test_valid_manifest_and_images_unchanged(self):
        m=conf(f('15:40'),f('15:50',1))
        p,run=self.invoke(m)
        self.assertEqual(run(),2)
        self.assertEqual(p.call_args.kwargs['json'],m)
