from copy import deepcopy
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import unittest
from world_contract import validate_candidate, public_receipt, REGION
now=datetime(2026,12,16,7,tzinfo=timezone.utc)
def model(run):
 return dict(run=run,resolutionDegrees=.25,source='fixture',frames=[dict(p=p,s=s,digest=sha256(f'{run}-{p}-{s}'.encode()).hexdigest()) for p in ('z500','z700','z850') for s in (6,12,18)])
def catalogs():
 a=dict(schema=1,region='world',geometry=deepcopy(REGION),models={'gfs':model('2026121518'),'ecmwf':model('2026121518')})
 b=deepcopy(a)
 b['models']['gfs']={**model('2026121600'),'previous':deepcopy(a['models']['gfs'])}
 return a,b
class Contract(unittest.TestCase):
 def test_scoped(self):
  a,b=catalogs()
  self.assertEqual(validate_candidate(a,b,'gfs',now)['images'],9)
 def test_tail_truncation(self):
  a,b=catalogs(); b['models']['gfs']['frames']=[r for r in b['models']['gfs']['frames'] if r['s']!=18]
  with self.assertRaisesRegex(ValueError,'lost'):validate_candidate(a,b,'gfs',now)
 def test_other_model(self):
  a,b=catalogs();b['models']['ecmwf']['source']='different'
  with self.assertRaisesRegex(ValueError,'unrelated'):validate_candidate(a,b,'gfs',now)
 def test_regional(self):
  a,b=catalogs();b['region']='eu-caspian-v2'
  with self.assertRaisesRegex(ValueError,'catalogue'):validate_candidate(a,b,'gfs',now)
 def test_rollback_must_match(self):
  a,b=catalogs();b['models']['gfs']['previous']['frames'][0]['digest']='f'*64
  with self.assertRaisesRegex(ValueError,'archive'):validate_candidate(a,b,'gfs',now)
 def test_public_receipt(self):
  _,b=catalogs();s=b['models']['gfs'];t=datetime.strptime(s['run'],'%Y%m%d%H')
  rec=[dict(f,model='gfs',run=s['run'],valid=(t+timedelta(hours=f['s'])).strftime('%Y%m%d%H'),size=[2880,1440],format='WEBP') for f in s['frames']]
  self.assertEqual(public_receipt('gfs',s,rec,now),9)
  with self.assertRaisesRegex(ValueError,'incomplete'):public_receipt('gfs',s,rec[1:],now)
  rec[0]['digest']='0'*64
  with self.assertRaisesRegex(ValueError,'mismatch'):public_receipt('gfs',s,rec,now)
