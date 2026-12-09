"""Run offline. Exercises exact MscGemSource methods with fixture transport."""
from __future__ import annotations
import ast,io,json,re
from datetime import datetime,timedelta,timezone
from pathlib import Path
import unittest

import numpy as np
from icon_end_gate import REGIONS,inspect_pacc_completion

RUN=datetime(2026,12,9,12,tzinfo=timezone.utc)
RID="2026120912"
PRIMARY="Precip-Accum_Sfc"
FIELD_NAMESPACE={"MscGemSource","OfficialBase","decode_regular","_ec","_k2c"}


class TestSourceBase:
    """Narrow source window with no Open-Meteo fallback."""
    def __init__(self, _dom: str, _fs: object) -> None:
        self.ny,self.nx=1201,2400
        self.j0,self.j1=770,835
        self.i0,self.i1=1510,1588


def bind_source(source: Path, listing: list[str], grids: dict[int,bytes], decoder=None) -> tuple:
    """Run the production methods with an explicit allowlisted fixture transport."""
    m=ast.parse(source.read_text(encoding="utf-8"))
    tree=ast.Module(body=[n for n in m.body if getattr(n,"name",None) in FIELD_NAMESPACE],type_ignores=[])
    file_gets=[]
    def pull(url: str) -> bytes | None:
        file_gets.append(url)
        match=re.search(r'/([0-9]{3})/20261209T12Z_MSC_GDPS_Precip-Accum_Sfc_LatLon0\.15_PT\1H\.grib2$',url)
        return grids.get(int(match[1])) if match else None
    env=dict(S3Source=TestSourceBase, _OFF_FAIL=[0], OFFICIAL_ON=[True],
             np=np,re=re,log=lambda *_:None, datetime=datetime,timedelta=timedelta,UTC=timezone.utc,
             http_list=lambda _url:listing,http_bytes=pull)
    exec(compile(tree,str(source),"exec"),env)
    if decoder is not None:
        env["decode_regular"]=decoder
    s=env["MscGemSource"]("cmc_gem_gdps_15km",None)
    s._dir="https://dd.weather.gc.ca/20261209/WXO-DD/model_gdps/15km/12/"
    s._steps={0:1,1:1,2:1,3:1,6:1}
    return s,file_gets


class GemSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.leaf=Path(__file__).parent
        self.source=self.leaf/"nwp_maps.py"
        self.n0=["20261209T12Z_MSC_GDPS_ConvectivePrecip-Accum_Sfc_LatLon0.15_PT000H.grib2"]
        self.decode=lambda raw,**_kwargs:(np.broadcast_to(np.float32(raw.decode()),(1201,2400)), "kg m**-2")

    def read(self,s,step: int) -> dict:
        return s.read(RUN,RUN+timedelta(hours=step),["precipitation"])

    def test_no_zero_forecast_does_not_hide_positive_precip(self) -> None:
        s,log=bind_source(self.source,self.n0,{1:b"0.5",2:b"0.8",3:b"1.5"},self.decode)
        self.assertNotIn("precipitation",self.read(s,0))
        for step,expected in ((1,0.5),(2,0.3),(3,0.7)):
            fields=self.read(s,step)
            np.testing.assert_allclose(fields["precipitation"],expected,atol=1e-6)
        self.assertFalse(any("PT000H.grib2" in x for x in log))
        self.assertTrue(all(PRIMARY in x for x in log))

    def test_exact_total_not_rolling_prefix(self) -> None:
        rolling="20261209T12Z_MSC_GDPS_Precip-Accum1h_Sfc_LatLon0.15_PT000H.grib2"
        s,log=bind_source(self.source,[rolling],{1:b"0.6"},self.decode)
        fields=self.read(s,1)
        np.testing.assert_allclose(fields["_cum_precip"],0.6)
        self.assertEqual(len(log),1);self.assertIn(PRIMARY,log[0]);self.assertNotIn("Accum1h",log[0])

    def test_missing_prior_interval_is_not_invented(self) -> None:
        s,_=bind_source(self.source,self.n0,{3:b"1.5"},self.decode)
        self.assertNotIn("precipitation",self.read(s,3))

    def test_official_total_used_for_long_horizon(self) -> None:
        s,_=bind_source(self.source,self.n0,{3:b"1.5",6:b"2.25"},self.decode)
        f=self.read(s,6)
        np.testing.assert_allclose(f["precipitation"],0.75)
        np.testing.assert_allclose(f["_cum_precip"],2.25)


class GemCompletionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cat=dict(models={"gem":{"run":RID,"status":"complete"}},items=[
            dict(r=r,m="gem",p=p,s=t,v=(RUN+timedelta(hours=t)).strftime("%Y%m%d%H"))
            for r in REGIONS for p,start in (("p6",6),("p24",24),("pacc",6))
            for t in range(start,241,6)])
    def check(self,reg=REGIONS) -> tuple:
        return inspect_pacc_completion("https://example.test","gem",RID,reg,
            get=lambda _req,timeout:io.BytesIO(json.dumps(self.cat).encode()))
    def test_complete(self) -> None:
        self.assertEqual(len(self.cat["items"]),351)
        self.assertTrue(self.check()[0])
    def test_no_rain_even_when_marked_complete(self) -> None:
        self.cat["items"]=[]
        self.assertFalse(self.check()[0])
        self.assertIn("fars/pacc",self.check()[1])
    def test_interior_and_wrong_time(self) -> None:
        t=next(x for x in self.cat["items"] if x["r"]=="fars" and x["p"]=="p24" and x["s"]==120)
        t["v"]="2026120812"
        self.assertFalse(self.check()[0])
        self.assertIn("fars/p24:120",self.check()[1])
    def test_partial_region_or_prior_cycle(self) -> None:
        self.assertFalse(self.check(("fars",))[0])
        self.cat["models"]["gem"]["run"]="2026120900"
        self.assertFalse(self.check()[0])

if __name__=="__main__": unittest.main()
