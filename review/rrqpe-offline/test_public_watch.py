from datetime import datetime,timezone,timedelta
from unittest import TestCase
from unittest.mock import Mock
from rrqpe_watch_public import health
class WatchTest(TestCase):
    def test_staleness_is_not_a_production_error_claim(self):
        now=datetime(2026,12,13,18,30,tzinfo=timezone.utc)
        check=Mock()
        r=health(now,lambda:(now-timedelta(minutes=46),'rr.png'),check)
        self.assertEqual(r['status'],'stale')
        check.assert_not_called()
    def test_fresh_file_must_open(self):
        now=datetime(2026,12,13,18,0,tzinfo=timezone.utc)
        row=(now-timedelta(minutes=20),'rr.png')
        self.assertEqual(health(now,lambda:row,Mock(side_effect=OSError))['status'],'public_unverified')
        self.assertEqual(health(now,lambda:row,Mock())['status'],'healthy')
