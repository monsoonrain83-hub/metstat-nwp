"""Exercise daily release against the stored actual data without public egress."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import base64
import json
from pathlib import Path
import tempfile
import unittest

from sfc_daily_release import (ATLAS_PREFIX, SOURCE_PATHS, INDEX_PATH,
                               capture, run_daily, transport_overrides)
from seasonal_versioned_pack import ChangeDetected, INDEX, advance_pair

ROOT=Path(__file__).resolve().parents[1]
ACTUAL=ROOT/'production-inputs'
BUNDLE=ROOT/'reader'/'paired-candidate-review-only.js'
PREVIEW=ROOT/'ship'/'index.html'
T0=datetime(2026,12,13,5,54,tzinfo=timezone.utc)
SITE='https://fixture.test'
PAIRS=('prcp','tmean')
FILES={p:(ROOT/'science'/f'corrected.{p}.json').read_bytes() for p in PAIRS}
CODE=BUNDLE.read_bytes()
RENDER=sha256(CODE).hexdigest()
RENDERPATH=f'/assets/ms_seasonal_pair_{RENDER[:16]}.js'
ATLASURL='/assets/atlas_pack.js?v=079c38e8'
SRI='sha256-'+base64.b64encode(bytes.fromhex(RENDER)).decode()
SHELL=PREVIEW.read_text(encoding='utf-8').replace(
    '/assets/ms_seasonal_source_clock_d99b20c25c1ea422.js',RENDERPATH).replace(
    'sha256-2ZsgwlwepCIWav9W3kKd9DWwmcDIe1lsd/gLyeHv7YE=',SRI).encode()
BODIES={INDEX_PATH:SHELL,RENDERPATH:CODE,ATLASURL:(ACTUAL/'atlas_pack.js').read_bytes(),
        SOURCE_PATHS[0]:(ACTUAL/'sfc_idx.json').read_bytes(),
        SOURCE_PATHS[1]:(ACTUAL/'era5_iran.json').read_bytes(),SOURCE_PATHS[2]:(ACTUAL/'mjo.json').read_bytes()}

class Store:
    """Acts only as an isolated release sink, no network."""
    def __init__(self,on_write=lambda:None):
        self.live={}
        self.on_write=on_write
    def read(self,n):
        return self.live.get(n)
    def write(self,n,b):
        self.live[n]=b
        self.on_write()
    def switch(self,n,a,b):
        if self.live.get(n)!=a:return False
        self.live[n]=b
        return True
    def release(self,raws,now,verify_source):
        return advance_pair(raws,now,read=self.read,write_immutable=self.write,
                            compare_and_swap=self.switch,verify_source=verify_source)

class DailyRelease(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out=Path(tmp.name)/'staged'
        self.bodies=dict(BODIES)
    def read(self,name,cap):
        raw=self.bodies[name]
        self.assertLessEqual(len(raw),cap)
        return raw
    def build(self,render=lambda *a:FILES,publisher=None):
        return run_daily(origin=SITE,out=self.out,renderer_hash=RENDER,read=self.read,
                         render=render,publisher=publisher,now=lambda:T0)
    def test_production_shape_preview_not_published(self):
        receipt=self.build()
        self.assertEqual(receipt['issued'],'2026-12-08T05:11:24+00:00')
        self.assertEqual(receipt['months'],list(range(1053,1058)))
        self.assertEqual(len(receipt['inputs']),6)
        self.assertFalse(receipt['published'])
        self.assertTrue((self.out/INDEX).is_file())
    def test_unsafe_renderer_mismatch_before_render(self):
        self.bodies[RENDERPATH]+='overwrite'.encode()
        with self.assertRaises(ChangeDetected):
            self.build(render=lambda *_:self.fail('render should not run'))
        self.assertFalse(self.out.exists())
    def test_renderer_sri_affects_ready_state(self):
        self.bodies[INDEX_PATH]=SHELL.replace(SRI.encode(),b'sha256-invalid')
        with self.assertRaises(ChangeDetected):self.build()
    def test_mock_climate_seed_is_rejected(self):
        x=json.loads(self.bodies[SOURCE_PATHS[0]]);x['fc']['mock']=True
        self.bodies[SOURCE_PATHS[0]]=json.dumps(x).encode()
        with self.assertRaisesRegex(ValueError,'Missing real'):self.build()
    def test_one_asset_changing_during_calc_stops_stage(self):
        def drift(*_):
            self.bodies[ATLASURL]+=b' '
            return FILES
        with self.assertRaisesRegex(ChangeDetected,'inputs changed'):self.build(render=drift)
        self.assertFalse(self.out.exists())
    def test_same_issue_changed_input_during_upload_does_not_replace_old(self):
        st=Store()
        st.release(FILES,T0,lambda _:None)
        old=st.read(INDEX)
        # Different output bytes, but the same issued timestamp. Independent
        # mismatches in source hashes must still stop pointer activation.
        changed={p:raw+b' ' for p,raw in FILES.items()}
        st.on_write=lambda:self.bodies.__setitem__(SOURCE_PATHS[2],self.bodies[SOURCE_PATHS[2]]+b' ')
        with self.assertRaisesRegex(ChangeDetected,'inputs changed'):
            self.build(render=lambda *_:changed,publisher=st)
        self.assertEqual(st.read(INDEX),old)
        self.assertFalse(json.loads((self.out/'daily_release_receipt.json').read_bytes())['published'])
    def test_real_two_packs_activate_only_in_isolated_store(self):
        store=Store()
        receipt=self.build(publisher=store)
        self.assertTrue(receipt['published'])
        self.assertEqual(store.read(INDEX),(self.out/INDEX).read_bytes())
        self.assertEqual(len(store.live),3)
    def test_reject_different_issue_in_computed_pair(self):
        x=deepcopy(json.loads(FILES['tmean']));x['issued']='2026-12-07T00:30:00Z'
        with self.assertRaises(ValueError):
            self.build(render=lambda *_:{**FILES,'tmean':json.dumps(x).encode()})
    def test_pinned_browser_route_guards_method_origin_and_traces_use(self):
        req=type('Q',(),{})()
        class Page:
            def route(self,pattern,cb):self.cb=cb
        p=Page()
        snap=capture(self.read,RENDER)
        trace=transport_overrides(p,snap,SITE)
        class R:
            request=req
            def abort(self):return 'abort'
            def fallback(self):return 'fallback'
            def fulfill(self,body,content_type):return body,content_type
        r=R()
        req.url,req.method=SITE+ATLASURL,'GET'
        self.assertEqual(p.cb(r)[0],BODIES[ATLASURL])
        self.assertEqual(trace,{ATLAS_PREFIX})
        req.method='POST';self.assertEqual(p.cb(r),'abort')
        req.url,req.method='https://foreign.test'+ATLASURL,'GET';self.assertEqual(p.cb(r),'abort')
        req.url=SITE+'/images/icons.svg';self.assertEqual(p.cb(r),'fallback')
        req.method='POST';self.assertEqual(p.cb(r),'abort')

if __name__=='__main__':
    unittest.main()
