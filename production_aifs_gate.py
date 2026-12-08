"""Determine when the installed, pinned AIFS publisher can safely run."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json, os, re
from urllib.error import HTTPError, URLError
from urllib.request import Request,urlopen

UTC=timezone.utc
SOURCE="https://openmeteo.s3.amazonaws.com/data_spatial/ecmwf_aifs025_single/latest.json"
CATALOG="https://wtafkik.ir/online/model_catalog.php"
LEADS=(6,12,18,24)
PUBLISH_ROWS={("p6",h) for h in LEADS}|{("pacc",h) for h in LEADS}|{("p24",24)}

def parse_utc(s):
    if not isinstance(s,str): raise ValueError("expected time string")
    x=datetime.fromisoformat(s)
    return (x.replace(tzinfo=UTC) if x.tzinfo is None else x.astimezone(UTC))

def read(url,limit):
    with urlopen(Request(url,headers={"Cache-Control":"no-cache","User-Agent":"MetStat-AIFS-readiness/1.0"}),timeout=12) as r:
        b=r.read(limit+1)
    if len(b)>limit:raise ValueError("unexpected response size")
    return b

def candidate(meta,now):
    if meta.get("completed") is not True:return None
    run=parse_utc(meta["reference_time"])
    if run.hour not in (0,6,12,18) or run.minute or run.second or run.microsecond:return None
    age=now-run
    if age<timedelta(0) or age>timedelta(hours=36):return None
    raw=meta["valid_times"]
    if not isinstance(raw,list) or len(raw)>500 or not raw:return None
    valid=[parse_utc(x) for x in raw]
    if len(valid)!=len(set(valid)):return None
    if not {run+timedelta(hours=h) for h in (0,)+LEADS}<=set(valid):return None
    return run

def official_precipitation(run, lead, reader=read):
    token=run.strftime("%Y%m%d%H")
    day,hour=token[:8],token[-2:]
    url=f"https://data.ecmwf.int/forecasts/{day}/{hour}z/aifs-single/0p25/oper/{token}0000-{lead}h-oper-fc.index"
    try:
        for line in reader(url,500000).splitlines():
            d=json.loads(line)
            if(d.get("param")=="tp" and d.get("levtype")=="sfc"
               and str(d.get("date"))==day and str(d.get("time")).zfill(4)==hour+"00"
               and str(d.get("step"))==str(lead)
               and type(d.get("_offset")) is int and d["_offset"]>=0
               and type(d.get("_length")) is int and d["_length"]>16):
                return True
    except (HTTPError,URLError,OSError,ValueError,TypeError):
        return False
    return False

def decide(meta,cat,now,probe):
    run=candidate(meta,now)
    if run is None:return False,"source_not_ready",""
    rid=run.strftime("%Y%m%d%H")
    old=cat["models"].get("aifsw",{}).get("run")
    if old is not None and (not isinstance(old,str) or not re.fullmatch(r"\d{10}",old)):
        return False,"catalog_run_invalid",rid
    if old and old>rid:return False,"catalog_is_newer",rid
    if old==rid:
        seen=set()
        for x in cat["items"]:
            if x.get("m")!="aifsw" or x.get("r")!="world" or x.get("run",rid)!=rid:continue
            h=x.get("s"); p=x.get("p")
            if type(h) is int and (p,h) in PUBLISH_ROWS and (run+timedelta(hours=h)).strftime("%Y%m%d%H")==x.get("v"):
                seen.add((p,h))
        if PUBLISH_ROWS<=seen:return False,"approved_products_already_published",rid
        # Only the existing reviewed worker may write; never dispatch an
        # alternate repair worker against an already visible partial cycle here.
        return False,"same_cycle_requires_repair_review",rid
    with ThreadPoolExecutor(4) as p:
        ok=list(p.map(lambda h:probe(run,h),LEADS))
    if not all(ok):return False,"official_exact_cycle_precip_not_ready",rid
    return True,"new_exact_cycle_has_both_sources",rid

def main():
    now=datetime.now(UTC)
    try:
        with ThreadPoolExecutor(2) as p:
            src=p.submit(read,SOURCE,1500000)
            cat=p.submit(read,CATALOG+"?aifs_gate="+str(int(now.timestamp())),24000000)
            out=decide(json.loads(src.result()),json.loads(cat.result()),now,official_precipitation)
    except (OSError,ValueError,TypeError,AttributeError,KeyError):
        out=(False,"readiness_evidence_unavailable","")
    ok,reason,run=out
    print(f"AIFS gate: {reason} cycle={run or 'none'}",flush=True)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:
            f.write(f"ready={str(ok).lower()}\ncycle={run}\nreason={reason}\n")
if __name__=="__main__":main()
