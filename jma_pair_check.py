"""Reproducible, offline, exact-first-day JMA source comparison; no deployment."""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from pathlib import Path
import argparse,json
import numpy as np
from eccodes import (codes_grib_multi_support_on,codes_grib_new_from_file,codes_get,
                     codes_get_array,codes_get_values,codes_get_message,codes_release)
from omfiles import OmFileReader
SHAPE=(361,720)

def digest(path):
    h=sha256()
    with path.open("rb") as f:
        while b:=f.read(2**20): h.update(b)
    return h.hexdigest()

def native(path,run,h):
    results=[]
    with path.open("rb") as f:
        while (g:=codes_grib_new_from_file(f)) is not None:
            def get(k): return codes_get(g,k)
            try:
                if tuple(get(k) for k in ("discipline","parameterCategory","parameterNumber","stepType","startStep","endStep"))!=(0,1,8,"accum",0,h):
                    continue
                if [get(k) for k in ("Ni","Nj","dataDate","dataTime")]!=[720,361,int(run.strftime("%Y%m%d")),run.hour*100]:
                    raise ValueError("wrong run or dimensions in JMA GRIB2")
                if get("typeOfLevel")!="surface" or get("indicatorOfUnitOfTimeRange")!=1:
                    raise ValueError("wrong level or time unit")
                unit=get("units")
                if unit not in ("kg m**-2","mm","unknown"):raise ValueError("unexpected water-equivalent units")
                x=((codes_get_array(g,"longitudes")+180)%360)*2
                y=(codes_get_array(g,"latitudes")+90)*2
                xx=np.rint(x).astype(np.int32); yy=np.rint(y).astype(np.int32)
                index=yy*720+xx
                if not (np.max(abs(x-xx))<1e-6 and np.max(abs(y-yy))<1e-6
                        and np.unique(index).size==index.size==np.prod(SHAPE)
                        and index.min()==0 and index.max()==np.prod(SHAPE)-1):
                    raise ValueError("not unique 0.5 degree global grid")
                data=np.empty(SHAPE,np.float64);data[yy,xx]=codes_get_values(g)
                if not np.isfinite(data).all() or data.min()<0:raise ValueError("invalid original cumulative field")
                pack=float(get("packingError"))
                if not np.isfinite(pack) or not 0<=pack<=.2:raise ValueError("unreasonable packing error")
                results.append((data,pack,unit,sha256(codes_get_message(g)).hexdigest()))
            finally:codes_release(g)
    if not results or any(not np.array_equal(results[0][0],x[0]) for x in results[1:]):
        raise ValueError("native cumulative missing or ambiguous")
    return results[0]

def intermediary(path):
    with OmFileReader.from_path(str(path)) as r:
        node=r.get_child_by_name("precipitation")
        data=np.asarray(node[:,:],dtype=np.float64)
    if data.shape!=SHAPE or not np.isfinite(data).all():raise ValueError("invalid Open-Meteo native grid")
    q=np.rint(data*10)
    if np.max(abs(q-data*10))>=.001:raise ValueError("not on tenths-of-mm packing grid")
    return q.astype(np.int32)

def assess(raw,ref,origin_budget,om_budget):
    limit=origin_budget+om_budget
    delta=np.abs(np.asarray(raw,dtype=np.float64)-ref)
    negative=raw<0
    bad_native=int(np.count_nonzero(ref<-(origin_budget+1e-7)))
    bad_om=int(np.count_nonzero(raw<-(limit+1e-7)))
    bad_fit=int(np.count_nonzero(delta>limit+1e-7))
    return dict(open_meteo_min_mm=float(raw.min()),original_min_mm=float(ref.min()),
        max_abs_error_mm=float(delta.max()),mean_abs_error_mm=float(delta.mean()),bound_mm=limit,
        native_packing_bound_mm=origin_budget,intermediary_packing_bound_mm=om_budget,
        negative_cells=int(negative.sum()),max_original_at_negative_cells_mm=float(ref[negative].max()) if negative.any() else None,
        native_outside_bound=bad_native,negative_outside_bound=bad_om,fit_outside_bound=bad_fit,
        qualified=not(bad_native or bad_om or bad_fit))

def run_pair(path,cycle):
    codes_grib_multi_support_on()
    run=datetime.strptime(cycle,"%Y%m%d%H").replace(tzinfo=timezone.utc)
    refs={};om={};source={};results={};rain=np.zeros(SHAPE,dtype=np.int32)
    zero=np.zeros(SHAPE,np.float64)
    for h in (6,12,18,24):
        a=path/f"jma-{h:02d}.grib2";b=path/f"om-{h:02d}.om"
        refs[h],pack,u,gh=native(a,run,h)
        om[h]=intermediary(b)
        source[h]=dict(native_error_mm=pack,native_units_decoder=u,
            grib_message_sha256=gh,archive_sha256=digest(a),om_file_sha256=digest(b))
        ref=refs[h]-(refs[h-6] if h>6 else zero)
        budget=pack+(source[h-6]["native_error_mm"] if h>6 else 0)
        rain+=om[h]
        results[h]=dict(interval=assess(om[h]/10,ref,budget,.0501),
                        cumulative=assess(rain/10,refs[h],pack,h//6*.0501))
    return dict(cycle=cycle,source_authority="original JMA GRIB2 via Kyoto RISH, comparison only",
                source_provenance=source,geometry=[720,361,-180,-90,.5,.5],results=results,publication_ready=False)

def render_verified(path,out,report):
    """Render only after all exact native intervals AND cumulatives passed."""
    from jma_preview import image, SC
    if set(report["results"])!={6,12,18,24} or not all(
        x["interval"]["qualified"] and x["cumulative"]["qualified"] for x in report["results"].values()
    ):
        raise ValueError("unqualified first-day bundle; no images rendered")
    # Use signed source for cumulative sums: clipping each interval would bias totals.
    source={}
    for h in (6,12,18,24):
        p=path/f"om-{h:02d}.om"
        if digest(p)!=report["source_provenance"][h]["om_file_sha256"]:
            raise ValueError("source file changed after review")
        source[h]=intermediary(p)
        if digest(p)!=report["source_provenance"][h]["om_file_sha256"]:
            raise ValueError("source file changed during preview read")
    out.mkdir(parents=True,exist_ok=False)
    run=datetime.strptime(report["cycle"],"%Y%m%d%H")
    total=np.zeros(SHAPE,np.int32)
    frames=[]
    for h,z in source.items():
        total+=z
        stamp=(run+timedelta(hours=h)).strftime("%Y%m%d%H")
        for product,signed in (("p6",z),("pacc",total)):
            a=np.maximum(signed,0)/10
            if not np.array_equal(a[signed>=0],signed[signed>=0]/10):
                raise ValueError("nonnegative source values changed")
            p=out/f"{product}_{stamp}.webp"
            image(a,SC["pr_acc"],p)
            frames.append(dict(file=p.name,product=product,lead_h=h,
                clipped_cells=int(np.count_nonzero(signed<0)),sha256=digest(p)))
    return frames


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--cycle",required=True)
    p.add_argument("--dir",type=Path,required=True)
    p.add_argument("--render",type=Path,help="optional isolated diagnostic output directory")
    a=p.parse_args()
    r=run_pair(a.dir,a.cycle)
    (a.dir/"comparison.json").write_text(json.dumps(r,indent=2)+"\n")
    for h,q in r["results"].items():print(h,json.dumps(q))
    if a.render:
        m=dict(report=r,frames=render_verified(a.dir,a.render,r),publication_ready=False)
        (a.render/"manifest.json").write_text(json.dumps(m,indent=2)+"\n")
