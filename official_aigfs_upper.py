"""Official AIGFS Z500 and MSLP, with exact grid/time and unit checks.
Absolute fields only; no surface adjustment, no climatology substitution,
no publication or use of another model's fields.
"""
import argparse
import hashlib
import json
import tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
import numpy as np
import requests
from official_aigfs_native import ROOT,grid_array,require,fetch
from render_global_stage import contours,save_webp

def pressure_url(run,h):
    return f'{ROOT}/aigfs.{run:%Y%m%d/%H}/model/atmos/grib2/aigfs.t{run:%H}z.pres.f{h:03d}.grib2'

def z500_range(index):
    entries=[]
    for line in index.splitlines():
        p=line.split(':')
        if len(p)>=5 and p[1].isdigit():entries.append((int(p[1]),p[3],p[4]))
    require(entries and all(a[0]<b[0] for a,b in zip(entries,entries[1:])),'invalid GRIB index')
    found=[i for i,e in enumerate(entries) if e[1]=='HGT' and e[2]=='500 mb']
    require(len(found)==1 and found[0]+1<len(entries),'unique bounded Z500 record not found')
    i=found[0]
    start,end=entries[i][0],entries[i+1][0]-1
    require(0<end-start+1<=8*1048576,'unexpected Z500 record size')
    return start,end

def pressure_message(session,run,h,dest):
    url=pressure_url(run,h)
    with session.get(url+'.idx',timeout=(10,25),allow_redirects=False) as r:
        if r.status_code==404:
            # Fallback bounded full pressure file only if no public index.
            start=end=None
        else:
            r.raise_for_status();require(r.status_code==200 and len(r.content)<1048576,'invalid index response')
            start,end=z500_range(r.text)
    if start is not None:
        with session.get(url,headers={'Range':f'bytes={start}-{end}'},stream=True,timeout=(10,35),allow_redirects=False) as r:
            require(r.status_code==206 and r.headers.get('Content-Range','').startswith(f'bytes {start}-{end}/'),'range not honored')
            b=r.content;require(len(b)==end-start+1,'short GRIB range');dest.write_bytes(b)
    else:
        with session.get(url,stream=True,timeout=(10,45),allow_redirects=False) as r:
            r.raise_for_status();require(r.status_code==200,'unexpected pressure response')
            n=0
            with dest.open('xb') as f:
                for b in r.iter_content(65536):
                    n+=len(b);require(n<=110*1048576,'pressure file too large');f.write(b)
    return url

def decode(path,run,h,field):
    import eccodes as ec
    values=[]
    with path.open('rb') as f:
        while (g:=ec.codes_grib_new_from_file(f)) is not None:
            try:
                get=lambda k:ec.codes_get(g,k)
                short=get('shortName');level=get('typeOfLevel')
                if field=='z500':
                    if not (short in ('gh','hgt') and level=='isobaricInhPa' and int(get('level'))==500):continue
                    factor={'gpm':.1,'m':.1}.get(get('units'))
                    low,high=350,670
                else:
                    if not (short in ('prmsl','msl') and level=='meanSea'):continue
                    factor={'Pa':.01,'hPa':1.}.get(get('units'))
                    low,high=800,1150
                require(factor is not None,'unexpected physical unit')
                require(int(get('dataDate'))==int(run.strftime('%Y%m%d')) and int(get('dataTime'))==run.hour*100,'wrong initialization')
                valid=run+timedelta(hours=h)
                require(int(get('validityDate'))==int(valid.strftime('%Y%m%d')) and int(get('validityTime'))==valid.hour*100 and get('stepType')=='instant','wrong forecast validity')
                require((int(get('Ni')),int(get('Nj')))==(1440,721) and get('gridType')=='regular_ll','wrong grid')
                require(int(get('numberOfMissing'))==0,'missing cells')
                a=grid_array(ec.codes_get_array(g,'latitudes'),ec.codes_get_array(g,'longitudes'),ec.codes_get_values(g)*factor)
                require(low<=float(a.min())<=float(a.max())<=high,'physical range mismatch')
                values.append(a)
            finally:ec.codes_release(g)
    require(len(values)==1,'missing or ambiguous requested GRIB record')
    return values[0]

def main(out):
    now=datetime.now(timezone.utc)
    base=now.replace(hour=now.hour//6*6,minute=0,second=0,microsecond=0)
    h=24
    with requests.Session() as s, tempfile.TemporaryDirectory() as d:
        s.trust_env=False
        for age in (6,12,18,24):
            run=base-timedelta(hours=age)
            surface=Path(d)/'surface.grib2'
            pressure=Path(d)/'pressure.grib2'
            try:su=fetch(s,run,h,surface)
            except FileNotFoundError:continue
            pu=pressure_message(s,run,h,pressure)
            z=decode(pressure,run,h,'z500')
            p=decode(surface,run,h,'mslp')
            break
        else:raise RuntimeError('no fresh AIGFS surface cycle')
        out.mkdir(parents=True,exist_ok=False)
        np.savez_compressed(out/'native.npz',z500_dam=z,mslp_hpa=p)
        pic=out/'z500_absolute_lines.webp'
        digest=save_webp(contours(z),pic)
        report={'model':'aigfs','init_utc':run.isoformat(),'valid_utc':(run+timedelta(hours=h)).isoformat(),
          'lead_hours':h,'grid':[1440,721,-180,-90,.25,.25],
          'source':{'z500':pu,'mslp':su},'source_hashes':{'z500':hashlib.sha256(pressure.read_bytes()).hexdigest(),'mslp':hashlib.sha256(surface.read_bytes()).hexdigest()},
          'fields':{'z500_absolute':{'file':pic.name,'sha256':digest,'units':'dam','min':float(z.min()),'max':float(z.max()),'contour_step_dam':1},
                    'mslp_native':{'units':'hPa','min':float(p.min()),'max':float(p.max())}},
          'array_sha256':hashlib.sha256((out/'native.npz').read_bytes()).hexdigest(),
          'elevation_correction':'not applicable to geopotential on pressure surfaces or reduced mean sea-level pressure',
          'publication_ready':False}
        (out/'manifest.json').write_text(json.dumps(report,indent=2,allow_nan=False))
        print(json.dumps(report,indent=2,allow_nan=False))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);main(p.parse_args().out)
