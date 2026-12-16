import unittest
from hashlib import sha256
from io import BytesIO
from PIL import Image
from copy import deepcopy
from test_world_contract import catalogs, now
from verify_public import verify, inspect_image, MAX_BYTES

class Readback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blobs = []
        for i in range(9):
            a=BytesIO()
            Image.new('RGB',(2880,1440),(20+i,0,0)).save(a,format='WEBP',lossless=True)
            cls.blobs.append(a.getvalue())

    def setup(self):
        a,b=catalogs()
        assets={}
        for f,blob in zip(b['models']['gfs']['frames'],self.blobs):
            f['digest']=sha256(blob).hexdigest()
            assets[f"{f['p']}_20261216{f['s']:02}.webp"]=blob
        return a,b,assets

    def test_all_nine_and_scope(self):
        a,b,files=self.setup()
        def f(url):
            self.assertTrue(url.startswith('https://wtafkik.ir/online/data/world-zoom-v1/gfs/2026121600/'))
            return files[url.rsplit('/',1)[1]]
        self.assertEqual(verify(a,b,'gfs',now,f)['verified'],9)

    def test_html_200_cannot_pass(self):
        a,b,_=self.setup()
        with self.assertRaisesRegex(ValueError,'bytes do not match'):
            verify(a,b,'gfs',now,lambda _:b'<html>not ready</html>')

    def test_corruption_cannot_pass(self):
        a,b,files=self.setup()
        with self.assertRaisesRegex(ValueError,'bytes do not match'):
            verify(a,b,'gfs',now,lambda u:files[u.rsplit('/',1)[1]][:-1])

    def test_wrong_size_even_if_digest_matches(self):
        out=BytesIO()
        Image.new('RGB',(120,50)).save(out,format='WEBP')
        blob=out.getvalue()
        with self.assertRaisesRegex(ValueError,'geometry'):
            inspect_image(blob,dict(digest=sha256(blob).hexdigest()))

    def test_byte_cap(self):
        with self.assertRaisesRegex(ValueError,'byte budget'):
            inspect_image(b'x'*(MAX_BYTES+1),{})

    def test_manifest_rejected_before_network(self):
        a,b,_=self.setup()
        b=deepcopy(b);b['region']='regional'
        with self.assertRaisesRegex(ValueError,'catalogue'):
            verify(a,b,'gfs',now,lambda u:self.fail('unexpected network lookup'))
