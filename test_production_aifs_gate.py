from datetime import datetime,timedelta,timezone
import unittest,json
from hashlib import sha256
from production_aifs_gate import decide,official_precipitation,PUBLISH_ROWS,verify_rasters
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
    def test_official_404_is_wait_but_503_is_error(self):
        from urllib.error import HTTPError
        for status in (404,503):
            def reader(*_):
                raise HTTPError("https://example.invalid",status,"",{},None)
            if status==404:
                self.assertFalse(official_precipitation(RUN,6,reader))
            else:
                with self.assertRaises(HTTPError):
                    official_precipitation(RUN,6,reader)
    def test_verify_rejects_green_worker_with_older_catalog(self):
        from production_aifs_gate import verify_catalog
        self.assertEqual(verify_catalog(self.cat,RUN,self.now),(False,"host_still_serving_older_cycle"))
    def test_verify_requires_all_distinct_approved_rows_for_same_run(self):
        from production_aifs_gate import verify_catalog
        self.cat["models"]["aifsw"]["run"]="2026120800"
        rows=[dict(m="aifsw",r="world",p=p,s=h,v=(RUN+timedelta(hours=h)).strftime("%Y%m%d%H")) for p,h in PUBLISH_ROWS]
        self.cat["items"]=rows[:-1]+[rows[0],dict(rows[-1],run="2026120718")]
        self.assertEqual(verify_catalog(self.cat,RUN,self.now),(False,"host_catalog_missing_approved_products"))
        self.cat["items"].append(rows[-1])
        self.assertTrue(verify_catalog(self.cat,RUN,self.now)[0])
    def test_verify_never_accepts_future_cycle(self):
        from production_aifs_gate import verify_catalog
        self.cat["models"]["aifsw"]["run"]="2026120806"
        self.assertEqual(verify_catalog(self.cat,RUN,self.now),(False,"host_catalog_future_cycle"))
    def test_verify_returns_failure_when_catalog_is_unreachable(self):
        from production_aifs_gate import verify_live
        def reader(*_):raise TimeoutError("fixture")
        self.assertEqual(verify_live("2026120800",reader=reader,sleep=lambda _:None),1)
    def raster_fixture(self):
        # Unit-test the header and hash contract without a raster codec dependency.
        payload=b"RIFF"+(18).to_bytes(4,"little")+b"WEBPVP8L"+(5).to_bytes(4,"little")
        payload+=b"\x2f"+((1440-1)|((721-1)<<14)).to_bytes(4,"little")+b"\0"
        rows=[]
        for product,h in PUBLISH_ROWS:
            rows.append(dict(m="aifsw",r="world",p=product,s=h,x="webp",g={"sha256":sha256(payload).hexdigest()},
                             v=(RUN+timedelta(hours=h)).strftime("%Y%m%d%H")))
        return {"items": rows},payload
    def test_nine_exact_public_file_hashes(self):
        cat,payload=self.raster_fixture()
        urls=[]
        def reader(url,limit):
            urls.append(url)
            return payload
        self.assertTrue(verify_rasters(cat,"2026120800",reader))
        self.assertEqual(len(set(urls)),9)
        self.assertTrue(all("/aifsw/2026120800/world/" in u for u in urls))
    def test_catalog_row_alone_is_not_publication(self):
        cat,payload=self.raster_fixture()
        self.assertFalse(verify_rasters(cat,"2026120800",lambda *_: b"<html>Unavailable</html>"))
        self.assertFalse(verify_rasters(cat,"2026120800",lambda *_: payload[:-1]+b"\x01"))
        self.assertFalse(verify_rasters({"items":cat["items"][:-1]},"2026120800",lambda *_:payload))
    def test_conflicting_catalog_hash_is_rejected(self):
        cat,payload=self.raster_fixture()
        cat["items"].append(cat["items"][0]|{"g":{"sha256":"0"*64}})
        self.assertFalse(verify_rasters(cat,"2026120800",lambda *_:payload))

