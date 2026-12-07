from datetime import datetime, timezone, timedelta
import unittest

from numpy.testing import assert_array_equal

from jma_rain_qc import qualify_window

RUN = datetime(2026, 12, 6, 18, tzinfo=timezone.utc)

class JmaRainQualityTests(unittest.TestCase):
    def test_exact_native_packing_clip_preserves_valid_values(self):
        corrected, proof = qualify_window(
            RUN, (RUN,126,[1.,5.,4.],.25), (RUN,132,[.5,8.,4.],.25),
            [(RUN,132,[-.5,3.,0.])])
        assert_array_equal(corrected,[0.,3.,0.])
        self.assertEqual(proof['disagreement_mm'],0)
        self.assertEqual(proof['negative_intermediary_cells'],1)

    def test_fail_inconsistent_native_and_source(self):
        for start,end,interval in [
            ((RUN,126,[1],.2),(RUN,132,[.5],.2),[(RUN,132,[-.5])]),
            ((RUN,126,[1],.25),(RUN,132,[.5],.25),[(RUN,132,[.2])]),
            ((RUN,126,[1],.25),(RUN,132,[.5],.25),[(RUN-timedelta(hours=6),132,[-.5])]),
            ((RUN,120,[1],.25),(RUN,132,[.5],.25),[(RUN,132,[-.5])]),
            ((RUN,126,[1],.25),(RUN,132,[.5],.25),[(RUN,132,[float('nan')])])]:
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                qualify_window(RUN,start,end,interval)

    def test_run_start_is_zero_and_order_is_exact(self):
        with self.assertRaisesRegex(ValueError,'exact zero'):
            qualify_window(RUN,(RUN,0,[.1],0),(RUN,6,[2.],0),[(RUN,6,[1.9])])
        with self.assertRaisesRegex(ValueError,'reordered'):
            qualify_window(RUN,(RUN,0,[0.],0),(RUN,12,[3.],0),
                           [(RUN,12,[2.]),(RUN,6,[1.])])
        a,_=qualify_window(RUN,(RUN,0,[0.],0),(RUN,12,[3.],0),
                           [(RUN,6,[1.]),(RUN,12,[2.])])
        assert_array_equal(a,[3.])
