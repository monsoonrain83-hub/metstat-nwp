import unittest
from seasonal_gallery_pack import validate_pack,validate_rendered_images
STAMP="2026-12-08T05:11:24Z"
class Checks(unittest.TestCase):
    def pack(self):return dict(ver=3,par="prcp",issued="2026-12-08T05:11:24.000Z",T=[dict(t=i,pts=[{}]) for i in range(5)])
    def test_valid(self):validate_pack(self.pack(),"prcp",STAMP)
    def test_stale(self):
        with self.assertRaises(ValueError):validate_pack(self.pack(),"prcp","2026-12-08T05:20:00Z")
    def test_missing_month(self):
        p=self.pack();p["T"].pop()
        with self.assertRaises(ValueError):validate_pack(p,"prcp",STAMP)
    def test_duplicate_month(self):
        p=self.pack();p["T"][-1]["t"]=0
        with self.assertRaises(ValueError):validate_pack(p,"prcp",STAMP)
    def test_duplicate_pngs(self):
        with self.assertRaises(ValueError):validate_rendered_images([dict(maps={"c":"x","m1":"x"})],["c","m1"],1)
    def test_complete_set(self):
        validate_rendered_images([dict(maps={"c":"x","m1":"y"})],["c","m1"],1)
