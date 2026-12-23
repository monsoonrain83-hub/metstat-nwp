import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
from PIL import Image
from jma_preview import SHAPE,cycle,field,image
R=datetime(2026,12,7,18,tzinfo=timezone.utc)
NOW=R+timedelta(hours=18)
def src(hours,complete=True):
    return dict(reference_time=R.isoformat(),completed=complete,valid_times=[(R+timedelta(hours=h)).isoformat() for h in hours])
class Reader:
    def __init__(self,arr):self.arr=arr
    def get_child_by_name(self,name):return self.arr
class Preview(unittest.TestCase):
    def test_exact_complete_cycle(self):
        r,times=cycle(src(range(0,133,6)),NOW,24)
        self.assertEqual((r,times[-1]),(R,R+timedelta(hours=24)))
    def test_missing_intermediate_boundary_fails(self):
        with self.assertRaisesRegex(ValueError,"interval boundaries"):
            cycle(src([0,6,18,24]),NOW,24)
    def test_short_cycle_cannot_claim_long_horizon(self):
        with self.assertRaisesRegex(ValueError,"outside"):
            cycle(src(range(0,265,6)),NOW,264)
    def test_stale_or_unfinished_rejected(self):
        for m,n in ((src(range(0,25,6),False),NOW),(src(range(0,25,6)),R+timedelta(hours=37))):
            with self.assertRaises(ValueError):cycle(m,n,24)
    def test_negative_rain_never_silently_clipped(self):
        a=np.ones(SHAPE,np.float32);a[180,300]=-.1
        with self.assertRaisesRegex(ValueError,"invalid range"):
            field(Reader(a),"precipitation",0,1000)
    def test_image_keeps_native_dimensions_and_north_first(self):
        a=np.zeros(SHAPE,np.float32);a[-1]=1
        with TemporaryDirectory() as d:
            p=Path(d)/"sample.webp"
            image(a,dict(colors=["#000000","#ffffff"],edges=[0,.5,2]),p)
            with Image.open(p) as im:
                self.assertEqual(im.size,(720,361))
                self.assertEqual(im.getpixel((0,0)),(255,255,255))
                self.assertEqual(im.getpixel((0,360)),(0,0,0))
