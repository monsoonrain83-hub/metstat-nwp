from datetime import datetime,timedelta
import io,json,unittest
from icon_end_gate import HORIZONS,REGIONS,missing_pacc,inspect_icon_completion

def manifest(run):
    dt=datetime.strptime(run,"%Y%m%d%H")
    return {"models":{"icon":{"run":run,"status":"complete"}},
            "items":[dict(m="icon",r=r,p=p,s=t,v=(dt+timedelta(hours=t)).strftime("%Y%m%d%H"))
                     for r in REGIONS for p, first in (("pacc",6),("p6",6),("p24",24))
                     for t in range(first,HORIZONS[run[-2:]]+1,6)]}

class Gate(unittest.TestCase):
    def setUp(self): self.run="2026120800"; self.doc=manifest(self.run)
    def gate(self,regions=REGIONS,get=None):
        return inspect_icon_completion("https://example.test/online",self.run,regions,
                    get=get or (lambda req,timeout:io.BytesIO(json.dumps(self.doc).encode())))
    def test_full(self): self.assertTrue(self.gate()[0])
    def test_00z_catalog_with_moving_rain_only_through_42_is_not_complete(self):
        # Reconstruct the shape observed on December 10 without committing site data.
        self.doc["items"] = [
            row for row in self.doc["items"] if row["p"] == "pacc" or row["s"] <= 42
        ]
        self.assertEqual(missing_pacc(self.doc,self.run), {r: [] for r in REGIONS})
        ready, reason = self.gate()
        self.assertFalse(ready)
        self.assertIn("fars/p24:48…180h (23 missing)", reason)

    def test_moving_rain_for_an_old_cycle_does_not_count(self):
        self.doc["items"] = [
            dict(row,run="2026120718") if row["r"] == "me" and row["p"] == "p6"
            and row["s"] == 180 else row for row in self.doc["items"]
        ]
        ready, reason = self.gate()
        self.assertFalse(ready)
        self.assertIn("me/p6:180…180h (1 missing)", reason)

    def test_short_cycles_pass_with_their_own_moving_rain_horizons(self):
        for cycle in ("06", "18"):
            with self.subTest(cycle=cycle):
                self.run = "20261208" + cycle
                self.doc = manifest(self.run)
                self.assertTrue(self.gate()[0])

    def test_old_run(self):
        self.doc["models"]["icon"]["run"]="2026120718"
        self.assertFalse(self.gate()[0])
    def test_interior_hole_despite_valid_end(self):
        self.doc["items"]=[x for x in self.doc["items"] if not (x["r"]=="iran" and x["s"]==12)]
        self.assertEqual(missing_pacc(self.doc,self.run)["iran"],[12])
        self.assertFalse(self.gate()[0])
    def test_wrong_validity(self):
        self.doc["items"][0]["v"]="2026120706"
        self.assertFalse(self.gate()[0])
    def test_duplicate_does_not_cover_another_region(self):
        self.doc["items"]=[x for x in self.doc["items"] if x["r"]!="me"]*2
        self.assertFalse(self.gate()[0])
    def test_different_lower_horizon(self):
        for cycle in ("06","18"):
            run="20261208"+cycle
            self.assertEqual(missing_pacc(manifest(run),run),{r:[] for r in REGIONS})
    def test_partial_regional_job(self):
        self.assertFalse(self.gate(("me",))[0])
    def test_broken_response(self):
        self.assertFalse(self.gate(get=lambda *_a,**_kw:io.BytesIO(b"502"))[0])

class GfsGate(unittest.TestCase):
    def setUp(self):
        self.run="2026120800"; self.doc=manifest(self.run);dt=datetime.strptime(self.run,"%Y%m%d%H")
        self.doc["models"]["gfs"]={"run":self.run,"status":"complete"}
        self.doc["items"] += [dict(m="gfs",r=r,p="pacc",s=t,v=(dt+timedelta(hours=t)).strftime("%Y%m%d%H"))
                              for r in REGIONS for t in range(6,385,6)]
    def gate(self,model="gfs"):
        from icon_end_gate import inspect_pacc_completion
        return inspect_pacc_completion("https://example.test/online",model,self.run,REGIONS,
                     get=lambda req,timeout:io.BytesIO(json.dumps(self.doc).encode()))
    def test_full(self): self.assertTrue(self.gate()[0])
    def test_last_48h_not_uploaded(self):
        self.doc["items"]=[q for q in self.doc["items"] if not (q["m"]=="gfs" and q["s"]>336)]
        self.assertIn("342…384h (8 missing)",self.gate()[1])
        self.assertFalse(self.gate()[0])
    def test_icon_rows_do_not_fill_gfs_gaps(self):
        self.doc["items"]=[q for q in self.doc["items"] if not (q["m"]=="gfs" and q["s"]==72)]
        self.assertFalse(self.gate()[0])
    def test_unknown_model_does_not_open(self):
        self.assertFalse(self.gate("gem")[0])
