import unittest
from datetime import datetime,timezone
from model_freshness import audit, complete_run, expected_valid, LEADS, parse_run, RULES
class TestModelFreshness(unittest.TestCase):
 def sample(self):
  models={};items=[]
  for name,(age,params,wf) in RULES.items():
   models[name]={'run':'2026112100','done':sum(params.values()),'status':'complete'}
   for p,n in params.items():
    for i in LEADS.get(name,range(n)):
     items.append({'m':name,'r':'me','run':'2026112100','p':p,'s':i,'v':expected_valid(name,parse_run('2026112100'),i)})
  return {'models':models,'items':items}
 def test_healthy_manifest(self):
  report=audit(self.sample(),datetime(2026,11,21,18,tzinfo=timezone.utc))
  self.assertTrue(report['healthy'])
  self.assertEqual(report['suggested_workflow_dispatches'],[])
 def test_real_host_v2_items_have_no_run_property(self):
  s=self.sample()
  for x in s['items']:x.pop('run',None)
  result=audit(s,datetime(2026,11,21,18,tzinfo=timezone.utc))
  self.assertTrue(result['healthy'])
  self.assertEqual(result['models']['ecwk']['variable_counts']['wta'],4)
 def test_missing_parameter_triggers_correct_workflow(self):
  s=self.sample();s['items']=[x for x in s['items'] if not (x['m']=='ecwk' and x['p']=='wpa')]
  r=audit(s,datetime(2026,11,21,18,tzinfo=timezone.utc))
  self.assertIn('wk.yml',r['suggested_workflow_dispatches'])
  self.assertIn('wpa',r['models']['ecwk']['gaps'])
  self.assertNotIn('seas5.yml',r['suggested_workflow_dispatches'])
 def test_old_and_partial_cycles_fail(self):
  s=self.sample();s['models']['ec46c']['run']='2026100100'
  s['models']['ecmwfseas']['status']='downloading'
  r=audit(s,datetime(2026,11,21,18,tzinfo=timezone.utc))
  self.assertIn('ec46.yml',r['suggested_workflow_dispatches'])
  self.assertIn('seas5.yml',r['suggested_workflow_dispatches'])
 def test_duplicate_weather_frames_and_wrong_regions_do_not_count(self):
  s=self.sample()
  m=s['models']['ec46c']['run']
  target=next(x for x in s['items'] if x['m']=='ec46c' and x['p']=='ptot' and x['s']==1080)
  s['items'].remove(target)
  s['items'] += [dict(target,r='iran'),dict(target,run='2026112000'),dict(target,v=m)]
  s['items'] += [dict(x) for x in s['items'] if x['m']=='ec46c' and x['p']=='ptot']
  r=audit(s,datetime(2026,11,21,18,tzinfo=timezone.utc))
  self.assertEqual(r['models']['ec46c']['missing_leads'],{'ptot':[1080]})
  self.assertEqual(r['suggested_workflow_dispatches'],['ec46.yml'])
 def test_seasonal_summary_does_not_hide_missing_month_after_year_boundary(self):
  s=self.sample(); k='ecmwfseas'
  self.assertEqual(complete_run(s,k),'2026112100')
  x=next(x for x in s['items'] if x['m']==k and x['p']=='lrpa' and x['s']==2)
  self.assertEqual(x['v'],'2027010100')
  x['v']='2026120100'
  self.assertIsNone(complete_run(s,k))
  self.assertEqual(audit(s,datetime(2026,11,21,18,tzinfo=timezone.utc))['models'][k]['missing_leads'],{'lrpa':[2]})
 def test_weekly_absolute_needs_all_six_windows_for_both_fields(self):
  s=self.sample()
  s['items']=[x for x in s['items'] if not (x['m']=='ecwkabs' and x['s']==1008)]
  r=audit(s,datetime(2026,11,21,18,tzinfo=timezone.utc))
  self.assertEqual(r['models']['ecwkabs']['missing_leads'],{'wp7':[1008], 'wtm':[1008]})
 def test_invalid_catalog_does_not_dispatch(self):
  with self.assertRaises(ValueError):
   audit({'models':{},'items':[]})
 def test_future_cycle_is_flagged_not_dispatched(self):
  s=self.sample(); s['models']['ec46m']['run']='2026112300'
  r=audit(s,datetime(2026,11,21,18,tzinfo=timezone.utc))
  self.assertFalse(r['healthy'])
  self.assertIn('future_run',r['models']['ec46m']['problems'])
  self.assertNotIn('ec46.yml',r['suggested_workflow_dispatches'])
if __name__=='__main__':unittest.main()
