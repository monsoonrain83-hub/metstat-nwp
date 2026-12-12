from pathlib import Path
from datetime import datetime,timedelta
from types import SimpleNamespace
import io, json, os, sys, unittest
P=Path(__file__).resolve().parents[1]
if (P/'candidate').exists(): sys.path.insert(0,str(P/'candidate'))
else: sys.path.insert(0,str(P))
from icon_end_gate import REGIONS, UKMO_START, missing_ukmo_coverage, inspect_ukmo_terminal,ukmo_exit_code
RUN="2026121200"
def rows():
    ref=datetime.strptime(RUN,'%Y%m%d%H')
    return [{'m':'ukmo','r':r,'p':p,'s':h,'v':(ref+timedelta(hours=h)).strftime('%Y%m%d%H')} for r in REGIONS for p,start in UKMO_START.items() for h in range(start,169,6)]
def item(r,p,h):
    return next(z for z in rows() if (z['r'],z['p'],z['s'])==(r,p,h))
def manifest():return {'models':{'ukmo':{'run':RUN,'status':'complete'}},'items':rows()}
def no_network(d):return lambda *args,**kwargs:io.BytesIO(json.dumps(d).encode())
class TestUKMO(unittest.TestCase):
    def test_complete(self):
        d=manifest()
        self.assertEqual(missing_ukmo_coverage(d,RUN),[])
        self.assertEqual(inspect_ukmo_terminal('https://fixture.invalid',RUN,REGIONS,no_network(d))[0],True)
    def test_green_bad_tail(self):
        d=manifest();d['items']=[z for z in d['items'] if z['s']!=168]
        self.assertEqual(len(missing_ukmo_coverage(d,RUN)),15)
        self.assertIn('+168h',inspect_ukmo_terminal('https://fixture.invalid',RUN,REGIONS,no_network(d))[1])
    def test_complete_tail_does_not_hide_midrange_gap(self):
        d=manifest();d['items'].remove(item('iran','p24',120))
        self.assertEqual(missing_ukmo_coverage(d,RUN),[('iran','p24',120)])
    def test_wrong_cycle(self):
        self.assertIsNone(missing_ukmo_coverage(manifest(),'2026121112'))
    def test_wrong_valid_time_and_integer(self):
        d=manifest();r=d['items'][0];r['v']='2026121100'
        d['items'][-1]['s']=True
        self.assertEqual(len(missing_ukmo_coverage(d,RUN)),2)
    def test_partial_job_no_finalize(self):
        self.assertEqual(inspect_ukmo_terminal('https://fixture.invalid',RUN,['fars'],no_network(manifest()))[0],False)
    def test_dedicated_failure_and_other_jobs(self):
        self.assertEqual(ukmo_exit_code(0,['ukmo'],True,None),4)
        self.assertEqual(ukmo_exit_code(0,['ukmo'],True,SimpleNamespace(ended=False)),4)
        self.assertEqual(ukmo_exit_code(0,['ukmo'],True,SimpleNamespace(ended=True)),0)
        self.assertEqual(ukmo_exit_code(0,['ukmo','gem'],True,None),0)
        self.assertEqual(ukmo_exit_code(0,['ukmo'],False,None),0)
    @unittest.skipUnless(os.environ.get('METSTAT_PUBLIC_CATALOG'),'Optional captured public catalog')
    def test_actual_catalog(self):
        d=json.loads(Path(os.environ['METSTAT_PUBLIC_CATALOG']).read_bytes())
        gaps=missing_ukmo_coverage(d,RUN)
        self.assertEqual(len(gaps),15)
        self.assertTrue(all(h==168 for _,_,h in gaps))
if __name__=='__main__':unittest.main(verbosity=2)
