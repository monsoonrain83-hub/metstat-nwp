from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
import fetch_aigfs_native as f

RUN='2026120818'
def grib(value):
    return b'GRIB\0\0\0\2'+(24).to_bytes(8,'big')+value*4+b'7777'

def reader(lines, files):
    def r(url, maximum, span=None):
        if span is None:return lines.encode()
        left,right=span
        return next(x[left-pos:right-pos+1] for pos,x in files.items() if pos<=left<pos+len(x))
    return r

class ProductionInput(unittest.TestCase):
    def test_exact_native_terminal_interval_non_cumulative(self):
        a=grib(b'A');b=grib(b'B')
        idx=f'1:0:d={RUN}:APCP:surface:378-384 hour acc fcst:\n2:24:d={RUN}:APCP:surface:0-16 day acc fcst:'
        frame,meta=f.download(RUN,384,reader(idx,{0:a,24:b}))
        self.assertEqual(a,frame);self.assertEqual(meta['interval_start'],378)
    def test_cross_cycle_fails(self):
        idx='1:0:d=2026120812:APCP:surface:378-384 hour acc fcst:'
        with self.assertRaisesRegex(ValueError,'unique exact'):f.download(RUN,384,reader(idx,{0:grib(b'A')}))
    def test_duplicates_require_identical_bytes(self):
        idx=f'1:0:d={RUN}:APCP:surface:0-6 hour acc fcst:\n2:24:d={RUN}:APCP:surface:0-6 hour acc fcst:'
        a=grib(b'A')
        f.download(RUN,6,reader(idx,{0:a,24:a}))
        with self.assertRaisesRegex(ValueError,'conflicting'):f.download(RUN,6,reader(idx,{0:a,24:grib(b'B')}))
    def test_no_receipt_from_incomplete_series(self):
        def mocked(cycle,lead):
            if lead==384:raise ValueError('not ready')
            return grib(b'A'),{'lead':lead}
        with TemporaryDirectory() as t:
            p=Path(t)/'private'
            with self.assertRaisesRegex(ValueError,'not ready'):f.stage(RUN,p,mocked,datetime(2026,12,9,4,tzinfo=timezone.utc),validate_record=lambda *args: {})
            self.assertFalse((p/'evidence.json').exists())
    def test_ready_64_has_no_publish_approval(self):
        with TemporaryDirectory() as t:
            p=Path(t)/'private'
            out=f.stage(RUN,p,lambda cycle,lead:(grib(b'A'),{'lead':lead}),datetime(2026,12,9,4,tzinfo=timezone.utc),validate_record=lambda *args: {'shape':[721,1440]})
            self.assertEqual(len(out['records']),64);self.assertFalse(out['publication_authorized'])
    def test_no_receipt_if_native_validation_fails(self):
        def corrupt(frame,run,lead):
            if lead==24:raise ValueError('bad decoded field')
            return {}
        with TemporaryDirectory() as t:
            p=Path(t)/'private'
            with self.assertRaisesRegex(ValueError,'bad decoded'):
                f.stage(RUN,p,lambda cycle,lead:(grib(b'A'),{'lead':lead}),datetime(2026,12,9,4,tzinfo=timezone.utc),validate_record=corrupt)
            self.assertFalse((p/'evidence.json').exists())

    def test_stale_or_non_operational_fail_before_network(self):
        with TemporaryDirectory() as t:
            p=Path(t)/'private'
            for run in (RUN,'2026120817'):
                with self.assertRaises(ValueError):f.stage(run,p,now=datetime(2026,12,12,4,tzinfo=timezone.utc))
            self.assertFalse(p.exists())

if __name__=='__main__':unittest.main()
