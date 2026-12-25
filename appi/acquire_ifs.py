"""Generic IFS Open Data weather source reader (0.1/0.25°).
Data planning and exact cycle/cadence/field validation only. No publisher calls."""
from pathlib import Path
import json,hashlib,numpy as np
from urllib.request import Request,urlopen
from urllib.error import URLError
from http.client import RemoteDisconnected
from concurrent.futures import ThreadPoolExecutor
from threading import Event,Lock
import os,tempfile,errno
from manifest import parse
from source_plan import source_plan
WIND={'10u','10v','100u','100v','u','v'}
def _atomic_bytes(path,data):
 # Sync the completed file before replace; close first for Windows compatibility.
 # POSIX directory sync makes the rename durable on filesystems supporting it.
 tmp=None
 try:
  with tempfile.NamedTemporaryFile(dir=path.parent,prefix=path.name+'.',delete=False) as f:
   tmp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
  os.replace(tmp,path)
  if os.name=='posix' and hasattr(os,'O_DIRECTORY'):
   try:
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
   except OSError as e:
    if e.errno not in (errno.EINVAL,errno.ENOTSUP,errno.EOPNOTSUPP):raise
 finally:
  if tmp is not None:tmp.unlink(missing_ok=True)
def _check_message(b,size):
 if len(b)!=size or b[:4]!=b'GRIB' or b[-4:]!=b'7777' or int.from_bytes(b[8:16],'big')!=size:
  raise ValueError('GRIB envelope/size mismatch')
def _expected(h,vertical,environment):
 w={('sfc',n,None) for n in ('10u','10v','100u','100v','tp','sp')}|{('pl',n,'500') for n in ('u','v')}
 if vertical:
  w|={('sfc','2t',None)}|{('pl',n,lv) for n in ('t','gh') for lv in ('1000','925','850','700')}
  if h==0:w.add(('sfc','z',None))
 if environment:
  w|={('sfc',n,None) for n in ('2d','msl','sd')}|{('sol','vsw','1')}
  if h==0:w.add(('sfc','lsm',None))
 return w
def _plan_groups(plan,init,resolution,cache,idx,vertical,environment,allow_network):
 # Validate the entire source plan and total byte budget before any GRIB GET.
 tag='0p1' if resolution==.1 else '0p25';groups=[];total=0
 for item in plan['ifs_index_plan']:
  h=item['lead'];rows=[];want=_expected(h,vertical,environment);found=set();chosen=[];ranges={}
  for typ,key in [('sfc','sfc_index'),('pl','pl_index')] if resolution==.1 else [('all','index')]:
   url=item[key];p=idx/f'ifs_{tag}_{h:02d}_{typ}.index'
   if not p.exists():
    if not allow_network:raise ValueError('index unavailable')
    with urlopen(url,timeout=15) as f:
     b=f.read(1_000_001)
     if f.status!=200 or not 0<len(b)<=1_000_000:raise ValueError('index status/size')
    _atomic_bytes(p,b)
   if not 0<p.stat().st_size<=1_000_000:raise ValueError('index size')
   rows.extend((json.loads(l),url[:-6]+'.grib2') for l in p.read_text().splitlines() if l)
  for r,url in rows:
   n=r['param'];lv=r.get('levelist') if r['levtype']!='sfc' else None;identity=(r['levtype'],n,lv)
   if identity not in want:continue
   if identity in found:raise ValueError('duplicate source field')
   if (r['date'],r['time'],r['step'],r['type'],r.get('stream'),r['domain'])!=(init.strftime('%Y%m%d'),init.strftime('%H%M'),str(h),'fc','oper','g'):raise ValueError('wrong source identity')
   found.add(identity);key=n+('_'+lv if n in ('gh','t') else '');offset,size=r['_offset'],r['_length']
   if type(offset) is not int or type(size) is not int or offset<0 or size<=0:raise ValueError('invalid range')
   for a,b in ranges.setdefault(url,[]):
    if offset<b and a<offset+size:raise ValueError('overlapping selected ranges')
   ranges[url].append((offset,offset+size));total+=size
   if total>650_000_000:raise ValueError('per-run bounded bytes')
   chosen.append((r,url,key,offset,size,cache/f'{h:02d}_{key}.grib2'))
  if found!=want:raise ValueError('missing source fields')
  groups.append((h,chosen))
 return groups
def _validate_repair(r,b,resolution):
 # A replacement for an already invalid cache must be a real decodable exact
 # field before overwriting it. Main decoder still applies all scientific checks.
 import eccodes as ec
 g=ec.codes_new_from_message(b)
 if not g:raise ValueError('replacement GRIB decode')
 try:
  md={k:ec.codes_get(g,k) for k in ('shortName','dataDate','dataTime','endStep','Ni','Nj','iDirectionIncrementInDegrees','jDirectionIncrementInDegrees','typeOfLevel','level','units','startStep','stepType','jPointsAreConsecutive','alternativeRowScanning')}
  nx,ny=(3600,1801) if resolution==.1 else (1440,721)
  if (md['shortName'],md['dataDate'],md['dataTime'],md['endStep'],md['Ni'],md['Nj'],md['iDirectionIncrementInDegrees'],md['jDirectionIncrementInDegrees'])!=(r['param'],int(r['date']),int(r['time']),int(r['step']),nx,ny,resolution,resolution):raise ValueError('replacement GRIB source identity')
  n=r['param'];levtype=r['levtype']
  if levtype=='pl':expected=('isobaricInhPa',int(r['levelist']))
  elif n=='msl':expected=('meanSea',0)
  elif n=='vsw':expected=('soilLayer',1)
  else:expected=('surface',0) if n in ('sp','tp','z','sd','lsm') else ('heightAboveGround',2 if n in ('2t','2d') else 100 if n in ('100u','100v') else 10)
  if (md['typeOfLevel'],md['level'])!=expected or md['jPointsAreConsecutive'] or md['alternativeRowScanning']:raise ValueError('replacement GRIB level/scanning identity')
  if n=='tp':valid=md['units']=='m' and md['startStep']==0 and md['stepType']=='accum'
  elif n in WIND:valid='m s' in md['units']
  else:valid=md['units'] in {'sp':('Pa',),'t':('K',),'2t':('K',),'2d':('K',),'msl':('Pa',),'vsw':('m**3 m**-3',),'sd':('m of water equivalent',),'lsm':('(0 - 1)',),'gh':('gpm','m'),'z':('m**2 s**-2',)}[n]
  if not valid or ec.codes_get_values(g).size!=nx*ny:raise ValueError('replacement GRIB units/value shape')
 finally:ec.codes_release(g)
_RANGE_RETRY_BACKOFF=2
_RANGE_RETRY_TIMEOUT=15
def _fetch_groups(groups,allow_network,workers,validate_repair=None):
 # One independent lead per group, at most two requests in flight. A single
 # retry token per acquisition covers only a pre-header disconnect.
 stop=Event();repair_lock=Lock();retry_lock=Lock();retry_used=False
 def open_range(url,offset,end,lead,key):
  nonlocal retry_used
  req=Request(url,headers={'Range':f'bytes={offset}-{end}'})
  try:return urlopen(req,timeout=40)
  except (RemoteDisconnected,URLError) as exc:
   # Do not retry HTTP statuses, generic timeout, or any response/body error.
   if not isinstance(exc,RemoteDisconnected) and not isinstance(exc.reason,RemoteDisconnected):raise
   with retry_lock:
    if retry_used or stop.is_set():raise
    retry_used=True
   print(f'IFS Range pre-header disconnect: lead={lead} field={key} bytes={offset}-{end}; one bounded retry',flush=True)
   if stop.wait(_RANGE_RETRY_BACKOFF):raise
   # Only the same immutable URL and exact byte range, never another mirror.
   return urlopen(Request(url,headers={'Range':f'bytes={offset}-{end}'}),timeout=_RANGE_RETRY_TIMEOUT)
 def fetch(group):
  try:
   for r,url,key,offset,size,p in group[1]:
    if stop.is_set():return
    repair=False
    if p.exists():
     try:_check_message(p.read_bytes(),size)
     except ValueError:
      if not allow_network or validate_repair is None:raise
      repair=True
     else:continue
    if not allow_network:raise ValueError('GRIB unavailable')
    end=offset+size-1
    with open_range(url,offset,end,group[0],key) as f:
     if f.status!=206 or not f.headers.get('Content-Range','').startswith(f'bytes {offset}-{end}/'):raise ValueError('range response mismatch')
     b=f.read(size+1)
    _check_message(b,size)
    if repair:
     with repair_lock:validate_repair(r,b)
    _atomic_bytes(p,b)
  except BaseException:
   stop.set();raise
 if workers==1:
  for group in groups:fetch(group)
 else:
  with ThreadPoolExecutor(max_workers=2) as pool:
   # Bounded batches avoid queuing a fresh lead after a failed batch.
   for i in range(0,len(groups),2):
    fs=[pool.submit(fetch,g) for g in groups[i:i+2]]
    for f in fs:f.result()
def acquire_ifs(ifs_cycle,cams_cycle,resolution,cache,index_cache,*,duration=72,include_vertical=False,include_environment=False,allow_network=True,bbox=None,fetch_workers=1):
 import eccodes as ec
 plan=source_plan(ifs_cycle,cams_cycle,resolution,duration=duration)
 init=parse(ifs_cycle);cache=Path(cache);idx=Path(index_cache);cache.mkdir(exist_ok=True,parents=True);idx.mkdir(exist_ok=True,parents=True)
 bbox=bbox or ((43,64,24.5,40) if resolution==.1 else (-14,80,8,64))
 lon=np.round(np.arange(bbox[0],bbox[1]+resolution/2,resolution),6);lat=np.round(np.arange(bbox[2],bbox[3]+resolution/2,resolution),6)
 nx,ny=(3600,1801) if resolution==.1 else (1440,721); tag='0p1' if resolution==.1 else '0p25'
 if fetch_workers not in (1,2) or type(fetch_workers) is not int:raise ValueError('fetch_workers must be 1 or 2')
 groups=_plan_groups(plan,init,resolution,cache,idx,include_vertical,include_environment,allow_network)
 _fetch_groups(groups,allow_network,fetch_workers,lambda r,b:_validate_repair(r,b,resolution))
 fields={};receipt=[]
 for h,chosen in groups:
  for r,url,key,offset,size,p in chosen:
   n=r['param'];b=p.read_bytes();_check_message(b,size)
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
