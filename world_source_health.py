"""Read-only MetStat source/publication lag check; never queues a writer."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
import argparse,json,os
from production_aifs_gate import read,cast_cycle,parse_utc

MANIFEST="https://wtafkik.ir/online/data/manifest.json"
CATALOG="https://wtafkik.ir/online/model_catalog.php"
S3="https://openmeteo.s3.amazonaws.com/data_spatial"
DOMAINS={"arpegew":"meteofrance_arpege_world025","jmag":"jma_gsm","aigfsw":"ncep_aigfs025"}
PROBE_LEADS={0,6,12,18,24}
UTC=timezone.utc
JMA_RAIN_WINDOWS={"p6":6,"pacc":6,"p24":24}

def inspect_jma_rain_coverage(manifest, public):
    """Require the exact same-run world rain windows, not a total map count."""
    horizon=264 if public.hour in (0,12) else 132
    cycle=public.strftime("%Y%m%d%H")
    required={p:set(range(start,horizon+1,6)) for p,start in JMA_RAIN_WINDOWS.items()}
    seen={p:set() for p in required}
    for row in manifest["items"]:
        if row.get("m")!="jmag" or row.get("r")!="world" or row.get("run",cycle)!=cycle:
            continue
        p,h=row.get("p"),row.get("s")
        if p not in required or type(h) is not int or h not in required[p]:
            continue
        if row.get("v")!=(public+timedelta(hours=h)).strftime("%Y%m%d%H"):
            continue
        seen[p].add(h)
    missing={p:sorted(required[p]-seen[p]) for p in required}
    return dict(expected_horizon_h=horizon, expected={p:len(v) for p,v in required.items()},
                present={p:len(v) for p,v in seen.items()}, missing=missing,
                complete=not any(missing.values()))

def inspect(model,meta,manifest,now):
    visible=manifest["models"].get(model,{}).get("run")
    public=cast_cycle(visible) if visible is not None else None
    if public and public>now:raise ValueError("future public cycle")
    lead_hours=set()
    for row in manifest["items"]:
        if row.get("m")!=model or row.get("r")!="world" or row.get("p")!="pacc":
            continue
        h=row.get("s")
        if (public and row.get("run",visible)==visible and type(h) is int and 0<h<=384
          and row.get("v")== (public+timedelta(hours=h)).strftime("%Y%m%d%H")):
            lead_hours.add(h)
    result=dict(public_cycle=visible,public_pacc_max_h=max(lead_hours,default=None))
    if model=="jmag" and public:
        coverage=inspect_jma_rain_coverage(manifest,public)
        result.update(public_precipitation=coverage,
                      false_public_completion=not coverage["complete"] and manifest["models"][model].get("status")=="complete")
    if meta.get("completed") is not True:
        return dict(result,state="source_cycle_not_complete")
    run=parse_utc(meta["reference_time"])
    cycle=run.strftime("%Y%m%d%H")
    if cast_cycle(cycle)!=run or run>now:raise ValueError("invalid source cycle")
    raw=meta["valid_times"]
    if not isinstance(raw,list) or not 1<=len(raw)<=500:raise ValueError("invalid source times")
    times=[(parse_utc(s)-run).total_seconds()/3600 for s in raw]
    if len(set(times))!=len(times) or any(int(h)!=h or not 0<=h<=384 for h in times):
        raise ValueError("invalid source boundaries")
    leads=set(map(int,times))
    # AIGFS metadata starts with +6. NOAA's f006 APCP inventory identifies 0–6.
    required=PROBE_LEADS-{0} if model=="aigfsw" else PROBE_LEADS
    if not required<=leads:
        return dict(result,state="source_missing_first_day_boundaries",source_cycle=cycle)
    result.update(source_cycle=cycle,source_max_h=max(leads))
    if now-run>timedelta(hours=36):
        return dict(result,state="completed_source_is_stale")
    if not public or public<run:
        return dict(result,state="newer_source_metadata_than_site",lag_h=int((run-public).total_seconds()/3600) if public else None)
    return dict(result,state="site_cycle_current_metadata_only")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--report",default="world_source_health.json")
    args=p.parse_args()
    now=datetime.now(UTC)
    manifest=None
    for url in (CATALOG,MANIFEST):
        try:
            candidate=json.loads(read(url,24000000))
            if not isinstance(candidate.get("models"),dict) or not candidate["models"] or not isinstance(candidate.get("items"),list):
                raise ValueError("invalid public catalogue")
            manifest=candidate
            break
        except (OSError,ValueError,TypeError,AttributeError):
            continue
    if manifest is None:
        print("::error::MetStat public catalogue and fallback manifest unavailable or invalid")
        return 1
    def check(model,dom):
        try:
            meta=json.loads(read(f"{S3}/{dom}/latest.json",1500000))
            return model,inspect(model,meta,manifest,now)
        except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
            return model,dict(state="source_or_catalog_probe_error",error=type(exc).__name__)
    with ThreadPoolExecutor(3) as pool:
        reports=dict(pool.map(lambda pair:check(*pair),DOMAINS.items()))
    summary=dict(checked_utc=now.isoformat(),catalog_updated=manifest.get("updated"),models=reports,
                 auto_upload=False,verified_native_fields=False)
    with open(args.report,"w") as f:json.dump(summary,f,indent=2)
    for m,r in reports.items():
        print(f"{m}: {json.dumps(r)}")
        if r.get("false_public_completion"):
            print(f'::error title={m}::Public cycle {r["public_cycle"]} is labeled complete but lacks same-cycle global rain windows.')
        if r["state"]!="site_cycle_current_metadata_only":
            print(f'::warning title={m}::{r["state"]}')
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
            f.write("## MetStat: source metadata versus public catalog\n\nThis probe never uploads. Metadata does not verify native values or product completeness.\n\n```json\n")
            json.dump(summary,f,indent=2)
            f.write("\n```\n")
    return int(any(r["state"]=="source_or_catalog_probe_error" or r.get("false_public_completion") for r in reports.values()))

if __name__=="__main__":raise SystemExit(main())
