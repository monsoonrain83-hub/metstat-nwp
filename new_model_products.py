"""Produce actual new-model rasters independently of AIFS release.
No live writes: current host signed policy authorizes AIFS only.
Preserve protected Iran boundaries, native grids, and existing temperature scale.
Do not discard valid upper fields merely because another product is unavailable.
"""
import argparse,hashlib,json
from datetime import datetime,timedelta,timezone
from pathlib import Path
import tempfile
import numpy as np
import requests
import nwp_maps as N
from world_core_products import Identity,height_dam
from world_iran_adapter import correct_iran
from global_new_models_probe import SOURCES,raw_orography,orography_stats,field_stats
from global_nwp_stage import resolve_cycle,parse_meta_utc
from world_stream_cycle import native_mask
from site_iran_boundary import acquire as get_boundary
from render_global_stage import scale_rgba,save_webp,contours
from official_aigfs_native import fetch
from official_aigfs_upper import pressure_message,decode
from release_aifs_cycle import protected_boundary

def sha(b):return hashlib.sha256(b).hexdigest()
def save(out,name,rgba,meta):
    dest=out/name
    return {'file':name,'sha256':save_webp(rgba,dest),'bytes':dest.stat().st_size,**meta}

def om_model(model,out,boundary,leads):
    import s3fs
    raw=boundary.read_bytes();protected_boundary(raw);polys=json.loads(raw)['polygons']
    domain,grid=SOURCES[model];N.GRIDS[domain]=grid
    src=N.S3Source(domain,s3fs.S3FileSystem(anon=True,default_block_size=262144))
    src.i0=src.j0=0;src.i1=src.nx;src.j1=src.ny
    meta=src.jget('latest.json');run=resolve_cycle(meta)
    if meta.get('completed') is not True or not timedelta(0)<=datetime.now(timezone.utc)-run<=timedelta(hours=36):
        raise ValueError('no fresh completed run')
    available={parse_meta_utc(v) for v in meta['valid_times']}
    nx,ny,la,lo,dx,dy=grid
    identity=Identity(model,domain,run,(nx,ny,lo,la,dx,dy))
    mask=native_mask(identity,polys)
    oro=None;oro_error=None
    try:
        raw_oro=raw_orography(src);oro,_=orography_stats(src,raw_oro)
        oro_sha=sha(np.ascontiguousarray(raw_oro,dtype='<f4').tobytes())
    except Exception as e:
        oro_error=type(e).__name__;oro_sha=None
    frames=[];issues=[]
    for h in leads:
        valid=run+timedelta(hours=h)
        if valid not in available:
            issues.append({'lead':h,'reason':'not a native time'});continue
        data=src.read(run,valid,['temperature_2m','geopotential_height_500hPa'])
        common={'lead':h,'valid_utc':valid.isoformat(),'source':src.tpath(run,valid)}
        if 'temperature_2m' in data and oro is not None:
            try:
                t,_=field_stats(src,'temperature_2m',data['temperature_2m'])
                w,_,qa=correct_iran(identity,'temperature_2m',t,oro,polys)
                if not np.isfinite(w).all() or not qa['complete_iran_correction'] or not np.array_equal(w[~mask],t[~mask]):
                    raise ValueError('incomplete temperature correction')
                frames.append(save(out,f't2m_{valid:%Y%m%d%H}.webp',scale_rgba(w,'temp'),
                    {**common,'product':'t2m','palette':'temp','units':'°C','terrain_qa':qa,'native_sha256':sha(t.tobytes()),'corrected_sha256':sha(w.tobytes())}))
            except ValueError as e:issues.append({'lead':h,'product':'t2m','reason':str(e)[:200]})
        else:issues.append({'lead':h,'product':'t2m','reason':oro_error or 'native field missing'})
        if 'geopotential_height_500hPa' in data:
            try:
                z,_=field_stats(src,'geopotential_height_500hPa',data['geopotential_height_500hPa'])
                z=height_dam(identity,z,'m')
                if not np.isfinite(z).all():raise ValueError('incomplete upper field')
                frames.append(save(out,f'z500_absolute_lines_{valid:%Y%m%d%H}.webp',contours(z),
                    {**common,'product':'z500_absolute_lines','units':'dam','elevation_correction':'not applicable','native_sha256':sha(z.tobytes())}))
            except ValueError as e:issues.append({'lead':h,'product':'z500_absolute_lines','reason':str(e)[:200]})
        else:issues.append({'lead':h,'product':'z500_absolute_lines','reason':'native field missing'})
    return {'model':model,'domain':domain,'run':run.isoformat(),'grid':list(identity.grid),
        'boundary_sha256':sha(raw),'orography_sha256':oro_sha,'frames':frames,'unavailable':issues}

def aigfs_model(out,leads):
    now=datetime.now(timezone.utc);base=now.replace(hour=now.hour//6*6,minute=0,second=0,microsecond=0)
    frames=[];issues=[]
    with requests.Session() as s:
        s.trust_env=False
        # Pin one cycle for every lead. No substitution when a later file is missing.
        run=None
        for age in (6,12,18,24):
            candidate=base-timedelta(hours=age)
            with tempfile.TemporaryDirectory() as td:
                try:fetch(s,candidate,max(leads),Path(td)/'surface.grib2')
                except FileNotFoundError:continue
                run=candidate;break
        if run is None:raise ValueError('no complete NOAA horizon')
        for h in leads:
            valid=run+timedelta(hours=h)
            with tempfile.TemporaryDirectory() as td:
                sf=Path(td)/'surface.grib2';pf=Path(td)/'pressure.grib2'
                su=fetch(s,run,h,sf);pu=pressure_message(s,run,h,pf)
                z=decode(pf,run,h,'z500');p=decode(sf,run,h,'mslp')
                frames.append(save(out,f'z500_absolute_lines_{valid:%Y%m%d%H}.webp',contours(z),
                    {'lead':h,'valid_utc':valid.isoformat(),'product':'z500_absolute_lines','units':'dam','source':pu,'grib_sha256':sha(pf.read_bytes()),'native_sha256':sha(z.tobytes()),'elevation_correction':'not applicable'}))
                dest=out/f'mslp_{valid:%Y%m%d%H}.npz'
                np.savez_compressed(dest,mslp_hpa=p)
                frames.append({'lead':h,'valid_utc':valid.isoformat(),'product':'mslp_native','units':'hPa','source':su,
                    'file':dest.name,'sha256':sha(dest.read_bytes()),'grib_sha256':sha(sf.read_bytes()),'bytes':dest.stat().st_size,
                    'min':float(p.min()),'max':float(p.max()),'elevation_correction':'not applicable'})
    return {'model':'aigfs','domain':'ncep_aigfs025','run':run.isoformat(),'grid':[1440,721,-180,-90,.25,.25],'frames':frames,
        'unavailable':[{'product':'t2m/precipitation','reason':'verified source terrain absent; cannot substitute GFS terrain'}]}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--model',choices=['jma','arpege','aigfs'],required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--boundary',type=Path);p.add_argument('--leads',nargs='+',type=int,default=[6,12,18,24])
    a=p.parse_args()
    if sorted(set(a.leads))!=a.leads or not 1<=len(a.leads)<=8 or any(h<6 or h>240 or h%6 for h in a.leads):raise ValueError('invalid lead list')
    a.out.mkdir(parents=True,exist_ok=False)
    if a.model=='aigfs':result=aigfs_model(a.out,a.leads)
    else:
        if a.boundary is None:raise ValueError('protected boundary required')
        result=om_model(a.model,a.out,a.boundary,a.leads)
    result.update(publication_ready=False,reason='current live policy only authorizes reviewed AIFS precipitation; upper products must not be mislabeled as existing RH+Z500 or anomaly products')
    (a.out/'manifest.json').write_text(json.dumps(result,indent=2,allow_nan=False,ensure_ascii=False))
    print(json.dumps({'model':result['model'],'run':result['run'],'grid':result['grid'],'products':{p:sum(f['product']==p for f in result['frames']) for p in sorted({f['product'] for f in result['frames']})},'unavailable':result['unavailable']},ensure_ascii=False))
    if not result['frames']:raise RuntimeError('no valid source product')
