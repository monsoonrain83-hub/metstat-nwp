import datetime as d, json,unittest
from io import BytesIO
from PIL import Image
from hashlib import sha256
import numpy as np
from rrqpe_public_verify import check,observation
from rrqpe_ingest import verify_latest_download, regional_coverage
# Deterministic synthetic fixtures: no checkout-external files or network.
NOW=d.datetime(2026,12,13,18,0,tzinfo=d.timezone.utc)
manifest={'frames': [
    {'fc':0, 't':'2026-12-13T17:30:00+00:00','file':'rr_202612131730.png'},
    {'fc':0, 't':'2026-12-13T17:40:00+00:00','file':'rr_202612131740.png'},
]}
latest=observation(manifest['frames'])
buf=BytesIO()
Image.new('RGBA',(1100,1308),(4,82,141,225)).save(buf,format='PNG')
png=buf.getvalue()
digest=sha256(png).hexdigest()
def get(data=manifest,body=png):
    return lambda n,cap:json.dumps(data).encode() if n=="manifest.json" else body
class VerifiedPublic(unittest.TestCase):
    def test_matching_manifest_and_image(self):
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
