import json,os,unittest
from unittest.mock import patch,Mock
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime,timezone
from rrqpe_public_verify import PublicAccessBlocked,assert_access,readback
from rrqpe_ci import cli,publish_url
from rrqpe_ingest import finish_publication

class CI(unittest.TestCase):
    def test_old_auth_logic_safe_errors(self):
        for status in (401,403,429):
            with self.subTest(status=status),self.assertRaises(PublicAccessBlocked):assert_access(status)
        with self.assertRaises(PublicAccessBlocked):assert_access(200,b'BitNinja CAPTCHA')
        assert_access(200,b'{"ok":true}')
    def test_other_origin_is_refused_without_touching_it(self):
        for url in ('http://wtafkik.ir/online','https://example.invalid/online','https://wtafkik.ir.evil.invalid/online','https://wtafkik.ir/online?secret=x'):
            with self.subTest(url=url),self.assertRaises(ValueError): publish_url(url)
    def test_missing_secret_never_runs(self):
        r=Mock()
        with patch.dict(os.environ,{},clear=True),patch('sys.stdout',new_callable=StringIO) as o:
            self.assertEqual(cli(['--publish','--out','not-used'],r),1)
        self.assertEqual(json.loads(o.getvalue())['status'],'publication_key_missing');r.assert_not_called()
    def test_github_verification_gate(self):
        env=dict(RRQPE_PUBLISH_URL='https://wtafkik.ir/online',RRQPE_UPLOAD_KEY='fixture-secret')
        for state,verified,expected in (('verified','date',0),('already_public','date',0),('post_accepted',None,1),('staged_only',None,1)):
            def run(args,out):out.update(status=state,public_verified=verified)
            with self.subTest(state=state),patch.dict(os.environ,env,clear=True),patch('sys.stdout',new_callable=StringIO) as o:
                self.assertEqual(cli(['--publish','--out','not-used'],run),expected)
            self.assertNotIn('fixture-secret',o.getvalue())
    def test_public_challenge_not_retried(self):
        with TemporaryDirectory() as d:
            p=Path(d); name='rr_202612131740.png'
            (p/name).write_bytes(b'dummy PNG payload not actually read')
            (p/'manifest.json').write_text(json.dumps({'frames':[{'t':'2026-12-13T17:40:00+00:00','fc':0,'file':name}]}))
            original=Mock(side_effect=PublicAccessBlocked('fixture'))
            snooze=Mock()
            with patch('rrqpe_public_verify.check',original):
                with self.assertRaises(PublicAccessBlocked): readback(p,sleep=snooze)
            original.assert_called_once();snooze.assert_not_called()
    def test_server_wall_during_manifest_is_not_accepted(self):
        now=datetime(2026,12,13,17,45,tzinfo=timezone.utc)
        name='rr_202612131740.png'; f={'t':'2026-12-13T17:40:00+00:00','fc':0,'file':name}
        res=Mock(status_code=200,content=b'BitNinja captcha')
        with self.assertRaises(PublicAccessBlocked):
            finish_publication(Mock(return_value=res),'https://example.invalid/nwp_upload.php',{},dict(frames=[f]),{name},now)
        res.json.assert_not_called()
if __name__=='__main__':unittest.main()
