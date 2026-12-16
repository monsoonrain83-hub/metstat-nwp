"""Stage GFS World temperature and four wind levels from exact UCAR native data."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlencode
import argparse,hashlib,json
import numpy as np
from netCDF4 import Dataset
from gfs_ucar import BASE,COLLECTION,read_native,native_url
from world_weather import KNOT,TEMP,WIND_500,WIND_TOP,paint,overlay,_save
from render_ifs_world import grid
PRODUCTS=('t2m','w200','w250','w300','w500')
WIND=('u-component_of_wind_isobaric','v-component_of_wind_isobaric')
SURFACE={'msl':(('Pressure_reduced_to_MSL_msl',),None,None,'Pa'),'rh2':(('Relative_humidity_height_above_ground',),2,'m','%'),'w10':(('u-component_of_wind_height_above_ground','v-component_of_wind_height_above_ground'),10,'m','m/s')}

def field_specs(product):
    if product in SURFACE:return SURFACE[product]
    if product=='t2m':
        return ('Temperature_height_above_ground',),2,'m','K'
    if product in PRODUCTS:
        return WIND,int(product[1:])*100,'Pa','m/s'
    raise ValueError('unsupported GFS descriptor')

def query(run,lead,product):
    names,z,_,_=field_specs(product)
    native_url(run,lead,500)  # UTC/native cycle and forecast lead constraints
    t=(run+timedelta(hours=lead)).strftime('%Y-%m-%dT%H:%M:%SZ')
    args={'var':list(names),'time':t,'accept':'netcdf4'}
    if z is not None:args['vertCoord']=z
    return f'{BASE}/ncss/grid/{COLLECTION}/GFS_Global_0p25deg_{run:%Y%m%d_%H}00.grib2?'+urlencode(args,doseq=True)

def decode(path,run,lead,product):
    names,z,zunits,units=field_specs(product)
    ref_units=run.strftime('Hour since %Y-%m-%dT%H:%M:%SZ')
    with Dataset(path) as ds:
        def get(n,u):
            a=ds.variables[n]
            if getattr(a,'units',None)!=u:raise ValueError(f'{n}: incompatible source units')
            return a
        if float(get('reftime',ref_units)[...])!=0:raise ValueError('not this model initialization')
        if not np.array_equal(get('latitude','degrees_north')[:],np.linspace(90,-90,721)) or not np.array_equal(get('longitude','degrees_east')[:],np.arange(1440)*.25):
            raise ValueError('unexpected World grid')
        out=[]
        for n in names:
            v=get(n,units); dims=v.dimensions
            if len(dims)!=(3 if z is None else 4) or dims[-2:]!=('latitude','longitude'):
                raise ValueError('unexpected native array dimensions')
            if not np.array_equal(get(dims[0],ref_units)[:],[lead]):raise ValueError('wrong validity lead')
            if z is not None and not np.array_equal(get(dims[1],zunits)[:],[z]):raise ValueError('wrong vertical level')
            a=v[:].squeeze()
            if a.shape!=(721,1440) or np.ma.is_masked(a) or not np.isfinite(a).all():
                raise ValueError('missing or malformed pixels')
            if product=='t2m' and (np.min(a)<170 or np.max(a)>335):raise ValueError('bad temperature')
            if units=='m/s' and np.max(np.abs(a))>160:raise ValueError('bad wind')
            if product=='msl' and (np.min(a)<83000 or np.max(a)>115000):raise ValueError('bad mean-sea pressure')
            if product=='rh2' and (np.min(a)<0 or np.max(a)>105):raise ValueError('bad near-surface humidity')
            out.append(np.roll(np.asarray(a),-720,axis=1))
        return out

def build(run,leads,src,out,palette):
    pal=json.loads(palette.read_bytes()); out.mkdir(parents=True,exist_ok=False)
    receipts=[]
    for h in leads:
        t=run+timedelta(hours=h)
        pfile=src/f'f{h:03d}-0.body'
        (sp,)=read_native(pfile,run,h,0)
        for prod in PRODUCTS:
            file=src/f'f{h:03d}-{prod}.body'
            if not file.is_file():continue
            data=decode(file,run,h,prod)
            if prod=='t2m':
                result=paint(grid(data[0]-273.15,np.ones(sp.shape,bool)),pal['wu_temp'],TEMP);unit='°C'
            else:
                lev=int(prod[1:]); above=sp>=100*lev
                u,v=[grid(c*KNOT,above) for c in data]; speed=np.hypot(u,v)
                if lev==500:
                    result=paint(speed*(3.6/KNOT),pal['herbie_wind'],WIND_500);unit='km/h'
                else:
                    result=paint(speed,pal['tt_windup'],WIND_TOP);unit='kt'
                result=overlay(result,kind=prod,u=u,v=v)
            dest=out/f'{prod}_{t:%Y%m%d%H}.webp'
            def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
            sources=[{'url':query(run,h,prod),'sha256':sha(file)}]
            if prod!='t2m':sources.append({'url':native_url(run,h,0),'sha256':sha(pfile)})
            receipts.append({'file':dest.name,'product':prod,'run':f'{run:%Y%m%d%H}','lead':h,'valid':t.isoformat(),'units':unit,'source':sources,**_save(result,dest)})
        surface_files={k:src/f'f{h:03d}-{k}.body' for k in SURFACE}
        if all(f.is_file() for f in surface_files.values()):
            [mslp]=decode(surface_files['msl'],run,h,'msl')
            [rh]=decode(surface_files['rh2'],run,h,'rh2')
            uw,vw=decode(surface_files['w10'],run,h,'w10')
            full=np.ones(sp.shape,bool)
            from world_weather import RH
            result=overlay(paint(grid(np.clip(rh,0,100),full),pal['wu_rh'],RH),kind='sfc',u=grid(uw*KNOT,full),v=grid(vw*KNOT,full),p=grid(mslp/100,full))
            dest=out/f'sfc_{t:%Y%m%d%H}.webp'
            sources=[{'url':query(run,h,k),'sha256':hashlib.sha256(f.read_bytes()).hexdigest()} for k,f in surface_files.items()]
            receipts.append({'file':dest.name,'product':'sfc','run':f'{run:%Y%m%d%H}','lead':h,'valid':t.isoformat(),'units':'%','source':sources,**_save(result,dest)})
    (out/'render-receipt.json').write_text(json.dumps(receipts,indent=2))
    return receipts

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--src',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--palette',type=Path,required=True)
    p.add_argument('--lead',type=int,nargs='+',required=True)
    p.add_argument('--run',type=datetime.fromisoformat,required=True)
    a=p.parse_args()
    print('Staged samples only:',len(build(a.run,a.lead,a.src,a.out,a.palette)))
