"""Native GFS 0.25° via exact-run UCAR NCSS, no alternate-cycle fallback."""
import argparse,hashlib,json,tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import urlopen

import numpy as np
from netCDF4 import Dataset
from world_cycle import ucar_run_listed
from render_ifs_world import render_frame,palette_at

BASE='https://thredds.ucar.edu/thredds'
COLLECTION='grib/NCEP/GFS/Global_0p25deg'
CATALOG=f'{BASE}/catalog/{COLLECTION}/catalog.xml'
UTC=timezone.utc
LEVELS=(500,700,850)
VARS=('Geopotential_height_isobaric','Relative_humidity_isobaric')

def native_url(run: datetime,lead: int,level: int) -> str:
    """Use a full globe with native spacing and the explicit date+cycle partition."""
    if (run.utcoffset()!=timedelta(0) or run.hour not in (0,6,12,18) or run.minute or run.second or run.microsecond
        or type(lead)is not int or lead%6 or not 6<=lead<=384 or level not in (*LEVELS,0)):
        raise ValueError('invalid GFS run, lead or level')
    valid=run+timedelta(hours=lead)
    args={'var':list(VARS) if level else ['Pressure_surface'],'time':valid.strftime('%Y-%m-%dT%H:%M:%SZ'),'accept':'netcdf4'}
    if level: args['vertCoord']=str(level*100)
    return f'{BASE}/ncss/grid/{COLLECTION}/GFS_Global_0p25deg_{run:%Y%m%d_%H}00.grib2?'+urlencode(args,doseq=True)

def retrieve(url: str,limit: int) -> bytes:
    with urlopen(url,timeout=22) as f:
        if f.geturl()!=url:raise ValueError('redirected to a different resource')
        b=f.read(limit+1)
    if len(b)>limit:raise ValueError('native source response above cap')
    return b

def read_native(path: Path,run: datetime,lead: int,level: int) -> tuple[np.ndarray,...]:
    """Match forecast reference and time, units, pressure and exact native globe."""
    units=run.strftime('Hour since %Y-%m-%dT%H:%M:%SZ')
    with Dataset(path) as d:
        def var(n,unit):
            v=d.variables[n]
            if getattr(v,'units',None)!=unit:raise ValueError('units mismatch '+n)
            return v
        if float(var('reftime',units)[...])!=0: raise ValueError('wrong forecast initialization')
        lat=var('latitude','degrees_north')[:];lon=var('longitude','degrees_east')[:]
        if not np.array_equal(lat,np.linspace(90,-90,721)) or not np.array_equal(lon,np.arange(1440)*.25):
            raise ValueError('not a native 0.25 degree full globe')
        if level and not np.array_equal(var('isobaric','Pa')[:],np.array([level*100])):
            raise ValueError('wrong pressure level')
        selected=[]
        for n,u in zip(VARS,('gpm','%')) if level else [('Pressure_surface','Pa')]:
            v=var(n,u)
            dims=v.dimensions
            if tuple(dims[1:])!=(('isobaric','latitude','longitude') if level else ('latitude','longitude')):
                raise ValueError('unexpected native array dimensions')
            if not np.array_equal(var(dims[0],units)[:],np.array([lead])):
                raise ValueError('wrong native validity lead')
            a=v[:].squeeze()
            if a.shape!=(721,1440) or np.ma.is_masked(a) or not np.isfinite(a).all():
                raise ValueError('missing native pixels')
            a=np.asarray(a)
            if n=='Pressure_surface' and not 28000<=float(a.min())<=float(a.max())<=115000:
                raise ValueError('unphysical pressure')
            # 0..359.75 to -180..179.75, before subpixel World raster sampling.
            selected.append(np.roll(a,-720,axis=1))
    return tuple(selected)

def inputs(run:datetime,lead:int,cache:Path|None=None) -> dict[int,tuple[tuple[np.ndarray,...],dict]]:
    """Fetch bounded parallel files, then decode serially for libnetCDF thread safety."""
    urls={l:native_url(run,lead,l) for l in (*LEVELS,0)}
    if cache is None:
        with ThreadPoolExecutor(max_workers=3) as pool:
            raw=dict(zip(urls,pool.map(lambda u:retrieve(u,6_000_000),urls.values())))
    else:
        # Replay fixtures are captured from these exact NCSS queries and every
        # file is independently bound to its embedded initialization/valid time.
        raw={l:(cache/f'f{lead:03d}-{l}.body').read_bytes() for l in urls}
    result={}
    with TemporaryDirectory() as d:
        for l,b in raw.items():
            path=Path(d)/f'native-{l}.nc';path.write_bytes(b)
            a=read_native(path,run,lead,l)
            result[l]=(a,{'url':urls[l],'sha256':hashlib.sha256(b).hexdigest(),'bytes':len(b),'level':l})
    return result

def build(run:datetime,leads:list[int],output:Path,palettes:Path,cache:Path|None=None)->list[dict]:
    """Stage only. The host publisher independently rejects noncontiguous releases."""
    if output.exists():raise ValueError('isolated output already exists')
    if cache is None and not ucar_run_listed(retrieve(CATALOG,512000),run):
        raise ValueError('requested GFS cycle not advertised on UCAR')
    pal=palette_at(palettes)
    receipts=[]
    with TemporaryDirectory(dir=output.parent,prefix='.gfs-world-build-') as d:
        stage=Path(d)/'ready';stage.mkdir()
        for h in list(dict.fromkeys(leads)):
            native=inputs(run,h,cache)
            (sp,),sp_receipt=native[0]
            valid=run+timedelta(hours=h)
            for lev in LEVELS:
                (z,rh),src=native[lev];name=f'z{lev}_{valid:%Y%m%d%H}.webp'
                check=render_frame(z,rh,sp,lev,stage/name,pal)
                receipts.append({'product':f'z{lev}','run':run.strftime('%Y%m%d%H'),'lead':h,'valid':valid.isoformat(),'file':name,'source':[src,sp_receipt],**check})
        (stage/'render-receipt.json').write_text(json.dumps(receipts,indent=2),encoding='utf-8')
        if output.exists():raise ValueError('isolated stage appeared')
        stage.rename(output)
    return receipts

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--run',type=datetime.fromisoformat,required=True)
    cli.add_argument('--lead',type=int,nargs='+',required=True)
    cli.add_argument('--out',type=Path,required=True)
    cli.add_argument('--palette',type=Path,required=True)
    cli.add_argument('--cache',type=Path)
    a=cli.parse_args()
    print(f'{len(build(a.run,a.lead,a.out,a.palette,a.cache))} genuine GFS World tiles staged.')
