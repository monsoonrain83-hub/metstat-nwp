from datetime import datetime,timedelta,timezone
import unittest,json
from production_aifs_gate import decide,official_precipitation,PUBLISH_ROWS
RUN=datetime(2026,12,8,0,tzinfo=timezone.utc)
class Gate(unittest.TestCase):
    def setUp(self):
        self.now=RUN+timedelta(hours=5)
        self.src=dict(completed=True,reference_time=RUN.isoformat(),valid_times=[(RUN+timedelta(hours=h)).isoformat() for h in range(0,25,6)])
        self.cat=dict(models={"aifsw":{"run":"2026120718"}},items=[])
        self.probes=[]
    def probe(self,r,h):self.probes.append((r,h));return True
    def d(self):return decide(self.src,self.cat,self.now,self.probe)
    def test_ready(self):
        self.assertEqual(self.d(),(True,"new_exact_cycle_has_both_sources","2026120800"))
        self.assertEqual(sorted(h for _,h in self.probes),[6,12,18,24])
    def test_no_old_promotion(self):
        self.cat["models"]["aifsw"]["run"]="2026120806"
        self.assertEqual(self.d()[1],"catalog_is_newer")
        self.assertEqual(self.probes,[])
    def test_closed_when_partial(self):
        self.src["valid_times"].pop()
        self.assertEqual(self.d()[1],"source_not_ready")
    def test_not_complete(self):
        self.src["completed"]=False
        self.assertFalse(self.d()[0])
    def test_no_same_run_overwrite(self):
        self.cat["models"]["aifsw"]["run"]="2026120800"
        self.assertEqual(self.d()[1],"same_cycle_requires_repair_review")
    def test_equivalent_already_complete(self):
        self.cat["models"]["aifsw"]["run"]="2026120800"
        self.cat["items"]=[dict(m="aifsw",r="world",p=p,s=h,v=(RUN+timedelta(hours=h)).strftime("%Y%m%d%H")) for p,h in PUBLISH_ROWS]
        self.assertEqual(self.d()[1],"approved_products_already_published")
    def test_official_date_checked(self):
        base=dict(param="tp",levtype="sfc",date="20261208",time="0000",step="24",_offset=1,_length=50)
        self.assertTrue(official_precipitation(RUN,24,lambda *_:json.dumps(base).encode()))
        self.assertFalse(official_precipitation(RUN,24,lambda *_:json.dumps(base|{"date":"20261207"}).encode()))
    def test_no_official_no_release(self):
        self.assertEqual(decide(self.src,self.cat,self.now,lambda r,h:h!=24)[1],"official_exact_cycle_precip_not_ready")
