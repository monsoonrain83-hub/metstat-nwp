"""Flood forecast engine v0 (rainfall -> SCS-CN runoff per sub-basin). Observed model output only; nothing synthetic.
Rain: Open-Meteo hourly precipitation from ECMWF IFS 0.25 and GFS (0.25) at the 0.25-degree cell containing each basin centroid.
Runoff: SCS-CN, AMC-II (CN2 from the static layer), Ia=0.2S. Output is NOT calibrated and NOT a flood probability."""
import json, math, time, sys, datetime as dt, os
import requests, tempfile
from flood_series_contract import DailyQuota, hourly_mm, quota_recovery_seconds, rolling_complete
SITE="data/static/flood_basins_site.json"; OUT="data/flood/forecast_latest.json"
MODELS={"ecmwf":"ecmwf_ifs025","gfs":"gfs_seamless"}; WIN=[1,3,6,12,24,48,72,120]; H=120; BATCH=100
B=json.load(open(SITE))["b"]
ANCHOR=dt.datetime.now(dt.timezone.utc).replace(minute=0,second=0,microsecond=0)
CLOCK0=ANCHOR.strftime("%Y-%m-%dT%H:%M")
CLOCKN=(ANCHOR+dt.timedelta(hours=H-1)).strftime("%Y-%m-%dT%H:%M")
def cell(v): return round((math.floor(v/0.25)+0.5)*0.25,3)
cells={}
for i,f in enumerate(B): cells.setdefault((cell(f["y"]),cell(f["x"])),[]).append(i)
keys=sorted(cells); print("basins",len(B),"cells",len(keys),flush=True)
def fetch(model):
    R={}; reference=None
    for s in range(0,len(keys),BATCH):
        part=keys[s:s+BATCH]
        for att in range(6):
            try:
                r=requests.get("https://api.open-meteo.com/v1/forecast",params={"latitude":",".join(str(k[0]) for k in part),"longitude":",".join(str(k[1]) for k in part),"hourly":"precipitation","models":model,"start_hour":CLOCK0,"end_hour":CLOCKN,"timezone":"UTC"},timeout=120)
                if r.status_code==429:
                    if att>=1:
                        raise DailyQuota("Open-Meteo still rate-limited after the wait")
                    delay=quota_recovery_seconds(r.text,r.headers.get("Retry-After"))
                    print(f"Provider rate-limited; waiting {delay}s before one retry",flush=True)
                    time.sleep(delay)
                    continue
                if r.status_code==200:
                    j=r.json(); j=j if isinstance(j,list) else [j]
                    if len(j)!=len(part): raise ValueError("partial batch")
                    parsed=[hourly_mm(o,H) for o in j]
                    if any(t[0]!=CLOCK0 or t[-1]!=CLOCKN for t,p in parsed): raise ValueError("wrong fixed forecast window")
                    if reference is None: reference=parsed[0][0]
                    if any(t!=reference for t,p in parsed): raise ValueError("mixed forecast clock")
                    for k,row in zip(part,parsed): R[k]=row
                    break
                print("HTTP",r.status_code,r.text[:120],flush=True); time.sleep(20*(att+1))
            except DailyQuota as e:
                raise SystemExit(f"{e}; previous publication left untouched") from None
            except (ValueError, KeyError, TypeError, requests.RequestException) as e:
                print("err",str(e)[:100],flush=True); time.sleep(10*(att+1))
        else: print("batch failed",s,flush=True)
        time.sleep(1.5)
    return R
def scs(P,cn):
    S=25400.0/cn-254.0; Ia=0.2*S
    return 0.0 if P<=Ia else (P-Ia)**2/(P+0.8*S)
out={"generated_utc":dt.datetime.utcnow().isoformat()+"Z","windows_h":WIN,"horizon_h":H,"order":"same as basins in flood_basins_site.json (by basin_id)","ids":[f["i"] for f in B],"scale":10,
     "method":"Rain: Open-Meteo hourly precipitation (ECMWF IFS 0.25, GFS) at the 0.25-degree cell of each basin centroid; runoff: SCS-CN (AMC II, Ia=0.2S). Uncalibrated.","models":{}}
for name,mid in MODELS.items():
    R=fetch(mid); got=len(R); print(name,"cells ok",got,"/",len(keys),flush=True)
    if got<0.9*len(keys): out["models"][name]={"error":f"only {got}/{len(keys)} cells"}; continue
    times=next(iter(R.values()))[0]
    # per cell rolling max accumulation per window (mm) and start index
    cw={}
    for k,(t,p) in R.items():
        cw[k]={w:rolling_complete(p,w) for w in WIN}
    M={"model_id":mid,"first_valid_utc":times[0],"last_valid_utc":times[-1],"cells":got,"P":{},"Q":{},"T":{}}
    for w in WIN:
        P=[None]*len(B); Q=[None]*len(B); T=[None]*len(B)
        for k,idx in cells.items():
            if k not in cw: continue
            best=cw[k][w]
            if best is None: continue
            p,bi=best
            for i in idx:
                P[i]=int(round(p*10)); Q[i]=int(round(scs(p,B[i]["cn"])*10)); T[i]=bi
        M["P"][str(w)]=P; M["Q"][str(w)]=Q; M["T"][str(w)]=T
    ck=sorted(R.keys()); cidx={k:j for j,k in enumerate(ck)}
    M["hp"]=[[None if v is None else int(round(v*10)) for v in R[k][1]] for k in ck]
    co=[None]*len(B)
    for k,idx in cells.items():
        if k in cidx:
            for i in idx: co[i]=cidx[k]
    M["co"]=co
    def full_count(w):
        return sum(value is not None for value in M["P"][str(w)])
    if full_count(120)<0.9*len(B):
        out["models"][name]={"error":"insufficient complete-horizon coverage"}
        continue
    out["models"][name]=M
if any(out["models"].get(k,{}).get("error") or k not in out["models"] for k in MODELS):
    raise SystemExit("Incomplete same-horizon forecast; previous publication left untouched")
os.makedirs("data/flood",exist_ok=True)
tmp=None
try:
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=os.path.dirname(OUT),delete=False) as f:
        tmp=f.name
        json.dump(out,f,separators=(",",":"),allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,OUT)
finally:
    if tmp and os.path.exists(tmp): os.unlink(tmp)
print("wrote",OUT,os.path.getsize(OUT),flush=True)
