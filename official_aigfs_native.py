"""Read official NOAA AIGFS surface GRIB, never mix cycles or substitute GFS.
Outputs are native research fields, not publication products.
"""
import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np
import requests

ROOT='https://nomads.ncep.noaa.gov/pub/data/nccf/com/aigfs/prod'
LEADS=(6,12,18,24)
GRID=(721,1440)

def require(ok,msg):
    if not ok: raise ValueError(msg)

def url(run,h):
    require(run.utcoffset()==timedelta(0) and run.hour%6==0 and not run.minute and not run.second and not run.microsecond,'invalid UTC cycle')
    require(h in LEADS,'unexpected forecast lead')
    return f'{ROOT}/aigfs.{run:%Y%m%d/%H}/model/atmos/grib2/aigfs.t{run:%H}z.sfc.f{h:03d}.grib2'

def grid_array(lat,lon,values):
    lat,lon,values=map(np.asarray,(lat,lon,values))
    require(lat.shape==lon.shape==values.shape==(721*1440,), 'unexpected grid length')
    require(np.isfinite(lat).all() and np.isfinite(lon).all() and np.isfinite(values).all(),'nonfinite field')
    y=np.rint((lat+90)*4).astype(np.int64)
    x=np.rint(((lon+180)%360)*4).astype(np.int64)%1440
    require(np.all((y>=0)&(y<721)) and np.allclose(lat,y*.25-90,atol=1e-5,rtol=0)
        and np.allclose((lon+180)%360,x*.25,atol=1e-5,rtol=0),'grid coordinate mismatch')
    idx=y*1440+x
    require(np.unique(idx).size==idx.size,'duplicate/missing coordinate')
    a=np.empty(idx.size,np.float32)
    a[idx]=values
    return a.reshape(GRID)

def decode(path,run,h):
    import eccodes as ec
    records=[]; oro=False
    with path.open('rb') as f:
        while (g:=ec.codes_grib_new_from_file(f)) is not None:
            try:
                get=lambda k:ec.codes_get(g,k)
                require(int(get('dataDate'))==int(run.strftime('%Y%m%d')) and int(get('dataTime'))==run.hour*100,'mixed GRIB cycle')
                if get('typeOfLevel')=='surface' and get('shortName') in ('orog','gh','z'):
                    oro=True
                if (get('parameterCategory'),get('parameterNumber'))!=(1,8) or get('typeOfLevel')!='surface':continue
                require(get('stepType')=='accum' and int(get('endStep'))==h,'unexpected accumulation end')
                start=int(get('startStep'))
                if start!=h-6:continue
                require(int(get('stepUnits'))==1,'step unit is not hours')
                require(get('units') in ('kg m**-2','kg m-2','mm'),'unverified precipitation unit')
                require((int(get('Ni')),int(get('Nj')))==(1440,721) and get('gridType')=='regular_ll','unexpected GRIB grid')
                require(int(get('numberOfMissing'))==0,'GRIB missing cells')
                v=grid_array(ec.codes_get_array(g,'latitudes'),ec.codes_get_array(g,'longitudes'),ec.codes_get_values(g))
                records.append(v)
            finally: ec.codes_release(g)
    require(records,'missing explicit six-hour APCP record')
    require(all(np.array_equal(records[0],v) for v in records[1:]),'ambiguous duplicate six-hour APCP records')
    a=records[0]
    require(float(a.min())>=0,'negative official APCP; no clipping permitted')
    return a,{'duplicate_records':len(records),'min_mm':float(a.min()),'max_mm':float(a.max()),'orography_record_seen':oro}

def fetch(session,run,h,dest):
    p=url(run,h)
    with session.get(p,stream=True,timeout=(10,45),allow_redirects=False) as r:
        if r.status_code in (403,404): raise FileNotFoundError(str(r.status_code))
        r.raise_for_status()
        require(r.status_code==200,'unexpected HTTP status')
        n=0
        with dest.open('xb') as f:
            for b in r.iter_content(65536):
                n+=len(b);require(n<=32*1048576,'surface GRIB too large');f.write(b)
    with dest.open('rb') as f:require(f.read(4)==b'GRIB','not a GRIB file')
    return p

def acquire(out):
    import tempfile
    now=datetime.now(timezone.utc)
    base=now.replace(hour=now.hour//6*6,minute=0,second=0,microsecond=0)
    with requests.Session() as session:
        session.trust_env=False
        for age in (6,12,18,24):
            run=base-timedelta(hours=age)
            arrays={}; rows=[]
            with tempfile.TemporaryDirectory() as d:
                try:
                    for h in LEADS:
                        path=Path(d)/f'f{h:03}.grib2'
                        source=fetch(session,run,h,path)
                        a,qa=decode(path,run,h)
                        arrays[f'p6_{h}']=a
                        rows.append({'lead':h,'interval':[h-6,h],'url':source,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),**qa})
                except FileNotFoundError:continue
            out.mkdir(parents=True,exist_ok=False)
            # Float64 accumulation avoids rounding in the scientific diagnostic.
            total=np.zeros(GRID,np.float64)
            for h in LEADS:
                total+=arrays[f'p6_{h}']
                arrays[f'pacc_{h}']=total.copy()
            np.savez_compressed(out/'native.npz',**arrays)
            meta={'model':'aigfs','source':'NOAA NCEP NOMADS','init_utc':run.isoformat(),'grid':[1440,721,-180,-90,.25,.25],
                'unit':'mm water equivalent','intervals':rows,'sha256':hashlib.sha256((out/'native.npz').read_bytes()).hexdigest(),
                'orography_verified':False,'publication_ready':False,'reason':'Native source verified; source-specific terrain still required'}
            (out/'manifest.json').write_text(json.dumps(meta,indent=2,allow_nan=False))
            print(json.dumps(meta,indent=2,allow_nan=False));return meta
    raise RuntimeError('No single recent NOAA AIGFS cycle with all four native intervals')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True)
    acquire(p.parse_args().out)
