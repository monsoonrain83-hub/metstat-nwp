from pathlib import Path
from unittest import TestCase
from datetime import timezone
import numpy as np
import star_observations as s

F=Path('RRQPE-INST-GLB_v1r1_blend_s202612130740000_e202612130749599_c202612130752396.nc')

def attributes():
    return {**{'NC_GLOBAL#'+k:v for k,v in s.META.items()},
            'NC_GLOBAL#title':'RRQPE_INST_GLB',
            'NC_GLOBAL#time_coverage_start':'2026-12-13T07:40:00Z',
            'NC_GLOBAL#time_coverage_end':'2026-12-13T07:49:00Z'}

class NOAAQuality(TestCase):
    def test_filename_and_metadata_match(self):
        self.assertEqual(s.verified_time(F,attributes()).tzinfo,timezone.utc)
        self.assertEqual(s.verified_time(F,attributes()).hour,7)

    def test_filename_never_turns_hourly_accumulation_into_rain_rate(self):
        with self.assertRaises(ValueError):
            s.stamp(F.name.replace('INST','001HR'))

    def test_filename_not_on_scan_boundary(self):
        with self.assertRaises(ValueError):
            s.stamp(F.name.replace('0740000','0745000',1))

    def test_stale_metadata_cannot_take_another_timestamp(self):
        with self.assertRaises(ValueError):
            s.verified_time(F, {**attributes(),'NC_GLOBAL#time_coverage_start':'2026-12-13T07:30:00Z'})

    def test_rejects_other_geographic_grid(self):
        with self.assertRaises(ValueError):
            s.verified_time(F,{**attributes(),'NC_GLOBAL#geospatial_lon_resolution':0.05})

    def test_calibrates_rain_and_preserves_zero_not_missing(self):
        raw=np.array([[0,120,2,-9990,0]])
        flags=np.array([[0,0,2,0,3]])
        z=s.apply_flags(raw,flags)
        np.testing.assert_allclose(z[0,:3],[0,12,.2])
        self.assertTrue(np.isnan(z[0,3:]).all())
