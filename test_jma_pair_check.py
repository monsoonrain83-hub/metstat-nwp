import unittest
import numpy as np
from jma_pair_check import assess
class Bounds(unittest.TestCase):
    def test_signed_quantization_case(self):
        r=assess(np.array([-.1,.6]),np.array([-.0625,.625]),.0625,.0501)
        self.assertTrue(r['qualified'])
        self.assertEqual(r['negative_cells'],1)
    def test_hides_no_physical_negative(self):
        r=assess(np.array([-.2]),np.array([-.1875]),.0625,.0501)
        self.assertFalse(r['qualified'])
        self.assertEqual(r['native_outside_bound'],1)
        self.assertEqual(r['negative_outside_bound'],1)
    def test_same_sign_not_enough(self):
        r=assess(np.array([.3,4.3]),np.array([.3,3.7]),.0625,.0501)
        self.assertFalse(r['qualified'])
        self.assertEqual(r['fit_outside_bound'],1)
