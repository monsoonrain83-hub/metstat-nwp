import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
import tempfile
from seasonal_versioned_pack import INDEX,METHOD,ChangeDetected, advance_pair,read_json,build,encode_manifest
from sfc_daily_pair_review import stage,validate_site,browser_pair
from seasonal_pair_local_store import LocalStageStore

NOW=datetime(2026,12,13,5,11,tzinfo=timezone.utc)
def fixture(value=1,issued=None,minute=10):
 issue=issued or datetime(2026,12,8,5,11,tzinfo=timezone.utc)
 out={}
 for par in ('prcp','tmean'):
  pts=[dict(lat=30+n,lon=50,mean=value,c=value,mem=[value]*10,mu=40,skill=.25,name=f'fixture-{n}',src='era') for n in range(5)]
  x=dict(ver=3,input_method=METHOD,par=par,tNow=1052,issued=issue.isoformat(),
         built=NOW.replace(minute=minute).isoformat(),T=[dict(t=i,pts=pts) for i in range(1053,1058)],
         keys=['PDO'],F={'PDO':{'L':1049}})
  out[par]=json.dumps(x).encode()
 return out

class Store:
 def __init__(self):
  self.data={};self.events=[]
  init,manifest=build(fixture(value=1,minute=0),NOW)
  self.data.update(init); self.data[INDEX]=encode_manifest(manifest)
  self.old=self.data[INDEX]
 def read(self,name):return self.data.get(name)
 def write(self,name,raw):
  assert name not in self.data and name!=INDEX
  self.data[name]=raw;self.events.append(('write',name))
 def cas(self,name,before,after):
  self.events.append(('cas',name))
  if self.data.get(name)!=before:return False
  self.data[name]=after;return True
 def release(self,packs,source=lambda _m: None):
  return advance_pair(packs,NOW,read=self.read,write_immutable=self.write,compare_and_swap=self.cas,verify_source=source)

class Daily(unittest.TestCase):
 def test_accept_both_then_switch_pointer(self):
  box=Store()
  manifest=box.release(fixture(value=2))
  self.assertEqual(box.data[INDEX],encode_manifest(manifest))
  self.assertEqual([x[0] for x in box.events],['write','write','cas'])
  self.assertEqual(len(box.data),5) # Two old, two new, one pointer.
 def test_second_upload_failure_keeps_active_pointer(self):
  box=Store();orig=box.write
  def fail_second(n,raw):
   if len(box.events):raise OSError('fixture transport interrupted')
   orig(n,raw)
  box.write=fail_second
  with self.assertRaises(OSError):box.release(fixture(value=2))
  self.assertEqual(box.read(INDEX),box.old)
  self.assertFalse(any(e[0]=='cas' for e in box.events))
 def test_corrupt_readback_does_not_switch(self):
  box=Store();orig=box.write
  def corrupt(n,raw):
   orig(n,raw)
   if 'tmean' in n:box.data[n]+=b' '
  box.write=corrupt
  with self.assertRaises(ValueError):box.release(fixture(value=2))
  self.assertEqual(box.read(INDEX),box.old)
 def test_source_advancing_mid_stage_does_not_switch(self):
  box=Store();hits=[]
  def source(m):
   if hits:raise ChangeDetected('Synthetic new issues')
   hits.append(m['issued'])
  with self.assertRaises(ChangeDetected):box.release(fixture(value=2),source)
  self.assertEqual(box.read(INDEX),box.old)
 def test_concurrent_pointer_survives(self):
  box=Store();hits=[];new=b'{"different":"writer"}'
  def source(_):
   if hits:box.data[INDEX]=new
   hits.append(1)
  with self.assertRaises(ChangeDetected):box.release(fixture(value=2),source)
  self.assertEqual(box.read(INDEX),new)
 def test_never_publish_partial_or_different_issue(self):
  box=Store();pair=fixture(value=2)
  with self.assertRaises(KeyError):box.release({'prcp':pair['prcp']})
  a=fixture(2,issued=datetime(2026,12,9,1,0,tzinfo=timezone.utc))
  with self.assertRaises(ValueError):box.release({'prcp':pair['prcp'],'tmean':a['tmean']})
  self.assertEqual(box.events,[])
 def test_matching_retry_is_idempotent(self):
  box=Store();pair=fixture(value=2)
  first=box.release(pair)
  count=len(box.events)
  self.assertEqual(box.release(pair),first)
  self.assertEqual(len(box.events),count)
 def test_older_same_issue_build_cannot_replace_a_newer_one(self):
  box=Store()
  box.release(fixture(value=2,minute=11));before=box.read(INDEX)
  with self.assertRaisesRegex(ChangeDetected,'same-issue'):box.release(fixture(value=3,minute=6))
  self.assertEqual(box.read(INDEX),before)
 def test_review_stages_neither_file_if_one_is_invalid(self):
  with tempfile.TemporaryDirectory() as tmp:
   out=Path(tmp)/'review'
   pair=fixture()
   with self.assertRaises(KeyError):stage({'prcp':pair['prcp']},out,now=NOW)
   self.assertFalse(out.exists())
   stage(pair,out,now=NOW)
   self.assertEqual(len(list(out.iterdir())),4)
   self.assertFalse(read_json((out/'stage_receipt.json').read_bytes())['publisher_enabled'])
 def test_atomic_pointer_with_two_concurrent_local_writers(self):
  with tempfile.TemporaryDirectory() as tmp:
   fs=LocalStageStore(tmp)
   barrier=Barrier(2)
   def writer(number):
    hits=0
    def check(_):
     nonlocal hits
     hits+=1
     if hits==2: barrier.wait(timeout=5)
    try:
     return advance_pair(fixture(value=number),NOW,read=fs.read,
       write_immutable=fs.write_immutable,compare_and_swap=fs.compare_and_swap,verify_source=check)
    except ChangeDetected:
     return None
   with ThreadPoolExecutor(max_workers=2) as pool:
    result=list(pool.map(writer,(2,3)))
   [winner]=[x for x in result if x]
   self.assertEqual(fs.read(INDEX),encode_manifest(winner))
   for f in winner['packs'].values():
    self.assertTrue(fs.read(f['name']))
 def test_insecure_or_authenticated_site_rejected(self):
  with self.assertRaises(ValueError):validate_site('http://example.test')
  with self.assertRaises(ValueError):validate_site('https://u:p@example.test')
 def test_old_renderer_does_not_train(self):
  actual_steps=[]
  class Fake:
   ok=True;url='https://example.test/index.html'
   def __enter__(self):return self
   def __exit__(self,*args):pass
   @property
   def chromium(self):return self
   def launch(self):return self
   def new_page(self,**_):return self
   def set_default_timeout(self,*_):pass
   def route(self,*_):pass
   def goto(self,*_,**__):return self
   def wait_for_function(self,*_,**__):pass
   def evaluate(self,v,*_):actual_steps.append(v);return None
   def close(self):pass
  with self.assertRaisesRegex(ValueError,'not the reviewed calendar method'):
   browser_pair('https://example.test',bootstrap=Fake)
  self.assertEqual(len(actual_steps),1)

if __name__=='__main__':unittest.main()
