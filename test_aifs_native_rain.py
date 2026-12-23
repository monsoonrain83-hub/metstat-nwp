import unittest
import numpy as np
from aifs_native_rain import interval


class TestAifsRain(unittest.TestCase):
    def test_only_quantization_residual_is_zeroed(self):
        data, proof = interval([1., 4., 5.], [0.9375, 7., 5.], .03125, .0625)
        np.testing.assert_array_equal(data, [0.,3.,0.])
        self.assertEqual(proof["negative_cells"],1)
        self.assertEqual(proof["packing_bound_mm"],.09375)

    def test_reset_rejected(self):
        with self.assertRaisesRegex(ValueError, "outside packing envelope"):
            interval([3.,0.], [1.,3.], .03,.06)

    def test_invalid_endpoints_rejected(self):
        for a,b in (([np.nan],[5.]), ([1.],[-1.]), ([1.,2.],[2.]),([], [])):
            with self.subTest(a=a,b=b), self.assertRaises(ValueError):
                interval(a,b,.03,.06)

    def test_invalid_metadata_rejected(self):
        for error in (np.nan,np.inf,-.01):
            with self.subTest(error=error), self.assertRaises(ValueError):
                interval([1.],[0.99],error,.06)

    def test_exact_bound_accepted(self):
        data,_=interval([1.], [.9375], .03125, .03125)
        np.testing.assert_array_equal(data,[0.])
