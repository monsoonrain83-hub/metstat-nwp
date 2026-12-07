import base64
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import runpy
from unittest.mock import MagicMock, patch
import sys
from tempfile import TemporaryDirectory
import unittest
from PIL import Image
from sfc_stage import KINDS, read_inputs, require_offline, verify_bundle


def write(p, obj):
    b = json.dumps(obj).encode()
    p.write_bytes(b)
    return b


class ReleaseGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        for k in ('inputs','packs','images'):
            setattr(cls,k,cls.root/k); (cls.root/k).mkdir()
        cls.idx = {'ver':1,'v':{'valid':[1]},'issued':'2026-12-07T00:00:00Z','fc':{'start':[2026,12],'z':{'valid':[1]}}}
        cls.raw_a = write(cls.inputs/'sfc_idx.json',cls.idx)
        cls.raw_b = write(cls.inputs/'era5_iran.json',{'v':1,'pts':[1],'pr':'x','t2':'y'})
        for par in ('prcp','tmean'):
            write(cls.packs/f'sfc_result_{par}.json',{'par':par,'issued':'2026-12-07T00:00:00.000Z','T':[{'t':t} for t in range(5)]})
        cls.gallery = {'version':1,'source_sha256':hashlib.sha256(cls.raw_a+cls.raw_b).hexdigest(),'issued':cls.idx['issued'],'run':[2026,12],'products':{}}
        i=0
        for lang in ('fa','en'):
            ps=cls.gallery['products'][lang]={}
            for par in ('prcp','tmean'):
                ps[par]=[]
                for t in range(5):
                    keys={}
                    for kind in sorted(KINDS):
                        i+=1
                        im=Image.new('RGB',(1000,1000),(i%256,i//256,170))
                        raw=BytesIO();im.save(raw,'PNG',compress_level=1)
                        body=json.dumps({'png':'data:image/png;base64,'+base64.b64encode(raw.getvalue()).decode()}).encode()
                        name='g_'+hashlib.sha256(body).hexdigest()[:32]
                        (cls.images/(name+'.json')).write_bytes(body)
                        keys[kind]=name
                    ps[par].append({'t':t,'maps':keys})
        cls.pointer=cls.images/'gallery_latest.json'
        cls.baseline=write(cls.pointer,cls.gallery)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def tearDown(self):
        self.pointer.write_bytes(self.baseline)
        (self.inputs/'sfc_idx.json').write_bytes(self.raw_a)
        p=self.packs/'sfc_result_tmean.json'
        data=json.loads(p.read_bytes());data['issued']='2026-12-07T00:00:00.000Z';write(p,data)

    def verify(self,cycle=(2026,12),max_bytes=1_000_000_000):
        return verify_bundle(self.inputs,self.packs,self.images,expected_cycle=cycle,max_bytes=max_bytes)

    def test_complete_260_passes_without_writing(self):
        self.assertEqual(self.verify()['maps'],260)
        self.assertEqual(self.pointer.read_bytes(),self.baseline)

    def test_old_and_mock_cycles_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'Wrong seasonal'):
            self.verify((2026,11))
        z=deepcopy(self.idx);z['fc']['mock']=True;write(self.inputs/'sfc_idx.json',z)
        with self.assertRaisesRegex(ValueError,'real seasonal'):
            read_inputs(self.inputs)

    def test_wrong_pair_and_mixed_issue_are_rejected(self):
        g=deepcopy(self.gallery);g['source_sha256']='0'*64;write(self.pointer,g)
        with self.assertRaisesRegex(ValueError,'does not match'):
            self.verify()
        self.pointer.write_bytes(self.baseline)
        p=self.packs/'sfc_result_tmean.json'
        data=json.loads(p.read_bytes());data['issued']='2026-11-07T00:00:00Z';write(p,data)
        with self.assertRaisesRegex(ValueError,'different issue'):
            self.verify()

    def test_missing_and_duplicate_maps_are_rejected(self):
        g=deepcopy(self.gallery)
        del g['products']['fa']['prcp'][0]['maps']['skill']
        write(self.pointer,g)
        with self.assertRaisesRegex(ValueError,'Missing or duplicate'):
            self.verify()
        g=deepcopy(self.gallery);r=g['products']['fa']['prcp'][0]['maps'];r['skill']=r['c'];write(self.pointer,g)
        with self.assertRaisesRegex(ValueError,'Missing or duplicate'):
            self.verify()

    def test_corrupt_bytes_and_low_capacity_are_rejected(self):
        p=self.images/(self.gallery['products']['fa']['prcp'][0]['maps']['c']+'.json')
        original=p.read_bytes();p.write_bytes(original+b'\n')
        try:
            with self.assertRaisesRegex(ValueError,'hash does not match'):
                self.verify()
        finally:
            p.write_bytes(original)
        with self.assertRaisesRegex(ValueError,'capacity budget'):
            self.verify(max_bytes=10000)

    def test_stage_with_live_upload_host_rejected_early(self):
        for stage,host in [(str(self.inputs),'https://example.invalid'),('','')]:
            if stage:
                with self.assertRaisesRegex(ValueError,'cannot upload'):
                    require_offline(stage,host)
            else:
                require_offline(stage,host)
        r=subprocess.run([sys.executable,'sfc_precompute.py','--stage-dir',str(self.inputs),'--host','https://example.invalid'],capture_output=True,text=True)
        self.assertNotEqual(r.returncode,0)
        self.assertIn('cannot upload',r.stderr)

    def test_numeric_precompute_uses_only_pinned_inputs_and_requires_both_outputs(self):
        saved=Path('sfc_precompute.py')
        p=MagicMock()
        ctx=MagicMock()
        ctx.__enter__.return_value=p
        browser=p.chromium.launch.return_value
        seen=[]
        want={'sfc_idx.json':self.raw_a,'era5_iran.json':self.raw_b}
        def attach_route(pattern, callback):
            name=next((k for k in want if k in pattern),None)
            if name:
                route=MagicMock()
                callback(route)
                route.fulfill.assert_called_once_with(body=want[name],content_type='application/json')
                seen.append(name)
        for valid_second in (True,False):
            seen.clear()
            page=MagicMock()
            page.route.side_effect=attach_route
            page.evaluate.side_effect=['{"valid":"'+'x'*1200+'"}', '{"valid":"'+'y'*1200+'"}' if valid_second else 'ERR:fixture']
            browser.new_page.return_value=page
            with TemporaryDirectory() as out, patch('playwright.sync_api.sync_playwright', return_value=ctx):
                with patch.object(sys,'argv',[str(saved),'--stage-dir',str(self.inputs),'--host','','--key','','--out',out]):
                    with self.assertRaises(SystemExit) as err:
                        runpy.run_path(str(saved),run_name='__main__')
                self.assertEqual(err.exception.code,0 if valid_second else 1)
                self.assertEqual(seen,['sfc_idx.json','era5_iran.json']*2)
                self.assertEqual(set(x.name for x in Path(out).glob('*.json')),
                    {'sfc_result_prcp.json','sfc_result_tmean.json'} if valid_second else {'sfc_result_prcp.json'})
