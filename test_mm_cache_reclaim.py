import threading
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

import mm_maps as mm

class CacheReclaim(unittest.TestCase):
    def setUp(self):
        nm=SimpleNamespace(PARAMS={'p24': {}}, log=lambda *a: None)
        eng=SimpleNamespace(up=SimpleNamespace(wait=lambda: None))
        with patch.object(mm.MMCombiner,'build_params',return_value={'p24':{}}), patch.object(mm.os,'makedirs'):
            self.c=mm.MMCombiner(nm,eng,'mmcache')
        run=datetime(2026,12,7,tzinfo=timezone.utc)
        self.args=('gem','me','p24',run,run,[[1.]], {})
        self.k=('me','p24',run,run)

    def test_completed_inputs_are_reclaimed_and_late_fields_skipped(self):
        c=self.c
        c.idx[self.k]={'gfs':'field.npz'}; c.first[self.k]=0
        with patch.object(c,'decide',return_value={'gfs':'gfs','ecmwf':'ecmwf'}), patch.object(c,'make',return_value=0), patch.object(mm.os,'remove') as remove:
            c.tick()
        remove.assert_called_once_with('field.npz')
        self.assertIn(self.k,c.done)
        self.assertNotIn(self.k,c.idx)
        self.assertNotIn(self.k,c.first)
        with patch.object(mm.os,'makedirs'), patch.object(mm.np,'savez') as save:
            c.sink(*self.args)
        save.assert_not_called()

    def test_field_finishing_after_combination_cleans_temp(self):
        c=self.c
        def finish(*args, **kwargs):
            with c.lock:
                c.done.add(self.k)
        with patch.object(mm.os,'makedirs'), patch.object(mm.np,'savez',side_effect=finish) as save, patch.object(mm.os,'remove') as remove, patch.object(mm.os,'replace') as replace:
            c.sink(*self.args)
        save.assert_called_once()
        remove.assert_called_once_with(save.call_args.args[0])
        replace.assert_not_called()
        self.assertNotIn(self.k,c.idx)

    def test_missing_core_keeps_inputs_for_retry(self):
        c=self.c; c.idx[self.k]={'gfs':'field.npz'}; c.first[self.k]=0
        with patch.object(c,'decide',return_value={'gfs':'gfs'}), patch.object(mm.os,'remove') as remove:
            c.tick(final=True)
        remove.assert_not_called()
        self.assertIn(self.k,c.idx)
        self.assertNotIn(self.k,c.done)

    def test_npz_is_closed(self):
        loader=MagicMock()
        loader.__enter__.return_value={'f':[[1.]]}
        archive=MagicMock()
        archive.files=['f']; archive.__getitem__.return_value=[[1.]]
        loader.__enter__.return_value=archive
        with patch.object(mm.np,'load',return_value=loader):
            self.assertEqual(self.c.load('field.npz'),{'f':[[1.]]})
        loader.__exit__.assert_called_once()

if __name__ == '__main__':
    unittest.main()
