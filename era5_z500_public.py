"""Build one exact valid-date/hour ERA5 reference from the public WB2 archive.

No CDS account or full archive download. Select only 500 hPa and the exact
calendar dates in 1991-2020. Six-hour archive only; other hours must use the
hourly CDS adapter, never nearest-time substitution.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from era5_z500_reference import expected_times, G

STORE = 'gs://weatherbench2/datasets/era5/1959-2023_01_10-wb13-6h-1440x721_with_derived_variables.zarr'

def compute(month, day, hour, out):
    import xarray as xr
    if hour not in (0,6,12,18):
        raise ValueError('public WB2 source is six-hourly; use hourly ERA5 for other hours')
    times=expected_times(month,day,hour)
    if out.exists(): raise FileExistsError(out)
    with xr.open_zarr(STORE, chunks=None, consolidated=True, storage_options={'token':'anon'}) as ds:
        z=ds['geopotential']
        units=str(z.attrs.get('units','')).strip()
        if units not in ('m**2 s**-2','m2 s-2','m^2 s^-2','m**2/s**2','m2/s2','m^2/s^2'):
            raise ValueError('unexpected geopotential units: '+units)
        z=z.sel(level=500)
        if float(z.level.values)!=500: raise ValueError('wrong pressure level')
        lat=np.asarray(z.latitude.values,dtype=np.float64)
        lon=(np.asarray(z.longitude.values,dtype=np.float64)+180)%360-180
        yi,xi=np.argsort(lat),np.argsort(lon)
        lat,lon=lat[yi],lon[xi]
        if not np.array_equal(lat,np.arange(-90,90.01,.25)) or not np.array_equal(lon,np.arange(-180,180,.25)):
            raise ValueError('not the full regular 0.25 degree grid')
        all_times=np.asarray(z.time.values).astype('datetime64[ns]')
        indices=np.searchsorted(all_times,times.astype('datetime64[ns]'))
        if np.any(indices>=len(all_times)) or not np.array_equal(all_times[indices],times.astype('datetime64[ns]')):
            raise ValueError('one or more exact reference timestamps absent')
        total=np.zeros((721,1440),dtype=np.float64)
        for index,stamp in zip(indices,times):
            # Integer indexing before sorting coordinates ensures only one
            # source time-chunk is materialized at once.
            raw=np.asarray(z.isel(time=int(index)).transpose('latitude','longitude').values,dtype=np.float64)
            a=raw[np.ix_(yi,xi)]/G
            if a.shape!=total.shape or not np.isfinite(a).all() or a.min()<3500 or a.max()>6700:
                raise ValueError('invalid reference field at '+str(stamp))
            total+=a
            print('ERA5 sample',str(stamp),flush=True)
    result=(total/len(times)).astype(np.float32)
    out.mkdir(parents=True,exist_ok=False)
    path=out/'z500_reference.npz'
    np.savez_compressed(path,z500_m=result,latitude=lat.astype(np.float32),longitude=lon.astype(np.float32))
    meta={'source':'ERA5','archive':'WeatherBench2','source_uri':STORE,'source_units':units,'base_period':'1991-2020',
          'valid_mmdd':f'{month:02d}-{day:02d}','valid_hour_utc':hour,'temporal_basis':'exact_utc_hour',
          'sample_count':len(times),'sample_times':[str(t) for t in times],'units':'m',
          'grid_shape':list(result.shape),'grid_id':'era5-025-lat-ascending-lon-minus180',
          'bbox_wgs84':[-180,-90,180,90],'min_m':float(result.min()),'max_m':float(result.max()),
          'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
          'verified':False,'publication_ready':False}
    (out/'manifest.json').write_text(json.dumps(meta,indent=2))
    print(json.dumps(meta,indent=2))
    return meta

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('month','day','hour'):p.add_argument('--'+key,type=int,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();compute(a.month,a.day,a.hour,a.out)
