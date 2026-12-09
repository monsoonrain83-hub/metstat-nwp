"""Standard sender regression tests; no network and no credentials."""
from __future__ import annotations
from contextlib import redirect_stderr,redirect_stdout
from datetime import datetime,timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import sys

import rrqpe_ingest as sender


class ResponseStub:
    def __init__(self,status: int,body: dict) -> None:
        self.status_code=status
        self.body=body
    def json(self) -> dict:
        return self.body


class SenderTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out=Path(tmp.name)
        self.frames=[dict(file='rr_202612091710.png',t='2026-12-09T17:10:00Z',fc=0)]
        for f in self.frames: (self.out/f['file']).write_bytes(b'PNG fixture')
        (self.out/'manifest.json').write_text(json.dumps({'frames':self.frames}),encoding='utf-8')

    def test_header_is_used_for_both_requests(self) -> None:
        seen=[]
        def post(url: str, **kw) -> ResponseStub:
            self.assertEqual(url,'https://mock.invalid/nwp_upload.php')
            self.assertEqual(kw['headers'],{'X-Upload-Key':'example-fixture-key'})
            self.assertEqual(set(kw['params']),{'a'})
            self.assertFalse(kw['allow_redirects'])
            seen.append(kw['params']['a'])
            return ResponseStub(200,{'ok':True,'n':1})
        with redirect_stdout(StringIO()):
            sender.publish_frames(self.out,self.frames,'https://mock.invalid','example-fixture-key',post)
        self.assertEqual(seen,['rrput','rrend'])

    def test_redirect_is_never_followed_or_committed(self) -> None:
        seen=[]
        def redirect(_url: str,**kw) -> ResponseStub:
            self.assertFalse(kw['allow_redirects'])
            seen.append(kw['params']['a'])
            return ResponseStub(307,{})
        with self.assertRaisesRegex(RuntimeError,'incomplete'):
            sender.publish_frames(self.out,self.frames,'https://mock.invalid','example-fixture-key',redirect)
        self.assertEqual(seen,['rrput']*3)

    def test_incomplete_source_never_starts_upload(self) -> None:
        t=datetime(2026,12,9,17,10,tzinfo=timezone.utc)
        argv=['rrqpe_ingest.py','--out',str(self.out),'--host','https://mock.invalid','--key','example-fixture-key']
        before=(self.out/'manifest.json').read_bytes()
        with patch.object(sys,'argv',argv),patch.object(sender,'newest_keys',return_value=[('file',t)]), \
             patch.object(sender,'http',return_value=b'netcdf fixture'),patch.object(sender,'read_crop',return_value=object()), \
             patch.object(sender,'publish_frames') as publish:
            with self.assertRaisesRegex(SystemExit,'source observations incomplete'):
                sender.main()
            publish.assert_not_called()
        self.assertEqual((self.out/'manifest.json').read_bytes(),before)

    def test_insecure_upload_host_is_rejected_early(self) -> None:
        argv=['rrqpe_ingest.py','--out',str(self.out),'--host','http://mock.invalid','--key','example-fixture-key']
        with patch.object(sys,'argv',argv),patch.object(sender,'newest_keys') as listing,redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                sender.main()
            listing.assert_not_called()

if __name__=='__main__': unittest.main()
