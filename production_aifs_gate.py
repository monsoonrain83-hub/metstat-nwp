"""Determine when the installed, pinned AIFS publisher can safely run."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import argparse, json, os, re, time
from urllib.error import HTTPError
from urllib.request import Request,urlopen

UTC=timezone.utc
SOURCE="https://openmeteo.s3.amazonaws.com/data_spatial/ecmwf_aifs025_single/latest.json"
CATALOG="https://wtafkik.ir/online/model_catalog.php"
MAPS="https://wtafkik.ir/online/data/nwp/aifsw/"
RASTER_LIMIT=4*1024*1024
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
        raw=reader(url,500000)
    except HTTPError as e:
        if e.code == 404:return False
        raise
    for line in raw.splitlines():
        d=json.loads(line)
        if(d.get("param")=="tp" and d.get("levtype")=="sfc"
           and str(d.get("date"))==day and str(d.get("time")).zfill(4)==hour+"00"
           and str(d.get("step"))==str(lead)
           and type(d.get("_offset")) is int and d["_offset"]>=0
           and type(d.get("_length")) is int and d["_length"]>16):
            return True
    return False

def cast_cycle(value):
    if not isinstance(value,str) or not re.fullmatch(r"\d{10}",value):
        raise ValueError("invalid cycle")
    run=datetime.strptime(value,"%Y%m%d%H").replace(tzinfo=UTC)
    if run.hour not in (0,6,12,18):
        raise ValueError("invalid cycle hour")
    return run

def seen_rows(cat,run):
    rid=run.strftime("%Y%m%d%H")
    result=set()
    for x in cat["items"]:
        if x.get("m")!="aifsw" or x.get("r")!="world" or x.get("run",rid)!=rid:continue
        h=x.get("s"); p=x.get("p")
        if type(h) is int and (p,h) in PUBLISH_ROWS and (run+timedelta(hours=h)).strftime("%Y%m%d%H")==x.get("v"):
            result.add((p,h))
    return result

def verify_catalog(cat,minimum,now):
    visible=cat["models"].get("aifsw",{}).get("run")
    if not visible:return False,"no_public_aifs_run"
    run=cast_cycle(visible)
    if run>now:return False,"host_catalog_future_cycle"
    if run<minimum:return False,"host_still_serving_older_cycle"
    if PUBLISH_ROWS-seen_rows(cat,run):return False,"host_catalog_missing_approved_products"
    return True,"all_nine_approved_maps_listed_for_expected_or_newer_cycle_"+visible

def verify_rasters(cat, run, reader=read):
    """Verify the exact immutable public bytes, not just catalog coverage."""
    wanted={}
    for row in cat["items"]:
        if row.get("m")!="aifsw" or row.get("r")!="world" or row.get("run",run)!=run:
            continue
        product,lead=row.get("p"),row.get("s")
        if type(lead) is not int or (product,lead) not in PUBLISH_ROWS:
            continue
        valid=row.get("v")
        if (cast_cycle(run)+timedelta(hours=lead)).strftime("%Y%m%d%H")!=valid:
            continue
        digest=(row.get("g") or {}).get("sha256")
        if row.get("x")!="webp" or not re.fullmatch(r"[a-f0-9]{64}",digest or ""):
            return False
        key=(product,valid)
        if key in wanted and wanted[key]!=digest:
            return False
        wanted[key]=digest
    if len(wanted)!=len(PUBLISH_ROWS):
        return False

    def exact_file(entry):
        (product,valid),digest=entry
        data=reader(f"{MAPS}{run}/world/{product}_{valid}.webp",RASTER_LIMIT)
        if len(data)<25 or data[:4]!=b"RIFF" or data[8:16]!=b"WEBPVP8L" or data[20]!=0x2F:
            return False
        chunk=int.from_bytes(data[16:20],"little")
        packed=int.from_bytes(data[21:25],"little")
        return (int.from_bytes(data[4:8],"little")+8==len(data)
                and chunk>=5 and len(data)==20+chunk+chunk%2
                and (1+(packed&0x3FFF),1+((packed>>14)&0x3FFF))==(1440,721)
                and sha256(data).hexdigest()==digest)

    with ThreadPoolExecutor(3) as pool:
        return all(list(pool.map(exact_file,wanted.items())))

def report(ok,reason,run):
    print(f"AIFS gate: {reason} cycle={run or 'none'}",flush=True)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:
            f.write(f"ready={str(ok).lower()}\ncycle={run}\nreason={reason}\n")

def verify_live(minimum,reader=read,sleep=time.sleep):
    minimum=cast_cycle(minimum)
    for delay in (0,3,8):
        if delay:sleep(delay)
        try:
            now=datetime.now(UTC)
            cat=json.loads(reader(CATALOG+"?aifs_verify="+str(time.time_ns()),24000000))
            ok,why=verify_catalog(cat,minimum,now)
            if ok and not verify_rasters(cat,cat["models"]["aifsw"]["run"],reader):
                ok,why=False,"public_raster_integrity_check_failed"
        except (OSError,ValueError,TypeError,AttributeError,KeyError):
            ok,why=False,"host_catalog_unavailable_or_invalid"
        if ok:
            print(why+"; all nine raster digests and dimensions matched",flush=True)
            return 0
    print(f"::error::AIFS publication unconfirmed: {why}",flush=True)
    return 1

def decide(meta,cat,now,probe):
    run=candidate(meta,now)
    if run is None:return False,"source_not_ready",""
    rid=run.strftime("%Y%m%d%H")
    old=cat["models"].get("aifsw",{}).get("run")
    if old is not None:
        try:cast_cycle(old)
        except ValueError:return False,"catalog_run_invalid",rid
    if old and old>rid:return False,"catalog_is_newer",rid
    if old==rid:
        if PUBLISH_ROWS<=seen_rows(cat,run):return False,"approved_products_already_published",rid
        # Only the existing reviewed worker may write; never dispatch an
        # alternate repair worker against an already visible partial cycle here.
        return False,"same_cycle_requires_repair_review",rid
    with ThreadPoolExecutor(4) as p:
        ok=list(p.map(lambda h:probe(run,h),LEADS))
    if not all(ok):return False,"official_exact_cycle_precip_not_ready",rid
    return True,"new_exact_cycle_has_both_sources",rid

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",metavar="CYCLE")
    args=parser.parse_args()
    if args.verify:
        return verify_live(args.verify)
    now=datetime.now(UTC)
    with ThreadPoolExecutor(2) as pool:
        src=pool.submit(read,SOURCE,1500000)
        cat=pool.submit(read,CATALOG+"?aifs_gate="+str(time.time_ns()),24000000)
        try:source=json.loads(src.result())
        except (OSError,ValueError,TypeError):
            report(False,"source_metadata_unavailable","")
            return 1
        try:public=json.loads(cat.result())
        except (OSError,ValueError,TypeError):
            report(False,"host_catalog_unavailable","")
            return 1
    try:ok,reason,run=decide(source,public,now,official_precipitation)
    except (OSError,ValueError,TypeError,AttributeError,KeyError):
        report(False,"readiness_evidence_invalid_or_unavailable","")
        return 1
    report(ok,reason,run)
    if reason=="catalog_run_invalid":return 1
    if reason=="same_cycle_requires_repair_review":
        print("::error::The public AIFS cycle is missing approved maps; no overwrite attempted.",flush=True)
        return 1
    if reason=="approved_products_already_published":
        try:
            if verify_rasters(public,run):return 0
        except (OSError,ValueError,TypeError,AttributeError,KeyError):
            pass
        print("::error::The public AIFS catalog lists raster files that cannot be verified; no overwrite attempted.",flush=True)
        return 1
    return 0

if __name__=="__main__":raise SystemExit(main())

