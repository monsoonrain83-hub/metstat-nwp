from datetime import datetime,timezone
from unittest import TestCase
from unittest.mock import patch
import rrqpe_ingest as r
from test_host_ops import KEY,KEY2
class Inventory(TestCase):
    def test_recent_hour_outage_cannot_be_masked_by_stale_inventory(self):
        now=datetime(2026,12,13,17,57,tzinfo=timezone.utc)
        with patch.object(r,'list_hour',side_effect=OSError('unavailable')):
            with self.assertRaisesRegex(RuntimeError,'recent official inventory unavailable'):
                r.newest_keys(12,now)
    def test_revised_public_creation_is_selected_once(self):
        now=datetime(2026,12,13,17,57,tzinfo=timezone.utc)
        with patch.object(r,'list_hour',side_effect=[[KEY,KEY2],[],[],[],[]]):
            self.assertEqual(r.newest_keys(12,now),[(KEY2,r.key_time(KEY2))])
