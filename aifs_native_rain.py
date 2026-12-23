"""Read and validate cycle-pinned AIFS rain directly from ECMWF Open Data.

Staging only: no credentials and no host writes. Coordinates are returned
south-to-north and west-to-east. Only reported GRIB packing uncertainty may
justify zeroing a negative difference between cumulative endpoints.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import json
import math
import re

import numpy as np


def interval(first, last, first_error, last_error):
    """Return a physical increment and diagnostics, or reject the interval."""
    first, last = np.asarray(first, dtype=np.float64), np.asarray(last, dtype=np.float64)
    if first.shape != last.shape or not first.size or not (
        np.all(np.isfinite(first) & (first >= 0)) and
        np.all(np.isfinite(last) & (last >= 0))
    ):
        raise ValueError("missing or invalid cumulative endpoint")
    if any(not math.isfinite(e) or e < 0 for e in (first_error, last_error)):
        raise ValueError("invalid GRIB packing error")
    data = last - first
    error = first_error + last_error
    if not math.isfinite(error):
        raise ValueError("invalid combined GRIB packing error")
    if np.any(data < -error):
        raise ValueError(f"negative increment outside packing envelope: {float(data.min()):.8g} < {-error:.8g} mm")
    return np.maximum(data, 0), {"negative_cells": int(np.count_nonzero(data < 0)),
                                 "min_raw_mm": float(data.min()), "packing_bound_mm": error}


def get_endpoint(run, lead):
    import eccodes as ec
    import requests

    date, hour = run.strftime("%Y%m%d"), run.strftime("%H")
    url = (f"https://data.ecmwf.int/forecasts/{date}/{hour}z/aifs-single/0p25/oper/"
           f"{date}{hour}0000-{lead}h-oper-fc")
    for attempt in range(3):
        try:
            with requests.get(url+".index", timeout=(8, 18)) as r:
                r.raise_for_status()
                matches = [d for d in map(json.loads, r.text.splitlines())
                           if d.get("param") == "tp" and d.get("levtype") == "sfc"]
            row, = matches
            if (row["date"], row["time"], int(row["step"]), row["model"], row["stream"]) != (
                    date, hour+"00", lead, "aifs-single", "oper"):
                raise ValueError("incorrect official index identity")
            start, size = row["_offset"], row["_length"]
            if type(start) is not int or type(size) is not int or start < 0 or not 16 <= size <= 8_000_000:
                raise ValueError("invalid record range")
            end = start+size-1
            with requests.get(url+".grib2", headers={"Range": f"bytes={start}-{end}"},
                              stream=True, timeout=(8,18)) as r:
                r.raise_for_status()
                if r.status_code != 206 or not re.fullmatch(
                        rf"bytes {start}-{end}/[0-9]+", r.headers.get("Content-Range","")):
                    raise ValueError("server did not return the exact GRIB range")
                record = r.raw.read(size+1)
            if (len(record) != size or record[:4] != b"GRIB" or record[-4:] != b"7777" or
                    int.from_bytes(record[8:16], "big") != size):
                raise ValueError("corrupt GRIB range")
            break
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
            if attempt == 2 or (getattr(exc, "response", None) is not None and
                                exc.response.status_code in (401,403,404)):
                raise
    g = ec.codes_new_from_message(record)
    try:
        get = lambda k: ec.codes_get(g,k)
        identity = (get("shortName"),get("stepType"),get("dataDate"),get("dataTime"),
                    get("startStep"),get("endStep"),get("Ni"),get("Nj"),get("numberOfMissing"))
        if identity != ("tp","accum",int(date),int(hour)*100,0,lead,1440,721,0):
            raise ValueError(f"incorrect cumulative GRIB identity at +{lead}")
        scale = {"m":1000.,"kg m**-2":1.,"kg m-2":1.,"mm":1.}.get(get("units"))
        if scale is None:
            raise ValueError("unsupported GRIB rain unit")
        lat, lon = (ec.codes_get_array(g,k) for k in ("latitudes","longitudes"))
        yy = np.rint((lat+90)*4).astype(np.int64)
        xx = np.rint(((lon+180)%360)*4).astype(np.int64)%1440
        idx = yy*1440+xx
        if not (np.all((0<=yy)&(yy<721)) and np.unique(idx).size == idx.size == 721*1440 and
                np.allclose(lat, yy*.25-90, atol=1e-6, rtol=0) and
                np.allclose(((lon+180)%360-xx*.25+180)%360-180, 0, atol=1e-6, rtol=0)):
            raise ValueError("incorrect coordinate grid")
        arr = np.empty(idx.size)
        arr[idx] = ec.codes_get_values(g)*scale
        if get("packingType") not in ("grid_simple","grid_ccsds"):
            raise ValueError("unverified GRIB packing type")
        error = float(get("packingError"))*scale
        if not np.isfinite(arr).all() or np.any(arr < 0) or not math.isfinite(error) or error < 0:
            raise ValueError("invalid GRIB values or packingError")
        return arr.reshape(721,1440), error, hashlib.sha256(record).hexdigest()
    finally:
        ec.codes_release(g)


def audit(run, last):
    leads = list(range(6,last+1,6))
    with ThreadPoolExecutor(max_workers=6) as pool:
        work = {h:pool.submit(get_endpoint,run,h) for h in leads}
        totals = {0:(np.zeros((721,1440)),0.,None)}
        checked = []
        for h in leads:
            totals[h] = work.pop(h).result()
            for width in (6,24):
                if h < width:
                    continue
                lo,hi=totals[h-width],totals[h]
                _,report=interval(lo[0],hi[0],lo[1],hi[1])
                checked.append({"end":h,"start":h-width, "source_sha256":[lo[2],hi[2]], **report})
            totals.pop(h-24,None)
    return {"run_utc":run.strftime("%Y%m%d%H"),"last_lead":last,
            "validated_intervals":checked,"published":False}


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",help="ECMWF run in UTC, YYYYMMDDHH")
    p.add_argument("--last",type=int,default=360)
    args=p.parse_args()
    run=datetime.strptime(args.run,"%Y%m%d%H")
    if len(args.run)!=10 or run.hour not in (0,6,12,18) or not 6<=args.last<=360 or args.last%6:
        p.error("expected 00/06/12/18 UTC and a 6-hour lead from 6 to 360")
    print(json.dumps(audit(run,args.last),indent=2,allow_nan=False))
