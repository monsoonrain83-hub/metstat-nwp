"""Reusable CAMS exact cycle acquisition for proposed ECMWF-only publisher.
Can run from an immutable downloaded cache; real messages must embed cycle/time.
No operational publication, no fallback to stale source.
"""
from pathlib import Path
from urllib.request import urlopen
import hashlib,numpy as np,json
from manifest import parse
from source_plan import source_plan
FIELDS=('pm2_5','pm10','dust','carbon_monoxide','nitrogen_dioxide','ozone','sulphur_dioxide')
def acquire_cams(ifs_cycle,cams_cycle,cache,*,duration=72,bbox=(-14.,80.,8.,64.),allow_network=True):
 from omfiles import OmFileReader
 plan=source_plan(ifs_cycle,cams_cycle,.1,duration=duration)
 cache=Path(cache);cache.mkdir(exist_ok=True,parents=True)
 init=parse(cams_cycle);lat=-90+np.arange(451)*.4;lon=-180+np.arange(900)*.4
 x0,x1,y0,y1=bbox
 if not(-180<=x0<x1<=179.6 and -90<=y0<y1<=90):raise ValueError('invalid bbox')
 iy=np.where((lat>=y0-1e-9)&(lat<=y1+1e-9))[0];ix=np.where((lon>=x0-1e-9)&(lon<=x1+1e-9))[0]
 sl=(slice(iy[0],iy[-1]+1),slice(ix[0],ix[-1]+1))
 arrays={k:[] for k in FIELDS};receipts=[];total=0
 for stamp,url in zip(plan['cams']['times'],plan['cams_object_plan']):
  # Cache directory must be unique for run; embedded timestamps check even cache hit.
  p=cache/url.rsplit('/',1)[-1]
  if not p.exists():
   if not allow_network:raise ValueError('actual source file missing')
   with urlopen(url,timeout=25) as r:
    if r.status!=200:raise ValueError('source HTTP')
    expected=int(r.headers['Content-Length'])
    if not 0<expected<4_000_000:raise ValueError('source size limit')
    data=r.read(expected+1)
    if len(data)!=expected:raise ValueError('truncated/oversize source')
   tmp=p.with_suffix('.om.tmp');tmp.write_bytes(data);tmp.replace(p)
  total+=p.stat().st_size
  if total>110_000_000:raise ValueError('source total bound')
  f=OmFileReader(str(p))
  try:
   assert f.get_child_by_name('forecast_reference_time').read_scalar()==int(init.timestamp())
   assert f.get_child_by_name('valid_time').read_scalar()==int(parse(stamp).timestamp())
   assert f.get_child_by_name('coordinates').read_scalar()=='lat lon'
   for name in FIELDS:
    a=f.get_child_by_name(name)
    assert a.shape==(451,900) and a.get_child_by_name('unit').read_scalar()=='μg/m³'
    arrays[name].append(a.read_array(sl))
  finally:f.close()
  receipts.append({'source_url':url,'reference_time':cams_cycle,'valid_time':stamp,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
 return {'lat':lat[iy],'lon':lon[ix],**{k:np.stack(v)for k,v in arrays.items()}},receipts
