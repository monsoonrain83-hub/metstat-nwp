from pathlib import Path
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import unittest,json,tempfile
from release_supervisor import dispatchable
import stage_queue as q
NOW=datetime(2026,12,11,6,20,tzinfo=timezone.utc)
WAIT={'aifs-reviewed-production.yml':{'state':'completed'}}
w={'cycle':'2026121100','source_verified':True,'horizon_complete':True}
class Supervisor(unittest.TestCase):
 @classmethod
 def setUpClass(c):
  # Deterministic reproduction of old complete badges versus current source cycles.
  names={'aifsw':('2026120900','daily'), 'aigfsw':('2026120900','daily'), 'arpegew':('2026120806','daily'),
    'jmag':('2026120800','daily'),'nasa':('2026101300','monthly'),'ecwk':('2026120900','weekly'),
    'iri':('2026110100','seasonal'),'gfs':('2026121100','daily')}
  models={m:{'run':r,'status':'complete','info':{'tclass':k}} for m,(r,k) in names.items()}
  # Verify both old age and the independent physical coverage check with exact registered leads.
  from release_supervisor import TERMINAL, PRODUCT_START, cycle
  items=[dict(m=m,p=p,r='world',s=h,v=(cycle(names[m][0])+timedelta(hours=h)).strftime('%Y%m%d%H'))
         for m,H in TERMINAL.items() for p,K in PRODUCT_START.items() for h in range(K,H+1,6)]
  c.cat={'models':models,'items':items}
 def test_catalog_covers_all_families_without_automatic_success(self):
  x=dispatchable(self.cat,{}, {},NOW)
  self.assertEqual(x['model_count'],8)
  self.assertTrue({'daily','weekly','monthly','seasonal'}<=set(x['periods']))
  self.assertTrue(all(x['models'][m]['live_status']=='stale_on_site' for m in ('aifsw','aigfsw','arpegew','jmag')))
  self.assertFalse(x['production_dispatches'])
 def test_source_ready_without_publisher_produces_no_dispatch(self):
  x=dispatchable(self.cat,{'aigfsw':w},WAIT,NOW)
  self.assertEqual(x['models']['aigfsw']['next'],'verify_or_restore_publisher_route')
  self.assertFalse(x['stage_plan'])
 def test_only_candidate_for_exact_new_when_idle(self):
  s=dispatchable(self.cat,{'aifsw':w},WAIT,NOW)
  self.assertEqual(s['stage_plan'][0]['action'],'candidate_stage_only')
  self.assertFalse(s['stage_plan'][0]['live_action'])
  incomplete=dict(w,horizon_complete=False)
  self.assertFalse(dispatchable(self.cat,{'aifsw':incomplete},WAIT,NOW)['stage_plan'])
 def test_running_worker_or_uncertain_history_does_not_launch_duplicate(self):
  for state,desired in (('in_progress','hold_existing_worker'),('unknown','hold_until_worker_history_verified')):
   row=dispatchable(self.cat,{'aifsw':w},{'aifs-reviewed-production.yml':{'state':state}},NOW)
   self.assertEqual(row['stage_plan'][0]['action'],desired)
 def test_same_cycle_queued_or_future_is_not_staged(self):
  l={'aifs-reviewed-production.yml':{'state':'completed','planned_keys':['aifsw:2026121100']}}
  row=dispatchable(self.cat,{'aifsw':w},l,NOW)
  self.assertEqual(row['stage_plan'][0]['action'],'hold_same_cycle_already_in_queue')
  self.assertFalse(dispatchable(self.cat,{'aifsw':dict(w,cycle='2026121112')},WAIT,NOW)['stage_plan'])
 def test_registered_current_requires_actual_frames(self):
  s=dict(w,cycle=self.cat['models']['aifsw']['run'])
  x=dispatchable(self.cat,{'aifsw':s},WAIT,NOW)
  self.assertFalse(x['models']['aifsw']['on_site_tested'])
  s.update(public_frames={'cycle':s['cycle'],'valid':9,'expected':9})
  x=dispatchable(self.cat,{'aifsw':s},WAIT,NOW)
  self.assertTrue(x['models']['aifsw']['on_site_tested'])
  self.assertEqual(x['models']['aifsw']['live_status'],'stale_on_site')
 def test_durable_queue_deduplicates_for_multiple_calls(self):
  x=dispatchable(self.cat,{'aifsw':w},WAIT,NOW)
  with tempfile.TemporaryDirectory() as d:
   f=Path(d)/'queue.sqlite'
   q.accept_stage_plan(f,x);q.accept_stage_plan(f,x)
   route=x['stage_plan'][0]['workflow']
   a=q.lease_one(f,route,'first',NOW)
   self.assertEqual(a['cycle'],w['cycle'])
   self.assertIsNone(q.lease_one(f,route,'another',NOW))
   q.finish(f,a,'validated',NOW)
   q.accept_stage_plan(f,x)
   self.assertIsNone(q.lease_one(f,route,'another',NOW))
 def test_expired_lease_requires_review_and_does_not_publish(self):
  x=dispatchable(self.cat,{'aifsw':w},WAIT,NOW)
  with tempfile.TemporaryDirectory() as d:
   f=Path(d)/'queue.sqlite';q.accept_stage_plan(f,x)
   route=x['stage_plan'][0]['workflow']
   a=q.lease_one(f,route,'first',NOW)
   after=NOW+timedelta(minutes=22)
   self.assertIsNone(q.lease_one(f,route,'another',after))
   with self.assertRaises(ValueError):q.finish(f,a,'validated',after)
   with self.assertRaises(ValueError):q.finish(f,a,'published',NOW)
if __name__=='__main__':unittest.main(verbosity=2)
