"""Exact-source long JMA rehearsal; no network writes or production approval."""
from collections import Counter,deque
from datetime import datetime,timedelta,timezone
from pathlib import Path
from hashlib import sha256
import argparse,json,tempfile
import numpy as np
from omfiles import OmFileReader
from jma_pair_check import native,intermediary,assess,digest,codes_grib_multi_support_on
from jma_preview import field,image,SC,SHAPE
UTC=timezone.utc

def run_all(d,run,maxh,make_maps):
    hset=tuple(range(6,maxh+1,6)); zero=np.zeros(SHAPE,np.float64)
    previous=zero;prev_pack=0;rolling=deque(maxlen=4);refs={0:(zero,0.)}
    signed=np.zeros(SHAPE,np.int32); rows=[]; sources=[]; proofs=[]
    codes_grib_multi_support_on()
    total_expected=maxh//6
    for h in (0,)+hset:
        f=d/f'om-{h:03d}.om'
        if not f.is_file():raise ValueError(f'missing exact Open-Meteo forecast {h}')
        valid=run+timedelta(hours=h);p=f'{valid:%Y%m%d%H}'
        temps=None
        if make_maps:
            with OmFileReader.from_path(str(f)) as om:
                temps=field(om,'temperature_2m',-110,65)
        if temps is not None:make_maps(rows,'t2m',h,p,temps,SC['temp'],0)
        if not h:continue
        grib=d/f'ref-{h:03d}.grib2';refmeta=json.loads((d/f'ref-{h:03d}.json').read_text())
        if refmeta['sha256']!=digest(grib):raise ValueError(f'provenance mismatch at {h}')
        ref,pack,unit,hash_msg=native(grib,run,h)
        om=intermediary(f)
        signed+=om
        rolling.append(om)
        proofs.append(dict(lead=h,kind=refmeta['kind'],native_decoded_unit=unit,single_grib_sha256=hash_msg,
                           ref_data_sha256=refmeta['sha256'],source_sha256=digest(f),packing=pack))
        aligned={'p6':(om,ref-previous,pack+prev_pack,1),'pacc':(signed,ref,pack,h//6)}
        if h>=24:
            a,b=refs[h-24];aligned['p24']=(sum(rolling),ref-a,pack+b,4)
        refs[h]=(ref,pack);refs.pop(h-24,None);previous=ref;prev_pack=pack
        for ptype,(z,n,b,k) in aligned.items():
            info=assess(z/10,n,b,k*.0501);sources.append(dict(product=ptype,lead_h=h,**info))
            if not info['qualified']:raise ValueError(f'exact comparison outside tolerance {ptype} +{h}: {info}')
            if make_maps:make_maps(rows,ptype,h,p,np.maximum(z,0)/10,SC['pr_acc'],int(np.count_nonzero(z<0)))
        print(f'+{h}: all {len(aligned)} rainfall windows verified',flush=True)
    if len([m for m in sources if m['product']=='pacc'])!=total_expected:raise ValueError('cumulative forecast incompletely checked')
    return dict(run=run.strftime('%Y%m%d%H'),horizon=maxh,publication_ready=False,
                scope='open-data native 0.5 degree; comparison against original JMA for precipitation only; no Iran terrain, Z500 or anomaly',
                by_product=dict(Counter(q['product'] for q in rows)),
                max_error_mm={p:max((q['max_abs_error_mm'] for q in sources if q['product']==p),default=None) for p in ('p6','pacc','p24')},
                verified_products=len(sources),frames=rows,checks=sources,source_files=proofs)

def main():
    x=argparse.ArgumentParser()
    x.add_argument('--inputs',type=Path,required=True)
    x.add_argument('--output',type=Path,required=True)
    x.add_argument('--run',required=True)
    x.add_argument('--lead',type=int,default=264)
    a=x.parse_args()
    run=datetime.strptime(a.run,'%Y%m%d%H').replace(tzinfo=UTC)
    if run.hour not in (0,12) or not 24<=a.lead<=264 or a.lead%6:raise ValueError('requires long GSM cycle')
    if a.output.exists():raise FileExistsError(a.output)
    with tempfile.TemporaryDirectory(prefix='.jma-long-review-',dir=a.output.parent) as temp:
        out=Path(temp)/'maps';out.mkdir()
        def save(rows,kind,h,stamp,arr,pal,clipped):
            p=out/f'{kind}_{stamp}.webp'
            image(arr,pal,p)
            rows.append(dict(file=p.name,product=kind,lead=h,sha256=digest(p),clipped=clipped))
        result=run_all(a.inputs,run,a.lead,save)
        (out/'manifest.json').write_text(json.dumps(result,indent=2)+'\n')
        out.rename(a.output)
    print({k:result[k] for k in ['run','horizon','publication_ready','by_product','verified_products','max_error_mm']})
if __name__=='__main__': main()
