import datetime as dt
import pathlib
import unittest

from scripts.build_climate_source_status import gefs_period,native_period
from indices import parse_gefs, require_cpc_gefs_run

D=dt.date(2026,12,12);Y=D-dt.timedelta(days=1)
HEADER="lead,member,time,ao_index,valid_time"
def r(d,l,m,v=1.25,diff=0,lead_display=None):
    return f"{l if lead_display is None else lead_display},{m},{d.isoformat()},{v},{d+dt.timedelta(days=l+diff)}"
def grid(d,max_lead=15,start_member=0):
    return [r(d,l,m) for l in range(max_lead+1) for m in range(start_member,start_member+31)]
def frm(records):return HEADER+"\n"+"\n".join(records)+"\n"
def validate(fn,records):return fn(frm(records),"ao_index")
class GEFSLive(unittest.TestCase):
    def test_older_complete_newest_partial_does_not_look_current(self):
        with self.assertRaisesRegex(ValueError,"incomplete_latest_gefs_cycle_2026-12-12"):
            validate(gefs_period,grid(Y)+[r(D,0,0)])
    def test_31_wrong_ids_do_not_pass(self):
        with self.assertRaisesRegex(ValueError,"invalid_cells"):
            validate(gefs_period,grid(D,start_member=1))
    def test_conflicting_duplicates_fail_identical_do_not(self):
        self.assertEqual(validate(gefs_period,grid(D)+[r(D,14,10)]),D)
        with self.assertRaisesRegex(ValueError,"invalid_cells"):
            validate(gefs_period,grid(D)+[r(D,14,10,2.5)])
    def test_valid_time_mismatch_cannot_be_reassigned_to_another_run(self):
        case=grid(Y)+grid(D)+[r(D,4,16,diff=1)]
        for fn in (gefs_period,parse_gefs):
            with self.subTest(fn=fn.__name__),self.assertRaises(ValueError):validate(fn,case)
    def test_latest_wholly_bad_does_not_disappear_from_producer(self):
        with self.assertRaisesRegex(ValueError,"2026-12-12"):
            validate(parse_gefs,grid(Y)+[r(D,0,0,v="nan"),r(D,2,5,diff=-1)])
    def test_fractional_lead_not_coerced_to_valid_cell(self):
        with self.assertRaisesRegex(ValueError,"2026-12-12"):
            validate(parse_gefs,grid(D)+[r(D,4,16,lead_display="4.25")])
    def test_full_extension_ok_partial_extension_rejected(self):
        self.assertEqual(validate(gefs_period,grid(D,16)),D)
        with self.assertRaisesRegex(ValueError,"incomplete_latest"):
            validate(gefs_period,grid(D)+[r(D,16,0)])
    def test_real_ao_nao_pna_aao_read_without_stale_fallback(self):
        if not all(pathlib.Path(f"{k}.csv").exists() for k in ("ao","nao","pna","aao")):
            self.skipTest("optional real CPC CSV snapshots not present")
        for k in ("ao","nao","pna","aao"):
            with self.subTest(k=k):
                text=pathlib.Path(f"{k}.csv").read_text()
                col=f"{k}_index"
                self.assertEqual(gefs_period(text,col),D)
                rows=parse_gefs(text,col)
                self.assertEqual(require_cpc_gefs_run(rows,dt.date(2026,12,13)),D)
                self.assertEqual(len(rows),59520)
def public_fc():
    return dict(fc=dict(init=D.isoformat(),lead=list(range(16)),mean=[1]*16,mem=[[1]*16 for _ in range(31)]))
class PublicMatrix(unittest.TestCase):
    def test_complete(self):
        self.assertEqual(native_period(public_fc(),"daily","ao_gefs"),(D,D+dt.timedelta(days=15)))
    def test_missing_fc_is_not_current_even_with_fresh_analysis(self):
        self.assertEqual(native_period(dict(obs=dict(t=[D.isoformat()],v=[2])),"daily","ao_gefs"),(None,None))
    def test_missing_cell_never_counts(self):
        d=public_fc();d["fc"]["mem"][7][6]=None
        self.assertEqual(native_period(d,"daily","nao_gefs"),(None,None))
    def test_hole_in_lead_never_counts(self):
        d=public_fc();d["fc"]["lead"][6]=7
        self.assertEqual(native_period(d,"daily","pna_gefs"),(None,None))
    def test_partial_mean_never_counts(self):
        d=public_fc();d["fc"]["mean"][-1]=None
        self.assertEqual(native_period(d,"daily","aao_gefs"),(None,None))
if __name__=="__main__":unittest.main()
