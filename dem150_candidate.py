"""Isolated opt-in 150 m terrain correction. Fail closed to legacy inputs."""
import os,hashlib,re
from datetime import datetime,timezone
import numpy as np
from scipy.ndimage import distance_transform_edt,uniform_filter
AUTHORIZED=frozenset(('icon','ecmwf','ecmwf9','gfs','gfs25','gem','ukmo'))
def allowlist(name,valid):
 result=frozenset(x.strip() for x in os.environ.get(name,'').split(',') if x.strip())
 return result if result<=valid else frozenset()
TEMP_MODELS=allowlist('METSTAT_DEM150_TEMP_MODELS',AUTHORIZED)
RAIN_MODELS=allowlist('METSTAT_DEM150_RAIN_MODELS',AUTHORIZED)
# Initial experimental independent 3-hour windows only; cumulative products remain legacy.
RAIN_PRODUCTS=allowlist('METSTAT_DEM150_RAIN_PRODUCTS',frozenset(('p3','s3')))

REGIONS=allowlist('METSTAT_DEM150_REGIONS',frozenset(('iran','fars','me')))
TEMP_PRODUCTS=allowlist('METSTAT_DEM150_TEMP_PRODUCTS',frozenset(('t2m','tmin','tmax'))) if 'METSTAT_DEM150_TEMP_PRODUCTS' in os.environ else frozenset(('t2m','tmin','tmax'))
TEMP_RUN_FROM=os.environ.get('METSTAT_DEM150_TEMP_RUN_FROM','').strip()
def run_id(v):
 try:
  if isinstance(v,datetime):
   if v.tzinfo is None:return None
   utc=v.astimezone(timezone.utc)
   if utc.minute or utc.second or utc.microsecond:return None
   return utc.strftime('%Y%m%d%H')
  if not isinstance(v,str) or not re.fullmatch(r'[0-9]{10}',v):return None
  parsed=datetime.strptime(v,'%Y%m%d%H')
  return v if parsed.strftime('%Y%m%d%H')==v else None
 except (ValueError,OverflowError):return None
MODELS=TEMP_MODELS|RAIN_MODELS
DIGESTS={'iran':'80e80504e03f4a62c59da43298e1794f455c800bd7311b69214ef6b79e8f5370','fars':'a09a75f83b584a94a2624a2adafa215ee31212c65c01a11e9939899061d92a63'}
def load(region,asset_dir,log):
 if not MODELS or not REGIONS or region.key not in DIGESTS:return None
 try:
  path=os.path.join(asset_dir,f'dem150_{region.key}_v1.npz')
  with open(path,'rb') as f:raw=f.read(3*1024*1024+1)
  if len(raw)>3*1024*1024 or hashlib.sha256(raw).hexdigest()!=DIGESTS[region.key]:raise ValueError('DEM150 asset digest')
  import io
  with np.load(io.BytesIO(raw),allow_pickle=False) as z:
   new=z['dem']; mask=z['mask'];lon=z['lon'];lat=z['lat']
  if new.shape!=region.dem.shape or mask.shape!=region.dem.shape or new.dtype!=np.float32 or mask.dtype!=np.uint8 or not np.all((mask==0)|(mask==1)):raise ValueError('DEM150 shape/dtype')
  if not np.allclose(region.lon[0],lon,rtol=0,atol=1e-7) or not np.allclose(region.lat[:,0],lat,rtol=0,atol=1e-7):raise ValueError('DEM150 exact grid')
  mask=mask.astype(bool)
  if not np.isfinite(new[mask]).all() or np.min(new[mask]) < -500 or np.max(new[mask])>9500 or not np.array_equal(new[~mask],region.dem[~mask],equal_nan=True):raise ValueError('DEM150 support')
  taper=np.clip(distance_transform_edt(np.isfinite(new))/25.0,0,1).astype(np.float32)
  return new,mask,taper
 except Exception as exc:
  log(f'DEM150 {region.key}: legacy fallback ({type(exc).__name__})');return None
def remap(region,iran,pxd):
 if not MODELS or 'me' not in REGIONS or getattr(iran,'_dem150',None) is None:return None
 try:
  source,mask,_=iran._dem150
  new=region.from_iran(source)
  # Conservative, all bilinear neighbours inside trusted land source support.
  coverage=region.from_iran(mask.astype(np.float32))
  allowed=np.isfinite(new)&np.isfinite(coverage)&(coverage>=1-1e-6)
  new=np.where(allowed,new,region.dem).astype(np.float32)
  if not np.array_equal(new[~allowed],region.dem[~allowed],equal_nan=True):return None
  taper=np.clip(distance_transform_edt(np.isfinite(new))/(25.0*pxd/35.0),0,1).astype(np.float32)
  return new,allowed,taper
 except Exception:return None
def active(st,region,kind,product=None):
 if kind=='temp':
  if getattr(st,'_dem150_canary_allowed',True) is False:return False
  if product not in TEMP_PRODUCTS:return False
  if TEMP_RUN_FROM and (run_id(TEMP_RUN_FROM) is None or run_id(getattr(st,'run',None)) is None or run_id(st.run)<TEMP_RUN_FROM):return False
 allowed=TEMP_MODELS if kind=='temp' else RAIN_MODELS if kind=='rain' else frozenset()
 return getattr(st,'model',None) in allowed and region.key in REGIONS and getattr(region,'_dem150',None) is not None
def signature(st,region,src,hs,constants):
 new,mask,w=region._dem150
 # immutable derived version, mask and model-orography content, explicitly per cycle/model/domain/region/physics.
 data=lambda a:hashlib.sha256(np.ascontiguousarray(a).view(np.uint8)).hexdigest()
 return (str(getattr(st,'run',None)),st.model,src.dom,region.key,float(src.dx),data(hs),data(new),data(mask),data(w),tuple(constants),tuple(sorted(RAIN_MODELS)),tuple(sorted(REGIONS)))
def temp_canary(legacy,T,zm,region,lapse,log):
 new,mask,w=region._dem150
 result=T+w*lapse*(zm-np.nan_to_num(new))
 expanded=mask&~np.isfinite(region.dem)&np.isfinite(zm)
 extreme=expanded&(np.abs(result-legacy)>4.0)
 # A deployment gate, not a clipped forecast: preserve the *whole* legacy field if new expansion has >4 C excursions.
 if np.any(extreme):
  log(f'DEM150 {region.key}: legacy temperature canary fallback; {int(extreme.sum())} expansion cells above 4 C')
  return legacy
 valid=mask&np.isfinite(zm)&np.isfinite(result)
 region._dem150_used=bool(np.any(valid))
 return np.where(valid,result,legacy)
def temperature(legacy,T,zm,region,lapse):
 new,mask,w=region._dem150
 result=T+w*lapse*(zm-np.nan_to_num(new))
 return np.where(mask&np.isfinite(zm),result,legacy)
def rainfall(legacy,zm,region,dx,ceil,dzmax,chi,fmin,fmax):
 new,mask,w=region._dem150
 zd=np.where(np.isnan(new),zm,new)
 dz=np.clip((np.minimum(zd,ceil)-np.minimum(zm,ceil))/1000.0,-dzmax,dzmax)
 F=1.0+w*(np.clip((1+chi*dz)/(1-chi*dz),fmin,fmax)-1.0)
 n=max(1,int(round(dx*abs(region.geo[1]))))
 F=(F/np.maximum(uniform_filter(F,n),1e-3)).astype(np.float32)
 return np.where(mask&np.isfinite(zm)&np.isfinite(F),F,legacy).astype(np.float32)

CANARY_MARK='dem150-canary-v1'
TARGET_RE=re.compile(r'fars/t2m_([0-9]{10})\.png')

def approved_png_marker(raw,rid,valid):
 # Bounded magic, dimension and exact machine marker. Never decode arbitrary sizes.
 import io,json
 from PIL import Image
 if not isinstance(raw,bytes) or not 8<len(raw)<=2_000_000 or raw[:8]!=b'\x89PNG\r\n\x1a\n':return False
 try:
  with Image.open(io.BytesIO(raw)) as im:
   if im.format!='PNG' or im.size!=(760,760):return False
   pix=np.asarray(im.convert('RGB'))[-2:].reshape(-1,3)
  lookup={(16*k+8,0x3c,(16*k+8)^0xa5):k for k in range(16)}
  vals=[lookup.get(tuple(k),-1) for k in pix]
  def decode(n):
   if 2*n>len(vals) or any(x<0 for x in vals[:2*n]):raise ValueError('marker')
   return bytes((vals[i]<<4)|vals[i+1] for i in range(0,2*n,2))
  h=decode(5)
  if h[:3]!=b'MS2':return False
  sz=int.from_bytes(h[3:5],'big')
  if sz<2 or sz>755:return False
  v=json.loads(decode(5+sz)[5:])
  return isinstance(v,dict) and v.get('r')==rid and v.get('t')==valid and v.get('m')=='ECMWF 28km' and v.get('p')=='t2m' and v.get('g')=='fars' and v.get('dg')==CANARY_MARK and v.get('dv') in (None,'dem150-v1')
 except Exception:return False

def fetch_canary_png(url):
 import requests
 with requests.get(url,timeout=(5,12),allow_redirects=False,headers={'Cache-Control':'no-cache','Accept':'image/png'},stream=True) as r:
  if r.status_code!=200 or r.headers.get('Content-Type','').split(';')[0].lower()!='image/png':raise ValueError('candidate proof unavailable')
  chunks=bytearray()
  for x in r.iter_content(65536):
   chunks.extend(x)
   if len(chunks)>2_000_000:raise ValueError('candidate proof over cap')
  return bytes(chunks)

def admit_hosted(st,region,host,reply,force,log,getter=None):
 """Admit the first narrow future cycle only on exact begin acknowledgement.
 A resumed candidate is recognized by both endpoint markers. No forced regeneration.
 All preexisting legacy targets and ambiguous replies stay legacy, without changing publication.
 """
 rid=run_id(getattr(st,'run',None))
 if force or not rid or not TEMP_RUN_FROM or run_id(TEMP_RUN_FROM) is None or rid<TEMP_RUN_FROM:return False
 if st.model!='ecmwf' or region is None or region.key!='fars' or not active(st,region,'temp','t2m'):return False
 if host!='https://wtafkik.ir/online' or not isinstance(reply,dict) or reply.get('run')!=rid or not isinstance(reply.get('have'),list):return False
 have=reply['have']
 if len(have)>100_000 or any(not isinstance(v,str) for v in have):return False
 if any(v.startswith('fars/t2m_') and not TARGET_RE.fullmatch(v) for v in have):return False
 frames=sorted(set(v for v in have if TARGET_RE.fullmatch(v)))
 if not frames:
  log(f'DEM150 {rid} fars: admitted fresh corrected t2m cycle')
  return True
 getter=getter or fetch_canary_png
 try:
  for f in dict.fromkeys((frames[0],frames[-1])):
   v=TARGET_RE.fullmatch(f).group(1)
   if run_id(v) is None or v<rid or not approved_png_marker(getter(f'{host}/data/nwp/ecmwf/{rid}/{f}'),rid,v):raise ValueError('legacy or mixed frame')
  log(f'DEM150 {rid} fars: resumed marked corrected t2m cycle')
  return True
 except Exception:
  log(f'DEM150 {rid} fars: existing or ambiguous t2m frames; legacy cycle')
  return False


def rain_pair_ready(st,region,p,snow):
 """Only test validated single-source regular IFS025 Fars geometry.
 Candidate is shared by actual total and snowfall; no post-interpolation clipping.
 """
 if st.model!='ecmwf' or region.key!='fars' or set(st.srcs)!={'main'}:return False
 src=st.srcs['main']
 if src.dom!='ecmwf_ifs025' or not active(st,region,'rain'):return False
 shape=(src.j1-src.j0,src.i1-src.i0)
 if any(not isinstance(a,np.ndarray) or a.shape!=shape for a in (p,snow)):return False
 ij=region.idx(src)
 if ij[0].min()<0 or ij[1].min()<0 or ij[0].max()>=shape[0]-1 or ij[1].max()>=shape[1]-1:return False
 # All bilinear donors used by this entire output footprint must be finite and nonnegative.
 j=slice(int(np.floor(ij[0].min())),int(np.ceil(ij[0].max()))+1)
 i=slice(int(np.floor(ij[1].min())),int(np.ceil(ij[1].max()))+1)
 x,y=p[j,i],snow[j,i]
 if not np.isfinite(x).all() or not np.isfinite(y).all() or x.min()<0 or y.min()<0:return False
 # Real packed source can violate snow<=total; never modify it or create a new mismatch.
 # Any offending donor in the region means both products keep the original factor.
 return not bool(np.any(y>x))

def project_rain(legacy,initial,region,src,log):
 try:
  from dem150_conservation import project
  _,mask,_=region._dem150
  out,stats,_=project(legacy,initial,mask,region.lon[0],region.lat[:,0],dx=src.dx,dy=src.dy,lo0=src.lo0,la0=src.la0,source_shape=(int(src.ny),int(src.nx)))
  if not stats['applied'] or stats['retained_fraction']<0.2:raise ValueError('no meaningful retained adjustment')
  log('DEM150 rain projection '+region.key+': residual %.3g, retained %.2f, %d iterations' % (stats['float32_residual_max'],stats['retained_fraction'],stats['iterations']))
  return out
 except Exception as exc:
  log('DEM150 rain projection legacy fallback '+str(exc)[:100]);return legacy
