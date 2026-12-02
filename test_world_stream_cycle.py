import unittest
import numpy as np
from world_stream_cycle import Windows, select_leads

class StreamTests(unittest.TestCase):
    def test_mixed_native_steps_and_windows(self):
        w=Windows((2,2),retain=12)
        for a,b,v in [(0,3,1),(3,6,2),(6,12,3),(12,18,4),(18,24,5)]:
            w.add(a,b,np.full((2,2),v,np.float32))
        np.testing.assert_array_equal(w.get(0,24),15)
        np.testing.assert_array_equal(w.get(12,24),9)
        np.testing.assert_array_equal(w.get(18,24),5)
        with self.assertRaises(ValueError):w.get(13,24)
        with self.assertRaises(ValueError):w.get(6,24)
    def test_gap_and_missing_rejected(self):
        w=Windows((2,2))
        with self.assertRaises(ValueError):w.add(3,6,np.ones((2,2)))
        with self.assertRaises(ValueError):w.add(0,6,np.full((2,2),np.nan))
        with self.assertRaises(ValueError):w.add(0,6,np.full((2,2),-1))
        self.assertEqual(w.end,0)
    def test_float32_rounding_and_isolation(self):
        w=Windows((2,2));v=np.full((2,2),.1,np.float32)
        for h in range(6,361,6):w.add(h-6,h,v)
        np.testing.assert_allclose(w.get(0,360),6,rtol=0,atol=1e-6)
        self.assertLessEqual(len(w.items),20)
        v[:]=7
        np.testing.assert_allclose(w.get(354,360),.1)

    def test_independent_temperature_schedule(self):
        self.assertEqual(select_leads(list(range(25)),24,True),[0,6,12,18,24])
        self.assertEqual(select_leads([0,3,6,12,18,24],24),[0,3,6,12,18,24])
        with self.assertRaises(ValueError):select_leads([0,6,18,24],24,True)
        with self.assertRaises(ValueError):select_leads([6,12,18,24],24,True)
