from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch

from new_world_preflight import parse_schedule, noaa_interval_range, noaa_fetch_interval, audit

RUN = datetime(2026, 12, 7, 6, tzinfo=timezone.utc)

def metadata(end, run=RUN):
    return {'completed': True, 'reference_time': run.isoformat(),
            'valid_times': [(run+timedelta(hours=h)).isoformat() for h in range(6,end+1,6)],
            'variables': {'precipitation': {}}}

class NewWorldCycleTests(unittest.TestCase):
    def test_exact_model_horizons(self):
        for model,last in [('aigfsw',384),('arpegew',102),('jmag',132)]:
            with self.subTest(model=model):
                self.assertEqual(parse_schedule(model, metadata(last), RUN)[:2], (RUN,last))
        long_run=RUN+timedelta(hours=6)
        self.assertEqual(parse_schedule('jmag', metadata(264,long_run), long_run)[:2], (long_run,264))
        self.assertEqual(parse_schedule('arpegew', metadata(114,long_run), long_run)[:2], (long_run,102))

    def test_fail_incomplete_duplicate_or_stale(t):
        m=metadata(132)
        bad=[dict(m,completed=False),dict(m,valid_times=m['valid_times'][:-1]),
             dict(m,valid_times=m['valid_times']+[m['valid_times'][0]]),dict(m,variables={}),
             dict(m,reference_time='2026-12-07T06:00:00+03:30')]
        for v in bad:
            with t.subTest(v=v), t.assertRaises(ValueError):
                parse_schedule('jmag',v,RUN)
        with t.assertRaisesRegex(ValueError,'not yet issued'):
            parse_schedule('jmag',m,RUN+timedelta(hours=37))
        with t.assertRaisesRegex(ValueError,'source cycle changed'):
            parse_schedule('jmag',m,RUN,RUN-timedelta(hours=6))

    def test_exact_noaa_interval_not_long_total(self):
        a='5:10:d=2026120706:APCP:surface:378-384 hour acc fcst:'
        b='6:70:d=2026120706:APCP:surface:0-16 day acc fcst:'
        self.assertEqual(noaa_interval_range(f'{a}\n{b}',RUN,384),(10,69))
        for index in (b, a, f'{a}\n{a}\n{b}'):
            with self.subTest(index=index), self.assertRaises(ValueError):
                noaa_interval_range(index,RUN,384)

    @patch('new_world_preflight.bytes_http')
    def test_first_native_interval_accepts_only_identical_duplicate_records(self, response):
        one='5:10:d=2026120706:APCP:surface:0-6 hour acc fcst:'
        two='6:31:d=2026120706:APCP:surface:0-6 hour acc fcst:'
        hdr=b'GRIB\x00\x00\x00\x02'+(21).to_bytes(8,'big')
        ranges=[(10,30),(31,46),(31,51)]
        for payload in (b'a',b'b'):
            sample=[hdr+b'a7777',hdr,hdr+payload+b'7777']
            response.side_effect = [(f'{one}\n{two}'.encode(),{})]+[
                (value,{'Content-Range':f'bytes {s}-{e}/90'})
                for value,(s,e) in zip(sample,ranges)]
            if payload==b'a':
                self.assertEqual(noaa_fetch_interval(RUN,6)[0],sample[0])
            else:
                with self.assertRaisesRegex(ValueError,'disagree'):
                    noaa_fetch_interval(RUN,6)

    @patch('new_world_preflight.producer_inventory')
    @patch('new_world_preflight.fetch_metadata')
    def test_reject_midflight_metadata_rollover(self, get, producer):
        get.side_effect = [metadata(132), metadata(264, RUN+timedelta(hours=6))]
        producer.return_value = {'independent_evidence': True}
        with self.assertRaisesRegex(ValueError, 'changed during audit'):
            audit('jmag',RUN)

    @patch('new_world_preflight.producer_inventory')
    @patch('new_world_preflight.fetch_metadata')
    def test_read_only_receipt_never_an_approval(self, get, producer):
        get.return_value=metadata(384)
        producer.return_value={'grid': (1440,721)}
        receipt=audit('aigfsw',RUN,RUN)
        self.assertFalse(receipt['published'])
        self.assertFalse(receipt['release_authorized'])
        self.assertEqual(receipt['configured_end'],384)
        self.assertEqual(len(receipt['metadata_sha256']),64)
