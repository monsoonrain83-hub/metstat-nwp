#!/usr/bin/env python3
"""Read-only MetStat climate source verifier. No writes except a local receipt/cache."""
import argparse, csv, datetime as dt, io, json, math, re, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

URL = "https://wtafkik.ir/online/data/idx/"
PSL = "https://psl.noaa.gov/data/correlation/"
OBS = {**{i: PSL + f for i, f in dict(nino34="nina34.anom.data", nino3="nina3.anom.data", nino4="nina4.anom.data", nino12="nina1.anom.data", oni="oni.data", soi="soi.data",qbo="qbo.data",nao="nao.data",ao="ao.data",pna="pna.data",ea="ea.data",wp="wp.data",scand="scand.data",pdo="pdo.data",tna="tna.data",tsa="tsa.data").items()},
      "meiv2":"https://psl.noaa.gov/enso/mei/data/meiv2.data",
      "dmi":"https://psl.noaa.gov/gcos_wgsp/Timeseries/Data/dmi.had.long.data",
      "pdo_ncei":"https://www.ncei.noaa.gov/pub/data/cmb/ersst/v5/index/ersst.v5.pdo.dat"}
BO = "https://www.bom.gov.au/clim_data/IDCKGEM000/rmm.74toRealtime.txt"
OMI = "https://psl.noaa.gov/mjo/mjoindex/omi.1x.txt"
BASE = "https://ftp.cpc.ncep.noaa.gov/cwlinks/"
WORKFLOWS = {"obs": ("nwp-extra.yml", "40 6 * * *"), "gefs": ("nwp-extra.yml", "40 6 * * *"),
    "ec": ("ecmwf-indices.yml","40 7 * * *"), "rmm": ("mjo-forecast.yml","20 9 * * *"),
    "xro": ("xro.yml","30 6 12 * *"), "seas5": ("seas5.yml","30 14 * * *")}
MISS = {-9.9,-9.99,-99.0,-99.9,-99.99,-999,-999.9,-999.99,99.99,999.9}
HOST_LIMIT,SRC_LIMIT=400_000,8_000_000
ym = re.compile(r"\d{4}-\d{2}")
ymd = re.compile(r"\d{4}-\d{2}-\d{2}")
def rule(name):
    if name.endswith("_gefs") and (n:=name[:-5]) in ("nao","pna","ao","aao"):
        lev={"nao":500,"pna":500,"ao":1000,"aao":700}[n]
        return ("gefs","daily",BASE + f"norm.daily.{n}.gefs.z{lev}.120days.csv",n+"_index",False)
    if name in ("mjo","mjo_fc"):
        return ("obs" if name=="mjo" else "rmm","daily",OMI if name=="mjo" else BO,"mjo",name=="mjo")
    for suffix,w,c in (("_ec","ec","daily"),("_xro","xro","monthly"),("_seas5","seas5","monthly")):
        if name.endswith(suffix): return (w,c,None,None,False)
    return ("obs","monthly",OBS.get(name),"monthly",name=="pdo") if name in OBS else (
        ("obs","monthly",None,None,False) if name in {"amo","amo_csu","amo_ncei","amo_ncei_dt"} else (None,None,None,None,False))
def period(s, monthly=False):
    if not isinstance(s,str): return None
    if monthly:
        if ymd.fullmatch(s): s=s[:7]
        if not ym.fullmatch(s):return None
        s+="-01"
    if not ymd.fullmatch(s):return None
    try:return dt.date.fromisoformat(s)
    except ValueError:return None
def show(p,c):
    return p.isoformat()[:7 if c=="monthly" else 10] if p else None
def numeric(x):
    return type(x) in (int,float) and math.isfinite(x)
def all_finite_values(rows):
    return any(numeric(v) for v in rows)
def native_period(series,c,name):
    if not isinstance(series,dict):return None,None
    f=series.get("fc")
    if name in {"ao_gefs","nao_gefs","aao_gefs","pna_gefs"}:
        if not isinstance(f,dict):return None,None
        ini=period(f.get("init"));ls=f.get("lead");mean=f.get("mean");mem=f.get("mem")
        if not ini or not isinstance(ls,list) or not 16<=len(ls)<=32 or any(type(h) is not int for h in ls) or ls!=list(range(len(ls))):
            return None,None
        if not isinstance(mean,list) or len(mean)!=len(ls) or not all(numeric(x) for x in mean):
            return None,None
        if not isinstance(mem,list) or len(mem)!=31 or any(not isinstance(row,list) or len(row)!=len(ls) or not all(numeric(x) for x in row) for row in mem):
            return None,None
        return ini,ini+dt.timedelta(days=ls[-1])
    if name != "mjo_fc" and isinstance(f,dict) and isinstance(f.get("lead"),list) and f["lead"]:
        if not all_finite_values(f.get("mean") or ()):return None,None
        xro=name.endswith("_xro")
        ini=period(f.get("init"),c=="monthly" and not xro)
        ls=f["lead"]
        if not ini or len(ls)!=len(f.get("mean") or []) or any(type(k) is not int or k<0 or k>(730 if xro else 400) for k in ls): return None,None
        if len(ls)!=len(set(ls)) or ls!=sorted(ls):return None,None
        if c=="daily" or xro:
            return ini,ini+dt.timedelta(days=max(k for k,v in zip(ls,f["mean"]) if numeric(v)))
        # A monthly forecast's lead is not defined here; don't turn it into days.
        return ini,None
    o=series.get("obs",series)
    if not isinstance(o,dict) or not isinstance(o.get("t"),list):return None,None
    t=o["t"]
    if name in ("mjo","mjo_fc"):
        fields=("a","b") if "a" in o else ("x","y")
    else:fields=("v",)
    v=[o.get(f) for f in fields]
    if any(not isinstance(a,list) or len(a)!=len(t) for a in v):return None,None
    valid={period(p,c=="monthly") for p,*r in zip(t,*v) if all(numeric(x) for x in r)}
    valid.discard(None)
    observed=max(valid,default=None)
    valid_through=None
    if name=="mjo_fc" and isinstance(f,dict):
        ini=period(f.get("init"));ls=f.get("lead");means=f.get("mean")
        if ini is not None and ini==observed and isinstance(ls,list) and isinstance(means,dict):
            x,y=means.get("x"),means.get("y")
            if isinstance(x,list) and isinstance(y,list) and len(x)==len(y)==len(ls):
                good=[h for h,a,b in zip(ls,x,y) if type(h) is int and 0<=h<=90 and numeric(a) and numeric(b)]
                if good:valid_through=ini+dt.timedelta(days=max(good))
    return observed,valid_through
def value(x):
    try:y=float(x)
    except (ValueError,TypeError):return None
    return y if numeric(y) and abs(y)<90 and y not in MISS else None
def month_period(text):
    periods=set()
    for ln in text.splitlines():
        t=ln.split()
        if not t or not re.fullmatch(r"(?:18|19|20)\d{2}",t[0]):continue
        if len(t)==3 and t[1].isdigit(): pairs=[(int(t[1]),t[2])]
        elif len(t)==13:pairs=enumerate(t[1:],1)
        else:continue
        periods.update(dt.date(int(t[0]),m,1) for m,v in pairs if 1<=m<=12 and value(v) is not None)
    if len(periods)<12:raise ValueError("insufficient_month_rows")
    return max(periods)
def mjo_period(text):
    periods=set()
    for ln in text.splitlines():
        t=ln.split()
        if len(t)<5 or value(t[3]) is None or value(t[4]) is None:continue
        try: periods.add(dt.date(*(int(t[i]) for i in range(3))))
        except (ValueError,TypeError):continue
    if len(periods)<30:raise ValueError("insufficient_mjo_rows")
    return max(periods)
def gefs_period(text,column):
    """Verify the exact newest CPC cycle; never report an older complete run as current."""
    headline={"lead","member","time","valid_time",column}
    lines=text.splitlines()
    off=next((i for i,l in enumerate(lines) if headline.issubset(set(l.lower().replace(" ","").split(",")))),None)
    if off is None:raise ValueError("missing_gefs_header")
    members=set(range(31));minimum=15;max_safe=31
    newest=None;cells={};invalid=False
    for row in csv.DictReader(io.StringIO("\n".join(lines[off:])),skipinitialspace=True):
        row={str(k).strip().lower():v for k,v in row.items()}
        init=period((row.get("time") or "")[:10])
        if not init or (newest and init<newest):continue
        if newest is None or init>newest:
            newest=init;cells={};invalid=False
        try:
            lead=int(row["lead"]);member=int(row["member"])
            valid=period((row.get("valid_time") or "")[:10]);val=value(row[column])
            if not 0<=lead<=max_safe or member not in members or valid!=init+dt.timedelta(days=lead) or val is None:
                invalid=True;continue
        except (TypeError,KeyError,ValueError,OverflowError):
            invalid=True;continue
        cell=(lead,member)
        if cell in cells and cells[cell]!=val:
            invalid=True
        cells[cell]=val
    if newest is None:raise ValueError("no_gefs_cycle_metadata")
    if invalid:raise ValueError(f"invalid_cells_in_latest_gefs_cycle_{newest.isoformat()}")
    horizon=max((l for l,_ in cells),default=minimum)
    expected={(l,m) for l in range(max(horizon,minimum)+1) for m in members}
    if cells.keys()!=expected:
        raise ValueError(f"incomplete_latest_gefs_cycle_{newest.isoformat()}")
    return newest
def fetch(url,cap):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'MetStat climate freshness check/1.0'}),timeout=12) as r:
        body=r.read(cap+1)
        if len(body)>cap:raise ValueError("payload_too_large")
        if r.status!=200:raise ValueError("unexpected_status")
        return body
def classify(host,source,archive,error,cadence,now,eligible=True):
    if archive:return "archive"
    if error:return "source_error"
    if not eligible or not source:return "source_unconfirmed"
    if (not host or host<source):return "site_behind"
    if host>source:return "source_unconfirmed"
    # These are explicitly staleness policies, not claimed upstream release schedules.
    if cadence=="daily" and source<now.date()-dt.timedelta(days=2):return "source_not_updated"
    if cadence=="monthly":
        months=(now.year-source.year)*12+now.month-source.month
        if months>2:return "source_not_updated"
    return "on_time"
def create(catalog,host_reader,source_reader,now):
    def entry(item):
        name,m=item
        workflow,c,src,fmt,archive=rule(name)
        try: hp,valid=native_period(host_reader(name),c,name);host_evidence="series" if hp else "period_unverified"
        except (ValueError,OSError,TimeoutError): hp,valid=None,None;host_evidence="unavailable"
        sp,err,eligible,checked=None,None,True,None
        label=str(m.get("src") or "")
        if src:
            checked=now.isoformat()
            # A fallback CPC upload cannot be compared as though it were the first PSL download;
            # similarly alternate MJO methods are disjoint.
            if (name=="mjo_fc" and "BoM RMM" not in label) or (
                name not in ("mjo","mjo_fc") and workflow=="obs" and
                urllib.parse.urlsplit(src).netloc not in label):
                eligible=False
            if eligible:
                try:
                    raw=source_reader(src)
                    if fmt=="monthly":sp=month_period(raw)
                    elif fmt=="mjo":sp=mjo_period(raw)
                    elif workflow=="gefs":sp=gefs_period(raw,fmt)
                    if sp and sp>now.date():raise ValueError("future_source_period")
                except (ValueError,OSError,TimeoutError) as e:
                    sp=None
                    coded=str(e)
                    err=(coded if (workflow=="gefs" and re.fullmatch(r"(?:invalid_cells_in|incomplete)_latest_gefs_cycle_\d{4}-\d{2}-\d{2}",coded))
                         else type(e).__name__)
        else:eligible=False
        st=classify(hp,sp,archive,err,c,now,eligible=eligible and host_evidence=="series")
        wf,cron=WORKFLOWS.get(workflow,(None,None))
        return name, dict(host_period=show(hp,c),forecast_valid_through=show(valid,"daily"),
                          catalog_period=show(period(m.get("last"),c=="monthly"),c),
                          host_uploaded_at=m.get("upd") if isinstance(m.get("upd"),str) else None,
                          host_period_evidence=host_evidence,host_checked_at=now.isoformat(),source_period=show(sp,c),
                          source_url=src,source_checked_at=checked if eligible else None,status=st,
                          cadence=c,workflow=wf,cron_utc=cron,source_error=err,
                          evidence=("separate_source_method" if not eligible and src else
                                    "exact_product_period" if sp else "exact_feed_unverified"),
                          basis="forecast_init" if workflow in ("ec","gefs","xro","seas5") else "last_finite_observation")
    valid=[(k,v) for k,v in catalog["items"].items() if re.fullmatch(r"[a-z][a-z0-9_]{0,40}",k) and isinstance(v,dict)]
    with ThreadPoolExecutor(6) as pool:rows=dict(pool.map(entry,valid))
    return {"schema":1,"generated_at":now.isoformat(),"series":rows}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--output",type=Path,required=True);p.add_argument("--catalog",type=Path);p.add_argument("--series-dir",type=Path);args=p.parse_args()
    now=dt.datetime.now(dt.timezone.utc)
    catalog=json.loads(args.catalog.read_bytes() if args.catalog else fetch(URL+"index.json",HOST_LIMIT))
    def host(k):return json.loads((args.series_dir/(k+".json")).read_bytes() if args.series_dir else fetch(URL+k+".json",HOST_LIMIT))
    result=create(catalog,host,lambda url:fetch(url,SRC_LIMIT).decode("utf-8","replace"),now)
    out=args.output;out.parent.mkdir(parents=True,exist_ok=True);tmp=out.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8");tmp.replace(out)
if __name__=="__main__":main()
