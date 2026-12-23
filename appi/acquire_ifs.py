"""Generic IFS Open Data weather source reader (0.1/0.25°).
Data planning and exact cycle/cadence/field validation only. No publisher calls."""
from pathlib import Path
import json,hashlib,numpy as np
from urllib.request import Request,urlopen
from manifest import parse
from source_plan import source_plan
WIND={'10u','10v','100u','100v','u','v'}
def acquire_ifs(ifs_cycle,cams_cycle,resolution,cache,index_cache,*,duration=72,include_vertical=False,include_environment=False,allow_network=True,bbox=None):
 import eccodes as ec
 plan=source_plan(ifs_cycle,cams_cycle,resolution,duration=duration)
 init=parse(ifs_cycle);cache=Path(cache);idx=Path(index_cache);cache.mkdir(exist_ok=True,parents=True);idx.mkdir(exist_ok=True,parents=True)
 bbox=bbox or ((43,64,24.5,40) if resolution==.1 else (-14,80,8,64))
 lon=np.round(np.arange(bbox[0],bbox[1]+resolution/2,resolution),6);lat=np.round(np.arange(bbox[2],bbox[3]+resolution/2,resolution),6)
 nx,ny=(3600,1801) if resolution==.1 else (1440,721); tag='0p1' if resolution==.1 else '0p25'
 fields={};receipt=[];total=0
 for item in plan['ifs_index_plan']:
  h=item['lead'];rows=[]
  for typ,key in [('sfc','sfc_index'),('pl','pl_index')] if resolution==.1 else [('all','index')]:
   url=item[key];p=idx/f'ifs_{tag}_{h:02d}_{typ}.index'
   if not p.exists():
    if not allow_network:raise ValueError('index unavailable')
    with urlopen(url,timeout=15) as f:
     b=f.read(1_000_000);assert f.status==200 and len(b)<1_000_000
    p.write_bytes(b)
   rows.extend((json.loads(l),url[:-6]+'.grib2')for l in p.read_text().splitlines() if l)
  chosen=[]
  for r,url in rows:
   n=r['param'];lv=r.get('levelist')
   take=(r['levtype']=='sfc' and n in ('10u','10v','100u','100v','tp','sp')) or (r['levtype']=='pl' and n in ('u','v') and lv=='500')
   if include_vertical:take|=(r['levtype']=='sfc' and (n=='2t' or n=='z' and h==0)) or (r['levtype']=='pl' and n in ('t','gh') and lv in ('1000','925','850','700'))
   if include_environment:take|=(r['levtype']=='sfc' and (n in ('2d','msl','sd') or n=='lsm' and h==0)) or (r['levtype']=='sol' and n=='vsw' and lv=='1')
   if take:chosen.append((r,url))
  assert len(chosen)==8+(9 if include_vertical else 0)+(1 if include_vertical and h==0 else 0)+(4 if include_environment else 0)+(1 if include_environment and h==0 else 0)
  for r,url in chosen:
   assert (r['date'],r['time'],r['step'],r['type'],r['domain'])==(init.strftime('%Y%m%d'),init.strftime('%H%M'),str(h),'fc','g')
   n=r['param'];key=n+('_'+r['levelist'] if n in ('gh','t') else '')
   offset,size=r['_offset'],r['_length'];end=offset+size-1;total+=size
   if total>650_000_000:raise ValueError('per-run bounded bytes')
   p=cache/f'{h:02d}_{key}.grib2'
   if not p.exists():
    if not allow_network:raise ValueError('GRIB unavailable')
    with urlopen(Request(url,headers={'Range':f'bytes={offset}-{end}'}),timeout=40) as f:
     assert f.status==206 and f.headers['Content-Range'].startswith(f'bytes {offset}-{end}/');b=f.read(size+1)
    assert len(b)==size;p.write_bytes(b)
   b=p.read_bytes();assert len(b)==size and b[:4]==b'GRIB' and b[-4:]==b'7777' and int.from_bytes(b[8:16],'big')==size
   with open(p,'rb') as f:
    g=ec.codes_grib_new_from_file(f);assert g
    try:
     md={k:ec.codes_get(g,k)for k in ('shortName','units','typeOfLevel','level','dataDate','dataTime','startStep','endStep','stepType','Ni','Nj','iDirectionIncrementInDegrees','jDirectionIncrementInDegrees','latitudeOfFirstGridPointInDegrees','longitudeOfFirstGridPointInDegrees','jScansPositively','iScansNegatively','jPointsAreConsecutive','alternativeRowScanning','numberOfMissing')}
     assert (md['dataDate'],md['dataTime'],md['endStep'],md['Ni'],md['Nj'])==(int(init.strftime('%Y%m%d')),int(init.strftime('%H%M')),h,nx,ny)
     assert md['shortName']==n and md['iDirectionIncrementInDegrees']==md['jDirectionIncrementInDegrees']==resolution
     assert not md['jPointsAreConsecutive'] and not md['alternativeRowScanning']
     ii=np.rint(((lon-md['longitudeOfFirstGridPointInDegrees'])*(-1 if md['iScansNegatively'] else 1))%360/resolution).astype(int)%nx
     jj=np.rint((lat-md['latitudeOfFirstGridPointInDegrees'])*(1 if md['jScansPositively'] else -1)/resolution).astype(int);assert np.all((jj>=0)&(jj<ny))
     if r['levtype']=='pl':assert md['typeOfLevel']=='isobaricInhPa' and md['level']==int(r['levelist'])
     elif n=='msl':assert md['typeOfLevel']=='meanSea' and md['level']==0
     elif n=='vsw':assert md['typeOfLevel']=='soilLayer' and md['level']==1
     else:assert md['typeOfLevel']==('surface' if n in ('sp','tp','z','sd','lsm') else 'heightAboveGround') and md['level']==(0 if n in ('sp','tp','z','sd','lsm') else 2 if n in ('2t','2d') else 100 if n in ('100u','100v') else 10)
     a=ec.codes_get_values(g).reshape(ny,nx)[np.ix_(jj,ii)]
     if md['numberOfMissing']:
      mv=ec.codes_get(g,'missingValue');a=np.where(a==mv,np.nan,a)
     if n=='tp':assert md['units']=='m' and md['startStep']==0 and md['stepType']=='accum';a*=1000
     elif n in WIND:assert 'm s' in md['units']
     elif n=='sp':assert md['units']=='Pa'
     elif n in ('t','2t','2d'):assert md['units']=='K'
     elif n=='msl':assert md['units']=='Pa'
     elif n=='vsw':assert md['units']=='m**3 m**-3'
     elif n=='sd':assert md['units']=='m of water equivalent'
     elif n=='lsm':assert md['units']=='(0 - 1)'
     elif n=='gh':assert md['units'] in ('gpm','m')
     elif n=='z':assert md['units']=='m**2 s**-2';a/=9.80665
    finally:ec.codes_release(g)
    assert ec.codes_grib_new_from_file(f) is None
   fields[h,key]=a
   receipt.append({'lead':h,'key':key,'source_url':url,'sha256':hashlib.sha256(b).hexdigest(),'bytes':size,'metadata':md})
 return {'lat':lat,'lon':lon,'fields':fields},receipt
