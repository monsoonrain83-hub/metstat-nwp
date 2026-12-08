import json, unittest
from aifs_source_index_probe import cycle_time, validate_index
class SourceTest(unittest.TestCase):
    def row(self,**kwargs):
        return json.dumps(dict(date="20261207",time="1800",step="360",
            levtype="sfc",param="tp",_offset=0,_length=200)|kwargs)
    def test_full_fields(self):
        raw="\n".join([self.row(),self.row(param="sf"),self.row(param="2t"),self.row(param="gh",levtype="pl",levelist="500")])
        self.assertEqual(validate_index(raw,"2026120718",360),{"tp","sf","2t","z500"})
    def test_cycle_mismatch(self):
        with self.assertRaises(ValueError):validate_index(self.row(),"2026120800",360)
    def test_bad_range(self):
        with self.assertRaises(ValueError):validate_index(self.row(_offset=-1),"2026120718",360)
    def test_wrong_hour(self):
        with self.assertRaises(ValueError):cycle_time("2026120703")
