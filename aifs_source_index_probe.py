#!/usr/bin/env python3
"""Verify source-side readiness for one AIFS cycle; make no publication changes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

BASE = "https://data.ecmwf.int/forecasts"

def cycle_time(run):
    if len(run)!=10 or not run.isdecimal():
        raise ValueError("Cycle must be YYYYMMDDHH (UTC)")
    t=datetime.strptime(run,"%Y%m%d%H")
    if t.hour not in (0,6,12,18):
        raise ValueError("AIFS cycle hour must be 00, 06, 12 or 18")
    return t

def validate_index(body,run,lead):
    t=cycle_time(run)
    found=set()
    for line in body.splitlines():
        if not line.strip():continue
        r=json.loads(line)
        if (str(r.get("date"))!=t.strftime("%Y%m%d")
            or str(r.get("time")).zfill(4)!=t.strftime("%H%M")
            or str(r.get("step"))!=str(lead)):
            raise ValueError("index contains another cycle or lead")
        offset,length=r.get("_offset"),r.get("_length")
        if type(offset) is not int or offset<0 or type(length) is not int or length<16:
            raise ValueError("invalid GRIB byte range")
        if r.get("levtype")=="sfc" and r.get("param") in ("tp","2t","sf"):
            found.add(r["param"])
        elif r.get("levtype")=="pl" and str(r.get("levelist"))=="500" and r.get("param") in ("z","gh"):
            found.add("z500")
    return found

def check(run,lead):
    t=cycle_time(run); day=t.strftime("%Y%m%d"); hour=t.strftime("%H")
    url=f"{BASE}/{day}/{hour}z/aifs-single/0p25/oper/{run}0000-{lead}h-oper-fc.index"
    try:
        with urlopen(url,timeout=12) as resp:
            body=resp.read(500001)
        if len(body)>500000:raise ValueError("unexpected index size")
        found=validate_index(body,run,lead)
        required={"tp","2t","sf","z500"}
        return dict(lead=lead,status="index_verified" if required<=found else "fields_missing",
                    missing=sorted(required-found),url=url)
    except HTTPError as e:
        return dict(lead=lead,status="source_not_visible" if e.code==404 else "source_http_error",http=e.code,url=url)
    except (URLError,ValueError,TimeoutError) as e:
        return dict(lead=lead,status="probe_failed",error=type(e).__name__,url=url)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run")
    p.add_argument("--full",action="store_true")
    a=p.parse_args()
    cycle_time(a.run)
    leads=range(6,361,6) if a.full else (6,24,144,360)
    with ThreadPoolExecutor(4) as ex:
        evidence=list(ex.map(lambda lead: check(a.run,lead),leads))
    print(json.dumps(dict(cycle=a.run,mode="metadata-only",full=a.full,results=evidence),indent=2))
