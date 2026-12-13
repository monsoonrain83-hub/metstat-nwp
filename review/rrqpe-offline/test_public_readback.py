import datetime as d, json,unittest
from pathlib import Path
from hashlib import sha256
import numpy as np
from rrqpe_public_verify import check,observation
from rrqpe_ingest import verify_latest_download, regional_coverage
BASE=Path('/tmp/metstat-watch-20261213-2130')
NOW=d.datetime(2026,12,13,18,0,tzinfo=d.timezone.utc)
manifest=json.loads((BASE/'rr').read_text())
latest=observation(manifest['frames'])
png=(BASE/'RRQPE-2026-12-13T17:40:00+00:00').read_bytes()
digest=sha256(png).hexdigest()
def get(data=manifest,body=png):
    return lambda n,cap:json.dumps(data).encode() if n=="manifest.json" else body
class VerifiedPublic(unittest.TestCase):
    def test_real_published_manifest_and_image(self):
        self.assertEqual(check(latest,digest,NOW,get()),latest[0])
    def test_old_within_50_minutes_can_falsely_pass_claude(self):
        old=json.loads(json.dumps(manifest))
        old['frames'].pop()
        self.assertLess((NOW-observation(old['frames'])[0]).total_seconds()/60,50)
        with self.assertRaisesRegex(ValueError,"this run"):
            check(latest,digest,NOW,get(old))
    def test_valid_manifest_with_missing_png_cannot_pass(self):
        with self.assertRaises(OSError): check(latest,digest,NOW,get(body=b"not an image"))
    def test_other_png_cannot_be_passed_off_as_current(self):
        with self.assertRaisesRegex(ValueError,"differs"): check(latest,"0"*64,NOW,get())
    def test_future_actual_does_not_pass(self):
        with self.assertRaisesRegex(ValueError,"live window"): check(latest,digest,latest[0]-d.timedelta(minutes=1),get())
    def test_latest_source_fetch_failed(self):
        previous=latest[0]-d.timedelta(minutes=10)
        with self.assertRaisesRegex(RuntimeError,"existing public data kept"):
            verify_latest_download([('old',previous),('published-new',latest[0])],[previous])
    def test_valid_latest_accepted(self):
        verify_latest_download([('published-new',latest[0])],[latest[0]])
    def test_no_coverage_does_not_become_dry(self):
        data=np.zeros((2500,2750),dtype=np.float32)
        self.assertTrue(regional_coverage(data))
        data[1000:1750,950:1925]=np.nan
        self.assertFalse(regional_coverage(data))
