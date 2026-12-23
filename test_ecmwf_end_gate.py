import ast
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
import io
import json

from icon_end_gate import MODEL_HORIZONS, inspect_pacc_completion, missing_ecmwf_height

REGIONS=("iran","fars","me","eu")

def cycle(h="00",missing=None):
    run="20261213"+h
    start=datetime.strptime(run,"%Y%m%d%H")
    top=144 if h in ("06","18") else 360
    leads=(*range(0,121,3),*range(126,top+1,6))
    rows=[dict(m="ecmwf",p="z500",r=r,s=s,v=(start+timedelta(hours=s)).strftime("%Y%m%d%H"))
          for r in REGIONS for s in leads if (r,s)!=missing]
    return run, {"models":{"ecmwf":{"run":run}}, "items":rows}

class ECMWFGuard(TestCase):
    def test_354_does_not_count_as_complete_00(self):
        r,d=cycle(missing=("eu",360))
        ok,reason=inspect_pacc_completion("https://example.invalid","ecmwf",r,REGIONS,
                          get=lambda *_a,**_k: io.BytesIO(json.dumps(d).encode()))
        self.assertFalse(ok)
        self.assertIn("eu:360",reason)

    def test_equal_cycle_and_360_pass(self):
        r,d=cycle()
        ok,_=inspect_pacc_completion("https://example.invalid","ecmwf",r,REGIONS,
                          get=lambda *_a,**_k: io.BytesIO(json.dumps(d).encode()))
        self.assertTrue(ok)

    def test_missing_three_hour_sample_is_not_covered_by_six_hour_samples(self):
        r,d=cycle(missing=("iran",3))
        self.assertEqual(missing_ecmwf_height(d,r)["iran"],[3])

    def test_06_and_18_have_144_hour_contract(self):
        for h in ("06","18"):
            r,d=cycle(h)
            self.assertTrue(all(not x for x in missing_ecmwf_height(d,r).values()))

    def test_other_model_or_run_does_not_fill_gap(self):
        r,d=cycle(missing=("me",360))
        x=next(x for x in d["items"] if x["r"]=="eu" and x["s"]==360)
        d["items"] += [{**x,"r":"me","m":"ecmwf9"},{**x,"r":"me","run":"2026121218"}]
        self.assertEqual(missing_ecmwf_height(d,r)["me"],[360])

    def test_partial_job_cannot_complete(self):
        r,_=cycle()
        ok,reason=inspect_pacc_completion("https://example.invalid","ecmwf",r,REGIONS[:3],
                          get=lambda *_a,**_k: self.fail("no HTTP on partial job"))
        self.assertEqual((ok,reason),(False,"partial regional job"))

    def test_real_tick_retries_end_after_the_last_public_frame(self):
        run_id, incomplete = cycle(missing=("eu",360))
        _, complete = cycle()
        public = [incomplete]
        clock = [100.0]
        calls = []
        logs = []
        run = datetime.strptime(run_id,"%Y%m%d%H").replace(tzinfo=timezone.utc)
        # Simulate a worker that completed its assigned products while a
        # different shard's last public height image has not arrived yet.
        state = SimpleNamespace(run=run,done_i=1)
        up = SimpleNamespace(host="https://example.invalid",
                             wait=lambda: None,
                             call=lambda action,js: calls.append((action,js)) or {"ok":True})
        engine = SimpleNamespace(
            state={"ecmwf":state}, up=up, a=SimpleNamespace(horizon=None),
            pick_dom=lambda _model: (object(),[{
                "reference_time":"2026-12-13T00:00",
                "valid_times":["2026-12-13T00:00","2026-12-28T00:00"],
                "completed":True,
            }]), sink_only=False, mm=None, regions=REGIONS)
        ctx = dict(MODELS={"ecmwf":{"name":"ECMWF","hz":MODEL_HORIZONS["ecmwf"]}},
                   datetime=datetime,timedelta=timedelta,UTC=timezone.utc,
                   time=SimpleNamespace(time=lambda:0,monotonic=lambda:clock[0]),
                   MODEL_HORIZONS=MODEL_HORIZONS,log=logs.append,
                   inspect_pacc_completion=lambda host,model,r,regions:
                       inspect_pacc_completion(host,model,r,regions,
                         get=lambda *_a,**_k:io.BytesIO(json.dumps(public[0]).encode())))
        source = Path(__file__).with_name("nwp_maps.py")
        parsed = ast.parse(source.read_text(encoding="utf-8"))
        owner = next(n for n in parsed.body if isinstance(n,ast.ClassDef) and n.name=="Engine")
        tick = next(n for n in owner.body if isinstance(n,ast.FunctionDef) and n.name=="tick")
        exec(compile(ast.Module(body=[tick],type_ignores=[]),str(source),"exec"),ctx)
        self.assertFalse(ctx["tick"](engine,"ecmwf"))
        self.assertFalse(getattr(state,"ended",False))
        self.assertEqual(calls,[])
        self.assertIn("eu:360",logs[-1])
        public[0]=complete
        clock[0]+=121
        self.assertFalse(ctx["tick"](engine,"ecmwf"))
        self.assertTrue(state.ended)
        self.assertEqual(calls,[("end",{"model":"ecmwf","run":run_id})])
