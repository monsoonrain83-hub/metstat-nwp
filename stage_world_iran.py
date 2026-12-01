"""Read a phase45 native probe and stage actual Iran-corrected physical fields.
No upload, no anomaly without real climatology, no invented accumulation window.
"""
import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
import numpy as np
from world_core_products import Identity, height_dam, z500_anomaly
from era5_z500_reference import expected_times
from world_iran_adapter import correct_iran


def align_era5_reference(identity, raw):
    """Bilinear reference-only interpolation on a periodic geographic grid.

    Exact nodes remain exact, longitude wraps at the antimeridian. No
    extrapolation past either pole. Does not establish forecast geolocation.
    """
    raw=np.asarray(raw,dtype=np.float64)
    if raw.shape!=(721,1440) or not np.isfinite(raw).all():
        raise ValueError('reference array incomplete')
    nx,ny,lo,la,dx,dy=identity.grid
    lon=lo+np.arange(nx)*dx
    lat=la+np.arange(ny)*dy
    if np.any(lat<-90-1e-7) or np.any(lat>90+1e-7):
        raise ValueError('model grid extends beyond ERA5 latitude domain')
    xx=((lon+180)%360)/.25
    yy=(np.clip(lat,-90,90)+90)/.25
    if np.allclose(xx,np.rint(xx),atol=1e-7,rtol=0) and np.allclose(yy,np.rint(yy),atol=1e-7,rtol=0):
        return raw[np.ix_(np.rint(yy).astype(int),np.rint(xx).astype(int)%1440)].astype(np.float32),'exact_nodes'
    x0=np.floor(xx).astype(int)%1440
    x1=(x0+1)%1440
    wx=xx-np.floor(xx)
    y0=np.floor(yy).astype(int)
    y1=np.minimum(y0+1,720)
    wy=yy-y0
    # Interpolate longitude first then latitude; bounded intermediate RAM.
    tmp=raw[:,x0]*(1-wx)[None,:]+raw[:,x1]*wx[None,:]
    out=tmp[y0,:]*(1-wy)[:,None]+tmp[y1,:]*wy[:,None]
    if not np.isfinite(out).all():raise ValueError('reference interpolation failed')
    return out.astype(np.float32),'bilinear_periodic_longitude'

def reference_anomaly(identity, valid, forecast, reference):
    meta=json.loads((reference/'manifest.json').read_text())
    path=reference/'z500_reference.npz'
    if hashlib.sha256(path.read_bytes()).hexdigest()!=meta['sha256']:
        raise ValueError('climatology hash mismatch')
    if (meta['source']!='ERA5' or meta['base_period']!='1991-2020' or meta['units']!='m'
        or meta['valid_mmdd']!=valid.strftime('%m-%d') or meta['valid_hour_utc']!=valid.hour
        or valid.minute or valid.second or valid.microsecond):
        raise ValueError('climatology validity, period or unit mismatch')
    times=expected_times(valid.month,valid.day,valid.hour)
    if meta['sample_count']!=len(times) or meta['sample_times']!=[str(t) for t in times]:
        raise ValueError('climatology dates incomplete')
    nx,ny,lo,la,dx,dy=identity.grid
    with np.load(path,allow_pickle=False) as ref:
        lat,lon=ref['latitude'],ref['longitude']
        if not np.array_equal(lat,np.arange(-90,90.01,.25)) or not np.array_equal(lon,np.arange(-180,180,.25)):
            raise ValueError('unexpected reference grid')
        aligned,method=align_era5_reference(identity,ref['z500_m'])
    anomaly,_=z500_anomaly(identity,valid,forecast,aligned,identity.grid,valid,(1991,2020),'ERA5')
    return anomaly,{**meta,'alignment_method':method}


def stage(source, boundary, out, reference=None):
    meta = json.loads((source/'manifest.json').read_text())
    b = json.loads(boundary.read_text())
    rawpath = source/'fields.npz'
    if hashlib.sha256(rawpath.read_bytes()).hexdigest()!=meta['sha256']:
        raise ValueError('native probe hash mismatch')
    nx,ny,la,lo,dx,dy = meta['grid_nx_ny_lat0_lon0_dx_dy']
    identity=Identity(meta['model'],meta['domain'],datetime.fromisoformat(meta['init_utc']),(nx,ny,lo,la,dx,dy))
    if meta['latitude_order']!='south_to_north' or meta['longitude_order']!='west_to_east':
        raise ValueError('unrecognized orientation')
    out.mkdir(parents=True,exist_ok=False)
    data={}; qa={}; missing={}
    with np.load(rawpath,allow_pickle=False) as fields:
        for variable in meta['correction_fields']:
            if variable not in fields or 'source_orography' not in fields:
                missing[variable]='native field or orography unavailable'
                continue
            try:
                world,iran,q=correct_iran(identity,variable,fields[variable],fields['source_orography'],b['polygons'],allow_partial=True)
            except ValueError as exc:
                missing[variable]=str(exc)
                continue
            data[variable+'_world']=world
            data[variable+'_iran']=iran
            q['interval_verified']=False if variable!='temperature_2m' else None
            qa[variable]=q
        if 'geopotential_height_500hPa' in fields:
            data['z500_absolute_dam']=height_dam(identity,fields['geopotential_height_500hPa'],'m')
        missing['z500_anomaly']='actual verified ERA5 1991-2020 reference not supplied'
        if reference is not None and 'geopotential_height_500hPa' in fields:
            try:
                data['z500_anomaly_dam'],refmeta=reference_anomaly(identity,datetime.fromisoformat(meta['valid_utc']),fields['geopotential_height_500hPa'],reference)
                qa['z500_anomaly']={'base_period':'1991-2020','reference_sha256':refmeta['sha256'],'alignment_method':refmeta['alignment_method'],'publication_ready':False}
                del missing['z500_anomaly']
            except ValueError as exc:
                missing['z500_anomaly']=str(exc)
    dest=out/'corrected.npz'
    np.savez_compressed(dest,**data)
    result={'model':meta['model'],'init_utc':meta['init_utc'],'valid_utc':meta['valid_utc'],
        'source_manifest_sha256':hashlib.sha256((source/'manifest.json').read_bytes()).hexdigest(),
        'source_domain':identity.domain,'native_grid':identity.grid,
        'boundary_source':b['source'],'boundary_sha256':hashlib.sha256(boundary.read_bytes()).hexdigest(),
        'boundary_verified_for_publication':False,'geometry_independently_verified':False,
        'fields':list(data),'quality':qa,'missing':missing,'publication_ready':False,
        'sha256':hashlib.sha256(dest.read_bytes()).hexdigest()}
    (out/'manifest.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
    if not data: raise RuntimeError('no usable corrected/height field')
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('source','boundary','out'):p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--reference',type=Path)
    a=p.parse_args();stage(a.source,a.boundary,a.out,a.reference)
