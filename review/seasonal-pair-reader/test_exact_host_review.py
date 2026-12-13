"""Use a temporary server tree and fixture credentials to exercise actual host PHP paths."""
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import shutil
import socket
import subprocess
import tempfile
from time import sleep
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener
import unittest

from seasonal_pair_http import NoRedirect, SeasonalPairHTTP
from seasonal_versioned_pack import INDEX, encode_manifest

HERE=Path(__file__).resolve().parent
SOURCE=HERE/'nwp_upload.review-only.php'
OLD=HERE.parent/'nwp_upload.live.php'
PACKS=HERE.parent/'science'
PHP=os.environ['PHP_BIN']
LIBRARY=Path(os.environ['METSTAT_SFC_HOST_LIB'])
KEY='fictional-fixture-Key-712'

class HostReview(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.doc=self.home/'public_html'
        self.online=self.doc/'online'
        self.store=self.online/'data'/'sfc'
        self.store.mkdir(parents=True)
        (self.home/'.metstat_ui_rollback_private').mkdir()
        shutil.copyfile(SOURCE,self.online/'nwp_upload.php')
        shutil.copytree(LIBRARY,self.online/'sfc_pair_lib')
        (self.online/'mx_config.json').write_text(json.dumps({'upload_key':KEY}),encoding='utf-8')
        with socket.socket() as s:
            s.bind(('127.0.0.1',0))
            self.port=s.getsockname()[1]
        log=(self.home/'php.txt').open('w',encoding='utf-8')
        self.addCleanup(log.close)
        self.p=subprocess.Popen([PHP,'-n','-S',f'127.0.0.1:{self.port}','-t',str(self.doc)],stdout=log,stderr=log)
        self.addCleanup(self.p.wait,5)
        self.addCleanup(self.p.terminate)
        for _ in range(80):
            try:
                with socket.create_connection(('127.0.0.1',self.port),timeout=.1):
                    break
            except OSError:
                sleep(.02)
        else:
            self.fail('isolated PHP failed to start')
        self.url=f'http://127.0.0.1:{self.port}'
        self.opener=build_opener(NoRedirect()).open
        def adapter(req,timeout):
            u=urlsplit(req.full_url)
            target=f'{self.url}{u.path}'+('?' + u.query if u.query else '')
            return self.opener(Request(target,data=req.data,headers=dict(req.header_items()),method=req.get_method()),timeout=timeout)
        self.client=SeasonalPairHTTP('https://fixture.test',KEY,upload_path='/online/nwp_upload.php',open_request=adapter)
    def do(self,query,body=None,headers=None):
        url=self.url+'/online/nwp_upload.php?'+urlencode(query)
        try:
            with self.opener(Request(url,data=body,headers=headers or {}),timeout=3) as res:
                return res.status,json.load(res)
        except HTTPError as err:
            with err:
                return err.code,json.load(err)
    def test_current_route_roundtrip_for_the_two_actual_packs(self):
        raws={p:(PACKS/f'corrected.{p}.json').read_bytes() for p in ('prcp','tmean')}
        runs=[]
        pair=self.client.release(raws,datetime.now(timezone.utc),verify_source=lambda m:runs.append(m['issued']))
        self.assertEqual(len(runs),2)
        self.assertEqual(self.client.read(INDEX),encode_manifest(pair))
        for p in pair['packs'].values():
            self.assertIsNotNone(self.client.read(p['name']))
        self.assertEqual(len(list(self.store.glob('*.json'))),3)
    def test_legacy_climate_writer_still_writes_legacy_path(self):
        body=b'{"expected_legacy":true}'
        self.assertEqual(self.do({'a':'sfput','name':'sfc_result_prcp.json'},body,{'X-Upload-Key':KEY})[0],200)
        self.assertEqual((self.store/'sfc_result_prcp.json').read_bytes(),body)
        self.assertEqual(self.do({'a':'sfput','name':INDEX},body,{'X-Upload-Key':KEY})[0],400)
        self.assertFalse((self.store/INDEX).exists())
    def test_old_php_does_not_advertise_new_contract(self):
        shutil.copyfile(OLD,self.online/'nwp_upload.php')
        with self.assertRaisesRegex(RuntimeError,'405'):
            self.client.require_contract()
    def test_new_route_cannot_write_without_verified_header(self):
        query={'a':'sfc_pair_v1','name':INDEX}
        for bad in ({},{'X-Upload-Key':'wrong'}):
            self.assertEqual(self.do(query,b'{"inactive":true}',bad)[0],403)
        self.assertEqual(self.do({**query,'key':KEY},b'{"inactive":true}',{'X-Upload-Key':KEY})[0],403)
        self.assertEqual(self.do(query,b'{"inactive":true}',{'X-Upload-Key':KEY})[0],428)
        self.assertFalse((self.store/INDEX).exists())
    def test_unrelated_post_only_and_ping_are_unchanged(self):
        self.assertEqual(self.do({'a':'diag'})[0],405)
        rc,x=self.do({'a':'ping'},b'',{'X-Upload-Key':KEY})
        self.assertEqual(rc,200);self.assertEqual(x['v'],'r119')

if __name__=='__main__':
    unittest.main()
