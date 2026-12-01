import unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import Mock
from release_aifs_cycle import send,plan,URL,sha

RUN='2026120106'
NOW=datetime(2026,12,1,18,tzinfo=timezone.utc)
FILES=[('p6_2026120112.webp',b'test')]
PING={'ok':True,'caps':['worldrelease-v2'],'legacy_baseline_verified':True,'release_requires_approval':True}
REPLY={'ok':True,'model':'aifsw','run':RUN,'accepted':1,'done':1}

def response(code,data):
    r=Mock(status_code=code)
    r.json.return_value=data
    return r

class ReleaseTests(unittest.TestCase):
    def test_missing_review_denies_before_open(self):
        with self.assertRaisesRegex(ValueError,'approval'):
            plan(None,{},b'')
    def test_expired_denies_without_network(self):
        s=Mock()
        with self.assertRaisesRegex(ValueError,'expired'):
            send(RUN,FILES,'fixture',s,NOW+timedelta(days=2))
        s.post.assert_not_called()
    def test_preflight_and_exact_post(self):
        s=Mock()
        s.post.side_effect=[response(200,PING),response(200,REPLY)]
        self.assertEqual(send(RUN,FILES,'fixture',s,NOW)['accepted'],1)
        self.assertEqual(s.post.call_count,2)
        for c in s.post.call_args_list:
            self.assertEqual(c.args,(URL,))
            self.assertFalse(c.kwargs['allow_redirects'])
            self.assertEqual(c.kwargs['headers'],{'X-Upload-Key':'fixture'})
        self.assertEqual(s.post.call_args.kwargs['data'],{'model':'aifsw','run':RUN})
        self.assertEqual(s.post.call_args.kwargs['files'],[('png[]',(FILES[0][0],FILES[0][1],'image/webp'))])
    def test_preflight_rejection_and_redirect(self):
        for code,data in ((302,PING),(403,PING),(200,{})):
            s=Mock()
            s.post.return_value=response(code,data)
            with self.assertRaises(ValueError):send(RUN,FILES,'fixture',s,NOW)
            self.assertEqual(s.post.call_count,1)
    def test_no_retry_on_failure_or_wrong_ack(self):
        for code,data in ((503,{}),(200,{**REPLY,'accepted':0}),(200,{**REPLY,'run':'2026120100'})):
            s=Mock()
            s.post.side_effect=[response(200,PING),response(code,data)]
            with self.assertRaises(ValueError):send(RUN,FILES,'fixture',s,NOW)
            self.assertEqual(s.post.call_count,2)

if __name__=='__main__':unittest.main()
