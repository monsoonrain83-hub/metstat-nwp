"""Coverage gate for ICON, GFS, GFS25, GEM and ECMWF model-wide 'complete' status across publisher shards."""
from datetime import datetime,timedelta
import json
from urllib.request import Request,urlopen

HORIZONS={"00":180,"06":120,"12":180,"18":120}
REGIONS=("iran","fars","me")
IFS_HORIZONS={"00":360,"06":144,"12":360,"18":144}
MODEL_HORIZONS={"icon":HORIZONS,"gfs":{cycle:384 for cycle in HORIZONS},"gfs25":{cycle:384 for cycle in HORIZONS},
                "gem":{"00":240,"12":240},"ecmwf":IFS_HORIZONS,"ecmwf9":IFS_HORIZONS}
PRIMARY_RAIN_MODELS={"icon","gem","ecmwf","ecmwf9"}
GFS25_REGIONS=REGIONS+("eu",)
GFS25_HEIGHT_LEADS=tuple(range(0,121,3))+tuple(range(126,385,6))
PRIMARY_RAIN_START={"pacc":6,"p6":6,"p24":24}
MAX_MANIFEST=24*1024*1024

def missing_pacc(catalog,run,model="icon"):
    horizon=MODEL_HORIZONS[model][run[-2:]]
    start=datetime.strptime(run,"%Y%m%d%H")
    if (catalog.get("models") or {}).get(model,{}).get("run")!=run:
        return None
    seen=set()
    for item in catalog.get("items") or []:
        if item.get("m")!=model or item.get("p")!="pacc" or item.get("r") not in REGIONS:
            continue
        if item.get("run",run)!=run:
            continue
        t=item.get("s")
        if type(t) is int and 0<t<=horizon and t%6==0:
            if (start+timedelta(hours=t)).strftime("%Y%m%d%H")==item.get("v"):
                seen.add((item["r"],t))
    return {r:[t for t in range(6,horizon+1,6) if (r,t) not in seen] for r in REGIONS}

def missing_primary_rain(catalog: dict, run: str, model: str) -> dict[str, list[int]] | None:
    """Require all three primary rainfall types in the established regions."""
    if model not in PRIMARY_RAIN_MODELS:
        raise ValueError("moving rain coverage is not configured for this model")
    if (catalog.get("models") or {}).get(model,{}).get("run") != run:
        return None
    start = datetime.strptime(run,"%Y%m%d%H")
    horizon = MODEL_HORIZONS[model][run[-2:]]
    valid = {lead:(start+timedelta(hours=lead)).strftime("%Y%m%d%H") for lead in range(6,horizon+1,6)}
    seen = set()
    for row in catalog.get("items") or []:
        p,r,t = row.get("p"),row.get("r"),row.get("s")
        if row.get("m")!=model or row.get("run",run)!=run or p not in PRIMARY_RAIN_START or r not in REGIONS:
            continue
        if type(t) is int and t in valid and row.get("v")==valid[t]:
            seen.add((r,p,t))
    return {f"{r}/{p}":[t for t in range(low,horizon+1,6) if (r,p,t) not in seen]
            for r in REGIONS for p,low in PRIMARY_RAIN_START.items()}

def missing_gem_rain(catalog: dict, run: str) -> dict[str, list[int]] | None:
    """Keep the existing GEM checker entry point."""
    return missing_primary_rain(catalog, run, "gem")

def missing_gfs25_height(catalog: dict, run: str) -> dict[str, list[int]] | None:
    """Require exact active-cycle 500 hPa coverage, not a shard's local finish."""
    if (catalog.get("models") or {}).get("gfs25",{}).get("run") != run:
        return None
    start = datetime.strptime(run,"%Y%m%d%H")
    valid = {lead:(start+timedelta(hours=lead)).strftime("%Y%m%d%H")
             for lead in GFS25_HEIGHT_LEADS}
    seen = set()
    for row in catalog.get("items") or []:
        region, lead = row.get("r"), row.get("s")
        if (row.get("m") != "gfs25" or row.get("p") != "z500"
                or row.get("run",run) != run or region not in GFS25_REGIONS):
            continue
        if type(lead) is int and lead in valid and row.get("v") == valid[lead]:
            seen.add((region,lead))
    return {region:[lead for lead in GFS25_HEIGHT_LEADS if (region,lead) not in seen]
            for region in GFS25_REGIONS}

def inspect_pacc_completion(host,model,run,regions,get=urlopen):
    if model not in MODEL_HORIZONS:
        return False,"unverified model horizon"
    if not set(GFS25_REGIONS if model=="gfs25" else REGIONS)<=set(regions):
        return False,"partial regional job"
    request=Request(host.rstrip("/")+"/model_catalog.php",
        headers={"Cache-Control":"no-cache","Accept":"application/json","User-Agent":"MetStat-model-completion/2"})
    try:
        with get(request,timeout=12) as f: body=f.read(MAX_MANIFEST+1)
        if len(body)>MAX_MANIFEST:
            return False,"catalog response too large"
        catalog=json.loads(body)
        if model in PRIMARY_RAIN_MODELS:
            gaps=missing_primary_rain(catalog,run,model)
        elif model=="gfs25":
            gaps=missing_gfs25_height(catalog,run)
        else:
            gaps=missing_pacc(catalog,run,model)
    except (ValueError,TypeError,AttributeError,KeyError,OSError):
        return False,"catalog unavailable or invalid"
    if gaps is None:
        return False,f"catalog has another {model.upper()} cycle"
    n=sum(map(len,gaps.values()))
    if n:
        return False,", ".join(f"{r}:{v[0]}…{v[-1]}h ({len(v)} missing)" for r,v in gaps.items() if v)
    return True,"required catalog coverage present"


def inspect_icon_completion(host,run,regions,get=urlopen):
    """Compatibility helper for historical ICON probes."""
    return inspect_pacc_completion(host,"icon",run,regions,get)
