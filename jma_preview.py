"""Stage exact-cycle JMA diagnostic maps; no host credentials or publication."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request,urlopen
import argparse,hashlib,json
import numpy as np
from PIL import Image,ImageColor
from omfiles import OmFileReader
from production_aifs_gate import parse_utc
from styles import SC

BASE="https://openmeteo.s3.amazonaws.com/data_spatial/jma_gsm/"
SHAPE=(361,720)
UTC=timezone.utc

def cycle(meta,now,lead):
    run=parse_utc(meta["reference_time"])
    if meta.get("completed") is not True or run.hour not in (0,6,12,18) or run.replace(minute=0,second=0,microsecond=0)!=run:
        raise ValueError("not a completed JMA cycle")
    if not timedelta(0)<=now-run<=timedelta(hours=36):
        raise ValueError("JMA source cycle not fresh")
    if type(lead) is not int or not 6<=lead<=(264 if run.hour in (0,12) else 132) or lead%6:
        raise ValueError("requested horizon is outside this JMA run")
    times=[parse_utc(s) for s in meta["valid_times"]]
    if len(times)!=len(set(times)) or not all(run<=t<=run+timedelta(hours=264) for t in times):
        raise ValueError("invalid source validity times")
    required=[run+timedelta(hours=h) for h in range(0,lead+1,6)]
    if [t for t in sorted(times) if t<=required[-1]]!=required:
        raise ValueError("source does not contain the exact six-hour interval boundaries")
    return run,required

def fetch(url,maximum):
    with urlopen(Request(url,headers={"User-Agent":"MetStat-JMA-preview","Cache-Control":"no-cache"}),timeout=25) as r:
        if r.geturl()!=url:raise ValueError("unexpected source redirect")
        data=r.read(maximum+1)
    if not 0<len(data)<=maximum:raise ValueError("unexpected source response size")
    return data

def field(reader,name,lo,hi):
    node=reader.get_child_by_name(name)
    a=np.asarray(node[:,:],dtype=np.float32)
    if a.shape!=SHAPE or not np.isfinite(a).all():
        raise ValueError(f"{name}: invalid native grid/finite coverage")
    if float(a.min())<lo or float(a.max())>hi:
        raise ValueError(f"{name}: invalid range ({a.min():.4g}, {a.max():.4g})")
    return a

def image(a,palette,path):
    colors=np.asarray([ImageColor.getcolor(c,"RGBA") for c in palette["colors"]],np.uint8)
    bins=np.searchsorted(palette["edges"][1:-1],a,side="right").clip(0,len(colors)-1)
    rgba=colors[bins][::-1].copy() # native grid is south-to-north; images start at north
    Image.fromarray(rgba).save(path,format="WEBP",lossless=True)
    with Image.open(path) as preview:
        preview.load()
        if preview.size!=(720,361) or preview.format!="WEBP":raise ValueError("invalid diagnostic image")

def stage(out,lead):
    now=datetime.now(UTC)
    meta=fetch(BASE+"latest.json",1500000)
    run,times=cycle(json.loads(meta),now,lead)
    out.mkdir(parents=True,exist_ok=False)
    manifest={"model":"jmag","source":"Open-Meteo / JMA","cycle":run.strftime("%Y%m%d%H"),"source_grid_deg":0.5,
              "source_metadata_sha256":hashlib.sha256(meta).hexdigest(),"requested_horizon_h":lead,
              "publication_ready":False,"scope":"raw source preview; no terrain correction, anomaly or independent numerical cross-check",
              "inputs":[],"frames":[],"held":[]}
    total=np.zeros(SHAPE,np.float64)
    rain_blocked=False
    def emit(name,valid,h,a,pal):
        name_file=f"{name}_{valid:%Y%m%d%H}.webp"
        p=out/name_file
        image(a,pal,p)
        manifest["frames"].append(dict(product=name,valid=valid.isoformat(),lead_h=h,file=name_file,
            sha256=hashlib.sha256(p.read_bytes()).hexdigest(),min=float(a.min()),max=float(a.max())))
    with TemporaryDirectory() as td:
        f=Path(td)/"source.om"
        for h,valid in zip(range(0,lead+1,6),times):
            url=BASE+f"{run:%Y/%m/%d/%H%M}Z/{valid:%Y-%m-%dT%H%M}.om"
            data=fetch(url,30_000_000); f.write_bytes(data)
            manifest["inputs"].append({"url":url,"sha256":hashlib.sha256(data).hexdigest(),"lead_h":h})
            with OmFileReader.from_path(str(f)) as reader:
                emit("t2m",valid,h,field(reader,"temperature_2m",-110,65),SC["temp"])
                if h:
                    try:p=field(reader,"precipitation",0,1000)
                    except (ValueError,KeyError) as e:
                        rain_blocked=True
                        manifest["held"].append({"lead_h":h,"reason":str(e)})
                        continue
                    emit("p6",valid,h,p,SC["pr_acc"])
                    if not rain_blocked:
                        total+=p
                        emit("pacc",valid,h,total,SC["pr_acc"])
    (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in manifest.items() if k not in ["frames","inputs"]},ensure_ascii=False))
    print(f"Diagnostic images: {len(manifest['frames'])}")
    return 2 if rain_blocked else 0

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--lead",type=int,default=24)
    a=p.parse_args()
    return stage(a.out,a.lead)

if __name__=="__main__":raise SystemExit(main())
