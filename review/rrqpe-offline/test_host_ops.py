from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock
import os
import numpy as np
from rrqpe_ops import Crops,CROP,single_writer
from rrqpe_ingest import regional_coverage
KEY='BLEND/RainRate-Blend-INST/2026/12/13/17/RRQPE-INST-GLB-5_v1r1_blend_s202612131730000_e202612131739599_c202612131752570.nc'
KEY2=KEY.replace('1752570','1752580')
STUB=b'\x89HDF\r\n\x1a\n mock public bytes'
class HostOps(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)
        self.arr=np.zeros(CROP,np.float32)
        self.fetch=Mock(return_value=STUB)
        self.decode=Mock(return_value=self.arr)
    def test_two_runs_only_download_once(self):
        a=Crops(self.path/'crops')
        a.get(KEY,self.fetch,self.decode,regional_coverage)
        b=Crops(self.path/'crops')
        np.testing.assert_array_equal(b.get(KEY,self.fetch,self.decode,regional_coverage),self.arr)
        self.assertEqual((a.downloads,b.hits,b.downloads),(1,1,0))
        self.fetch.assert_called_once_with(KEY)
    def test_revised_creation_key_is_not_silently_reused(self):
        a=Crops(self.path/'crops')
        a.get(KEY,self.fetch,self.decode,regional_coverage)
        a.get(KEY2,self.fetch,self.decode,regional_coverage)
        self.assertEqual(self.fetch.call_count,2)
    def test_corrupted_cache_reacquired(self):
        a=Crops(self.path/'crops')
        a.get(KEY,self.fetch,self.decode,regional_coverage)
        a._path(KEY).write_bytes(b'corrupt')
        a.get(KEY,self.fetch,self.decode,regional_coverage)
        self.assertEqual(a.downloads,2)
    def test_partial_coverage_never_cached(self):
        a=Crops(self.path/'crops')
        self.arr[1000:1750,950:1925]=np.nan
        with self.assertRaisesRegex(ValueError,"coverage"):
            a.get(KEY,self.fetch,self.decode,regional_coverage)
        self.assertFalse(a._path(KEY).exists())
    def test_wrong_data_not_cached_or_decoded(self):
        self.fetch.return_value=b'not a NetCDF'
        a=Crops(self.path/'crops')
        with self.assertRaises(ValueError):
            a.get(KEY,self.fetch,self.decode,regional_coverage)
        self.decode.assert_not_called()
    def test_bounded_cache_keeps_recent_entry(self):
        a=Crops(self.path/'crops',max_entries=1)
        a.get(KEY,self.fetch,self.decode,regional_coverage)
        os.utime(a._path(KEY),(100,100))
        a.get(KEY2,self.fetch,self.decode,regional_coverage)
        self.assertFalse(a._path(KEY).exists())
        self.assertTrue(a._path(KEY2).exists())
    def test_second_process_style_lock_doesnt_stop_first(self):
        with single_writer(self.path) as first:
            self.assertTrue(first)
            with single_writer(self.path) as next_one:
                self.assertFalse(next_one)
            with single_writer(self.path) as next_one:
                self.assertFalse(next_one)
        with single_writer(self.path) as later:
            self.assertTrue(later)
    def test_unapproved_source_name_rejected_before_download(self):
        a=Crops(self.path/'crops')
        with self.assertRaises(ValueError):
            a.get('corrupt-file.nc',self.fetch,self.decode,regional_coverage)
        self.fetch.assert_not_called()
    def test_private_files_only(self):
        with self.assertRaises(ValueError):
            with single_writer(self.path/'public_html'/'state'):
                pass
        a=Crops(self.path/'private')
        a.get(KEY,self.fetch,self.decode,regional_coverage)
        self.assertEqual(a._path(KEY).stat().st_mode&0o777,0o600)
    def test_oversized_source_has_specific_reason(self):
        from rrqpe_ops import MAX_DOWNLOAD,OversizeNoaaFile
        self.fetch.return_value=b'a'*(MAX_DOWNLOAD+1)
        a=Crops(self.path/'crops')
        with self.assertRaises(OversizeNoaaFile):a.get(KEY,self.fetch,self.decode,regional_coverage)
        self.decode.assert_not_called()
