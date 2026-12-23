import datetime as dt
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import indices as ix

DAY = dt.date(2026, 12, 12)
def matrix(run=DAY, maxlead=15):
    return [(l,m,run+dt.timedelta(days=l),run,1.0)
        for l in range(maxlead+1) for m in range(31)]
def validate(rows):
    return ix.require_cpc_gefs_run(rows, DAY)

class CPCComplete(unittest.TestCase):
    def test_nominal(self):
        self.assertEqual(validate(matrix()), DAY)
    def test_missing_middle_cell(self):
        rows = matrix(); rows.pop(161)
        with self.assertRaisesRegex(ValueError,'1 missing'):
            validate(rows)
    def test_missing_entire_member(self):
        with self.assertRaisesRegex(ValueError,'16 missing'):
            validate([r for r in matrix() if r[1] != 17])
    def test_missing_entire_lead(self):
        with self.assertRaisesRegex(ValueError,'31 missing'):
            validate([r for r in matrix() if r[0] != 7])
    def test_skip_no_rollback(self):
        rows = matrix(DAY-dt.timedelta(days=1))+matrix()[:31]
        with self.assertRaisesRegex(ValueError,'2026-12-12 incomplete'):
            validate(rows)
    def test_duplicate_conflict(self):
        rows=matrix(); duplicate=(*rows[5][:4],2.)
        with self.assertRaisesRegex(ValueError,'conflicting duplicate'):
            validate(rows+[duplicate])
    def test_duplicate_identical(self):
        rows=matrix(); self.assertEqual(validate(rows+[rows[5]]),DAY)
    def test_future(self):
        with self.assertRaisesRegex(ValueError,'future'):
            validate(matrix(DAY+dt.timedelta(days=1)))
    def test_full_horizon_extension(self):
        self.assertEqual(validate(matrix(maxlead=16)),DAY)
    def test_uses_validated_current_run_not_longer_older_horizon(self):
        rows = matrix(DAY-dt.timedelta(days=1), maxlead=16) + matrix()
        date = validate(rows)
        current = ix.gefs_struct(rows, DAY, validated_init=date)
        self.assertEqual(current['init'], DAY)
        self.assertEqual(current['fc'].shape, (31,16))
    def test_run_gefs_does_not_render_or_upload_partial_input(self):
        a=Mock(only={'nao'}, mock=False, host='fixture', out=None)
        rows=matrix()[:31]
        with patch.object(ix,'fetch',return_value='fixture'), patch.object(ix,'parse_gefs',return_value=rows), patch.object(ix.dt,'datetime',wraps=ix.dt.datetime) as clock, patch.object(ix,'render_gefs') as render, patch.object(ix,'publish_period') as publish:
            clock.now.return_value=dt.datetime.combine(DAY,dt.time(),tzinfo=dt.timezone.utc)
            self.assertEqual(ix.run_gefs(a,'2026-12-12',Mock()),(0,1))
            render.assert_not_called(); publish.assert_not_called()
    def test_four_real_cpc_payloads_when_present(self):
        for key, (_,_,_,_,column,_) in ix.GEFS.items():
            file=Path(f'{key}.csv')
            if not file.exists():
                self.skipTest('optional four real source fixtures are not present')
            with self.subTest(key=key):
                rows=ix.parse_gefs(file.read_text(), column)
                today=dt.datetime.now(dt.timezone.utc).date()
                day=ix.require_cpc_gefs_run(rows, today)
                g=ix.gefs_struct(rows,today,validated_init=day)
                self.assertEqual(g['init'],day)
                self.assertEqual(g['fc'].shape,(31,16))
                self.assertTrue(ix.np.isfinite(g['fc']).all())
if __name__=='__main__': unittest.main()
