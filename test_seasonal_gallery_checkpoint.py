from pathlib import Path
import base64
import json
import struct
import tempfile
import unittest
import zlib
from seasonal_gallery_checkpoint import GalleryCheckpoint,checked_image,fingerprint,PREFIX,SIGNATURE

def fixture(pixel=b'\x80'):
    width=height=1200
    def chunk(typ,part):
        return struct.pack('>I',len(part))+typ+part+struct.pack('>I',zlib.crc32(typ+part))
    b=SIGNATURE+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,0,0,0,0))
    b+=chunk(b'IDAT',zlib.compress((b'\0'+pixel*width)*height))+chunk(b'IEND',b'')
    return PREFIX+base64.b64encode(b).decode()

class Resume(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.one=fingerprint([b'inputs-A',b'pack-A',b'renderer-A'])
        self.key=('fa','prcp',1053,'m10')
        self.ck=GalleryCheckpoint(self.root,self.one)
        self.image=fixture()

    def test_new_run_reuses_only_the_same_slot(self):
        self.ck.store(*self.key,self.image)
        fresh=GalleryCheckpoint(self.root,self.one)
        self.assertEqual(fresh.load(*self.key),self.image)
        self.assertIsNone(fresh.load('en',*self.key[1:]))
        self.assertIsNone(fresh.load(*self.key[:-1],'m1'))
        self.assertIsNone(fresh.load('fa','prcp',1054,'m10'))

    def test_changed_inputs_pack_or_renderer_need_new_render(self):
        self.ck.store(*self.key,self.image)
        arrays=[[b'input-changed',b'pack-A',b'renderer-A'],[b'inputs-A',b'pack-changed',b'renderer-A'],
                [b'inputs-A',b'pack-A',b'renderer-changed']]
        for a in arrays:self.assertIsNone(GalleryCheckpoint(self.root,fingerprint(a)).load(*self.key))
        self.assertNotEqual(fingerprint([b'abc',b'd']),fingerprint([b'ab',b'cd']))

    def test_partial_and_wrong_identity_or_png_are_not_reused(self):
        path=self.ck.path(*self.key)
        path.write_bytes(b'{"identity":')
        self.assertIsNone(self.ck.load(*self.key))
        self.ck.store(*self.key,self.image)
        data=json.loads(path.read_bytes())
        data['slot'][2]+=1
        path.write_text(json.dumps(data))
        self.assertIsNone(self.ck.load(*self.key))
        self.ck.store(*self.key,self.image)
        data=json.loads(path.read_bytes())
        data['png']=fixture(b'\x99')  # valid replacement image, wrong digest
        path.write_text(json.dumps(data))
        self.assertIsNone(self.ck.load(*self.key))

    def test_truncated_or_bad_crc_png_never_enters_checkpoint(self):
        raw=base64.b64decode(self.image[len(PREFIX):])
        for b in (raw[:-12],raw[:-1]+bytes([raw[-1]^1])):
            png=PREFIX+base64.b64encode(b).decode()
            with self.assertRaises(ValueError): self.ck.store(*self.key,png)
        self.assertIsNone(self.ck.load(*self.key))
        self.assertTrue(checked_image(self.image))

if __name__=='__main__': unittest.main()
