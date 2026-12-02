"""Accumulate source-native backward-sum intervals from one completed run.

Source contract: https://github.com/open-meteo/open-data#updates-to-real-time-weather-forecasts
Do not infer hours from a fixed nominal resolution or use other cycles.
The completed source timestamp list must contain every boundary. Missing
variables or negative values reject that window; no temporal interpolation.
This is read-only staging, not a publication path.
"""
import argparse
import hashlib
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
import numpy as np
import nwp_maps as N
from global_new_models_probe import SOURCES, LEGACY_MODELS, field_stats, raw_orography, orography_stats
from global_nwp_stage import parse_meta_utc, resolve_cycle
from world_core_products import Identity, Interval, sum_window, due_windows
from world_iran_adapter import correct_iran


def evidence_array_sha256(values):
    """Canonical shape + little-endian float32 bytes, without modifying values."""
    a=np.ascontiguousarray(values,dtype='<f4')
    h=hashlib.sha256()
    h.update(json.dumps({'shape':list(a.shape),'dtype':'<f4'},
                        sort_keys=True,separators=(',',':')).encode('ascii'))
    h.update(b'\n')
    h.update(memoryview(a).cast('B'))
    return h.hexdigest()


def correction_version_sha256():
    """Fingerprint every source file used by the Iran correction calculation."""
    h=hashlib.sha256()
    for name in ('nwp_maps.py','world_iran_adapter.py','world_core_products.py',
                 'global_new_models_probe.py','world_accumulation_stage.py'):
        b=(Path(__file__).resolve().parent/name).read_bytes()
        h.update(name.encode('ascii')+b'\0'+hashlib.sha256(b).digest())
    return h.hexdigest()


def schedule(meta,run,domain=None):
    if meta.get('completed') is not True or resolve_cycle(meta)!=run:
        raise ValueError('completed exact-cycle metadata required')
    if not isinstance(meta.get('valid_times'),list):
        raise ValueError('missing timestamp list')
    leads=[]
    for token in meta['valid_times']:
        hours=(parse_meta_utc(token)-run).total_seconds()/3600
        if hours!=int(hours) or not 0<=hours<=384:
            raise ValueError('invalid forecast time')
        leads.append(int(hours))
    if len(set(leads))!=len(leads):
        raise ValueError('duplicate source timestamps')
    leads=sorted(leads)
    if not leads:
        raise ValueError('empty source timestamp list')
    if domain == 'ncep_aigfs025':
        # NOAA NCO inventory f006 APCP is explicitly a 0-6 hour accumulation.
        # Source: https://www.nco.ncep.noaa.gov/pmb/products/aigfs/aigfs.t00z.sfc.f006.grib2.shtml
        # Only admit a missing analysis boundary when the reported positive
        # schedule is exactly six-hourly. Do not fill missing forecast steps.
        if leads[-1]<6 or [v for v in leads if v>0]!=list(range(6,leads[-1]+1,6)):
            raise ValueError('AIGFS schedule differs from documented six-hour sequence')
        if leads[0]==6: leads.insert(0,0)
    if 0 not in leads:
        raise ValueError('no verified initial boundary; first available lead +%dh'%leads[0])
    return leads


def boundaries(leads,start,end):
    if start not in leads or end not in leads or not start<end:
        raise ValueError('requested window does not align with native timestamps')
    times=[t for t in leads if start<=t<=end]
    return list(zip(times,times[1:]))


def accumulate(identity,variable,leads,start,end,read):
    pairs=boundaries(leads,start,end)
    return sum_window(identity,variable,start,end,(
        Interval(identity,variable,'mm',a,b,read(variable,b)) for a,b in pairs))


def acquire(model,out,boundary,lead=24,max_age=36,domain=None):
    import s3fs
    if not 1<=lead<=384 or not 1<=max_age<=48:
        raise ValueError('invalid lead or max age')
    dom,grid=SOURCES[model]
    if domain is not None and domain!=dom:
        if model=='gfs' and domain=='ncep_gfs013':
            dom,grid=domain,N.GRIDS[domain]
        else:
            raise ValueError('domain outside approved logical model')
    N.GRIDS[dom]=grid
    src=N.S3Source(dom,s3fs.S3FileSystem(anon=True,default_block_size=262144))
    src.i0=src.j0=0;src.i1=src.nx;src.j1=src.ny
    meta=src.jget('latest.json')
    if not meta:raise RuntimeError('no completed source cycle')
    run=resolve_cycle(meta)
    if not timedelta(0)<=datetime.now(timezone.utc)-run<=timedelta(hours=max_age):
        raise RuntimeError('completed source cycle not fresh')
    leads=schedule(meta,run,dom)
    nx,ny,la,lo,dx,dy=grid
    identity=Identity(model,dom,run,(nx,ny,lo,la,dx,dy))
    boundary_bytes=boundary.read_bytes()
    boundary_doc=json.loads(boundary_bytes)
    polys=boundary_doc['polygons']
    # Fingerprint the actual DEM archive used by Region, not a nominal DEM URL.
    dem_path=Path(N.ASSETS)/'dem_iran.npz'
    source_evidence={
        'schema':1,
        'boundary_sha256':hashlib.sha256(boundary_bytes).hexdigest(),
        'boundary_approved':False,
        'dem_sha256':hashlib.sha256(dem_path.read_bytes()).hexdigest(),
        'dem_file':'dem_iran.npz',
        'correction_version_sha256':correction_version_sha256(),
        'orography_path':f'openmeteo/data/{dom}/static/HSURF.om',
        'orography_sha256':None,
        'orography_usable_sha256':None,
        'orography_hash_encoding':'shape/dtype JSON + newline + little-endian float32 array',
        'native_intervals':{},
    }
    oro=None;oro_error=None
    try:
        raw_oro=raw_orography(src)
        source_evidence['orography_sha256']=evidence_array_sha256(raw_oro)
        oro,oro_stats=orography_stats(src,raw_oro)
        source_evidence['orography_usable_sha256']=evidence_array_sha256(oro)
        source_evidence['orography_stats']=oro_stats
        del raw_oro
    except Exception as exc:oro_error=type(exc).__name__
    source_evidence['orography_error']=oro_error
    # At this single lead, read only intervals needed by the scheduled windows.
    # Cache bounded to this lead, do not keep the full forecast horizon in RAM.
    windows=[('precipitation',q) for q in due_windows(run,lead,N.PR_WIN)]
    if model in LEGACY_MODELS:
        windows += [('snowfall_water_equivalent',q) for q in due_windows(run,lead,N.SN_WIN)]
    out.mkdir(parents=True,exist_ok=False)
    results={};missing={}
    from functools import lru_cache
    @lru_cache(maxsize=2)
    def read(variable,end):
        valid=run+timedelta(hours=end)
        raw=src.read(run,valid,[variable])
        if variable not in raw:
            raise ValueError('native field missing at +%dh'%end)
        values,stats=field_stats(src,variable,raw[variable])
        source_evidence['native_intervals'][f'{variable}:{end}']={
            'source_path':src.tpath(run,valid),
            'valid_utc':valid.isoformat(),
            'sha256':evidence_array_sha256(values),
            'stats':stats,
        }
        return values
    for variable,(pid,start,end,scale) in windows:
        try:
            pairs=boundaries(leads,start,end)
            native=accumulate(identity,variable,leads,start,end,read)
        except (ValueError,KeyError,OSError) as exc:
            missing[pid]=str(exc);continue
        arrays={'native_mm':native}
        q={'variable':variable,'interval_start_hours':start,'interval_end_hours':end,'native_intervals':pairs,
           'unit':'mm water equivalent','source_timing':'completed source native backward sums',
           'publication_ready':False,'correction_applied':False,'scale':scale}
        if oro is not None:
            try:
                world,iran,qa=correct_iran(identity,variable,native,oro,polys,allow_partial=True)
                arrays.update(world_mm=world,iran_mm=iran)
                q['terrain_qa']=qa
                q['correction_applied']=bool(qa['complete_iran_correction'])
            except ValueError as exc:q['correction_error']=str(exc)
        else:q['correction_error']=oro_error
        dest=out/(pid+'.npz')
        np.savez_compressed(dest,**arrays)
        q['sha256']=hashlib.sha256(dest.read_bytes()).hexdigest()
        q['native_min']=float(np.nanmin(native));q['native_max']=float(np.nanmax(native))
        results[pid]=q
    result={'model':model,'domain':dom,'init_utc':run.isoformat(),'lead_hours':lead,'grid':identity.grid,
            'source_schedule_hours':leads,'initial_boundary_evidence':('NOAA NCO f006 APCP 0-6 h' if dom=='ncep_aigfs025' else 'source completed timestamp list'),
            'source_metadata_sha256':hashlib.sha256(json.dumps(meta,sort_keys=True).encode()).hexdigest(),
            'boundary_sha256':source_evidence['boundary_sha256'],'source_evidence':source_evidence,'products':results,
            'unavailable':missing,'publication_ready':False}
    (out/'manifest.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
    if not results:raise RuntimeError('no complete native accumulation window')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model',choices=sorted(SOURCES),required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--boundary',type=Path,required=True)
    p.add_argument('--lead',type=int,default=24)
    p.add_argument('--domain',choices=['ncep_gfs013','ncep_gfs025'])
    a=p.parse_args();acquire(a.model,a.out,a.boundary,a.lead,domain=a.domain)
