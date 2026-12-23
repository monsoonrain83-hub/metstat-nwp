"""Exercise the actual Engine.tick with local provider metadata and fields only."""
import ast
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
import unittest

UTC=timezone.utc
root=ast.parse(Path('nwp_maps.py').read_bytes())
nodes=[n for n in root.body if isinstance(n,(ast.ClassDef,ast.FunctionDef)) and n.name in {'Engine','select_mm_cycle'}]
def record(hour,leads):
    r=datetime.fromisoformat(hour+'+00:00')
    return {'reference_time':r.strftime('%Y-%m-%dT%H:%M:%SZ'),
            'valid_times':[(r+timedelta(hours=i)).strftime('%Y-%m-%dT%H:%M') for i in leads],
            'completed':False}

A='2026-12-11T12:00'
B='2026-12-11T18:00'
C='2026-12-12T00:00'
D='2026-12-12T06:00'
def when(s):
    return datetime.fromisoformat(s+'+00:00')
def RunState(mkey,run,srcs):
    return SimpleNamespace(run=run,done_i=-1,srcs=srcs,prev_vt=None)

ns=dict(UTC=UTC,datetime=datetime,timedelta=timedelta,RunState=RunState,time=__import__('time'),
        PARAMS={},MODELS={'gfs':{'name':'GFS','label':'GFS','prov':'NCEP','hz':384}},CATS=[],
        FORCE=False,log=lambda *a:None,scales_payload=lambda:{})
exec(compile(ast.Module(body=nodes,type_ignores=[]),'nwp_maps.py','exec'),ns)

class Tick(unittest.TestCase):
    def setUp(self):
        cls=ns['Engine']; self.e=cls.__new__(cls)
        self.e.state={}; self.e.a=SimpleNamespace(horizon=0,max_steps=0); self.e.sink_only=True
        self.events=[]; self.checked=[]
        def exists(run,vt):
            self.checked.append((run,vt))
            return True
        self.src=SimpleNamespace(exists=exists)
        self.up_calls=[]
        self.e.mm=SimpleNamespace(progress=lambda m,r,v:self.events.append((m,r,v)))
        self.e.up=SimpleNamespace(wait=lambda:None,call=lambda act,**kw:(self.up_calls.append(act) or {}))
        self.e.step=lambda st,i,vt,vts:0
    def tick(self,*r):
        self.e.pick_dom=lambda m:(self.src,list(r))
        return self.e.tick('gfs')
    def test_reads_exact_eligible_run_when_newer_off_cycle_coexists(self):
        self.tick(record(B,[0,3,6,9]),record(A,[0,3]))
        self.assertEqual(self.events,[('gfs',when(A),when(A)+timedelta(hours=i)) for i in (0,3)])
        self.assertEqual(self.up_calls,[])
    def test_old_unchanged_source_step_can_be_completed(self):
        self.tick(record(A,[0,3]))
        self.tick(record(B,[0,3,6]),record(A,[0,3,6,9]))
        self.assertEqual([x[2] for x in self.events],[when(A)+timedelta(hours=i) for i in (0,3,6,9)])
        self.assertEqual({x[0] for x in self.checked},{when(A)})
    def test_current_eligible_00_rolls_forward(self):
        self.tick(record(B,[0,3]),record(A,[0,3]))
        self.tick(record(B,[0,3]),record(C,[0,3]))
        self.assertEqual([x[1] for x in self.events],[when(A),when(A),when(C),when(C)])
    def test_no_far_older_fallback(self):
        self.tick(record(D,[0,3]),record(A,[0,3]))
        self.assertFalse(self.events)
    def test_regression_does_not_reset_active_run(self):
        self.tick(record(C,[0,3]))
        self.tick(record(B,[0,3]),record(A,[0,3,6]))
        self.assertEqual(len(self.events),2)
        self.assertEqual(self.e.state['gfs'].run,when(C))
    def test_no_invented_12z_from_18z(self):
        self.tick(record(B,[0,3]))
        self.assertFalse(self.checked)
        self.assertFalse(self.events)
    def test_standalone_model_keeps_off_cycle(self):
        self.e.sink_only=False
        self.tick(record(B,[0,3]),record(A,[0,3,6]))
        self.assertEqual([x[1] for x in self.events],[when(B),when(B)])
        self.assertEqual(self.up_calls,['begin'])
    def test_offset_timestamp_does_not_become_utc_cycle(self):
        off=record(A,[0]); off['reference_time']='2026-12-11T12:00:00+03:30'
        self.tick(record(B,[0,3]),off)
        self.assertFalse(self.events)
    def test_nonzero_seconds_not_accepted_as_exact_cycle(self):
        partial=record(A,[0]); partial['reference_time']='2026-12-11T12:00:59Z'
        self.tick(record(B,[0,3]),partial)
        self.assertFalse(self.events)
    def test_equal_run_prefers_first_metadata_as_before(self):
        self.tick(record(A,[0,3,6]),record(A,[0]))
        self.assertEqual([x[2] for x in self.events],[when(A)+timedelta(hours=i) for i in (0,3,6)])
    def test_no_candidate_for_nonstandard_off_cycle(self):
        self.tick(record('2026-12-11T15:00',[0]),record(A,[0,3]))
        self.assertFalse(self.events)
