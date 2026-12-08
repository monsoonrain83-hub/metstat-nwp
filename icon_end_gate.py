"""Coverage gate for ICON's model-wide 'complete' status across publisher shards."""
from datetime import datetime,timedelta
import json
from urllib.request import Request,urlopen

HORIZONS={"00":180,"06":120,"12":180,"18":120}
REGIONS=("iran","fars","me")
MAX_MANIFEST=24*1024*1024

def missing_pacc(catalog,run):
    horizon=HORIZONS[run[-2:]]
    start=datetime.strptime(run,"%Y%m%d%H")
    if (catalog.get("models") or {}).get("icon",{}).get("run")!=run:
        return None
    seen=set()
    for item in catalog.get("items") or []:
        if item.get("m")!="icon" or item.get("p")!="pacc" or item.get("r") not in REGIONS:
            continue
        if item.get("run",run)!=run:
            continue
        t=item.get("s")
        if type(t) is int and 0<t<=horizon and t%6==0:
            if (start+timedelta(hours=t)).strftime("%Y%m%d%H")==item.get("v"):
                seen.add((item["r"],t))
    return {r:[t for t in range(6,horizon+1,6) if (r,t) not in seen] for r in REGIONS}

def inspect_icon_completion(host,run,regions,get=urlopen):
    if not set(REGIONS)<=set(regions):
        return False,"partial regional job"
    request=Request(host.rstrip("/")+"/model_catalog.php",
        headers={"Cache-Control":"no-cache","Accept":"application/json","User-Agent":"MetStat-ICON-completion/1"})
    try:
        with get(request,timeout=12) as f: body=f.read(MAX_MANIFEST+1)
        if len(body)>MAX_MANIFEST:
            return False,"catalog response too large"
        gaps=missing_pacc(json.loads(body),run)
    except (ValueError,TypeError,AttributeError,KeyError,OSError):
        return False,"catalog unavailable or invalid"
    if gaps is None:
        return False,"catalog has another ICON cycle"
    n=sum(map(len,gaps.values()))
    if n:
        return False,", ".join(f"{r}:{v[0]}…{v[-1]}h ({len(v)} missing)" for r,v in gaps.items() if v)
    return True,"required catalog coverage present"
