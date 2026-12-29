"""Reviewable candidate DEM150 substitution (ECMWF9 ME T2M only).
No publisher/host support. Refuses any source or geometry mismatch.
Integrate only with a verified paired publication protocol and explicit cycle allow-list.
"""
import hashlib, struct, zlib
from pathlib import Path
import numpy as np
SHAPE=(960,1440); N=960*1440; MASK_BYTES=N//8; COUNT=146994
SH=struct.Struct('<8sIIIII'); GH=struct.Struct('<8sIII')
GEO=(20.,65.,12.,42.,32); SRC_SHAPE=(561,841); NATIVE=(1,6599680)
SRC_GRID=(3600,1801,-90,-180,.1,.1,1660,2501,980,1541)
OLD='1134fe07429b376a0afba555a4dfaa78c778b6f8dd24449d979dc103bc8c6891'
TAPER='a3b16f9d05838c67f62168910b05a9a3b32034c2fe7674d5e8fb1f380c08d3fa'
RAW_HSURF='5a7179879c38e9e206eb0ef08bd76065540a55eaa50b6eafa9e38454d84ce174'
CONSUMED_HSURF='d13bbdff4001877d4761584f08a2774b20a2b520173c2249c1a946ee3272b0c1'
SUPPORT_COUNT=99811
GUARD=('dem150_me_inland_ir_hydro_v2.zlib','6974efaa1ab72ece2f3af3f4fad09b1ce0c272bab01f83de776419ebfa44b33b','8660253850dc1ed1366b6401f8d901798a8cd7fb95b99b7c3981d1b1e690da6f',5000,GH.size+MASK_BYTES)
STATIC=('dem150_me_t2m_static.zlib','dfc280fb34c1d394f3efbc5c3e4d9f5efd805ea796fa887b7eda263aa66aadb7','ed48dbb654156b986d156c046d4ca458724c4d6992520315cf30576b9bc9b15e',800000,SH.size+MASK_BYTES+COUNT*4)
def sha(a):return hashlib.sha256(a if isinstance(a,bytes) else np.ascontiguousarray(a).tobytes()).hexdigest()
def unpack(root,pin):
 name,digest,raw_digest,limit,size=pin;p=Path(root)/name
 if p.is_symlink():raise ValueError('symlink')
 with p.open('rb') as f:b=f.read(limit+1)
 if len(b)>limit or sha(b)!=digest:raise ValueError('transport')
 z=zlib.decompressobj();raw=z.decompress(b,size+1)
 if len(raw)!=size or not z.eof or z.unused_data or z.unconsumed_tail or sha(raw)!=raw_digest:raise ValueError('raw')
 return raw
def bits(raw,offset):
 return np.unpackbits(np.frombuffer(raw,np.uint8,count=MASK_BYTES,offset=offset),count=N,bitorder='little').reshape(SHAPE).astype(bool)
def ready(root, R):
 guard_pin,support_count=GUARD,SUPPORT_COUNT
 if R.key!='me' or tuple(R.ext)+(R.px,)!=GEO or any(a.shape!=SHAPE or a.dtype!=np.float32 for a in (R.dem,R.taper)) or sha(R.dem)!=OLD or sha(R.taper)!=TAPER:raise ValueError('geometry/legacy')
 a=unpack(root,STATIC);b=unpack(root,guard_pin)
 if SH.unpack_from(a)!=(b'MSDEM150',1,*SHAPE,COUNT,MASK_BYTES) or GH.unpack_from(b)!=(b'MSD153IR',*SHAPE,support_count):raise ValueError('header')
 cov=bits(a,SH.size);support=bits(b,GH.size);h=np.frombuffer(a,'<f4',offset=SH.size+MASK_BYTES)
 if cov.sum()!=COUNT or support.sum()!=support_count or np.any(support&~cov) or h.size!=COUNT or not np.isfinite(h).all() or h.min()<100 or h.max()>9500:raise ValueError('support')
 tmp=R.dem.copy();tmp[cov]=h;dem=R.dem.copy()
 if not np.isfinite(dem[support]).all() or not np.all(R.taper[support]>0) or np.any(dem[support]<=100) or np.any(tmp[support]<=100) or np.any(abs(tmp[support]-dem[support])>400):raise ValueError('terrain gate')
 dem[support]=tmp[support]
 if not np.array_equal(dem[~support].view('u4'),R.dem[~support].view('u4')) or not np.array_equal(np.isfinite(dem),np.isfinite(R.dem)):raise ValueError('outside')
 dem.flags.writeable=False;support.flags.writeable=False;return dem,support
def candidate(*, R, src, native, hs, raw_hsurf, t2m_capture, run, valid, allowed_cycle, model, product, full, source_class, prepared, local_only=True):
 # capture must be from this physical decode, not synthesized by caller.
 if not local_only or model!='ecmwf9' or product!='t2m' or full or R.key!='me' or allowed_cycle!=run or t2m_capture!=(run,valid,NATIVE,(0,0),sha(native)):raise ValueError('scope/provenance')
 grid=tuple(getattr(src,k,None) for k in ('nx','ny','la0','lo0','dx','dy','i0','i1','j0','j1'))
 if not (type(src) is source_class and src.dom=='ecmwf_ifs' and grid==SRC_GRID and getattr(src,'orient',None)==(0,0) and not getattr(src,'bad',False) and not getattr(src,'adapted',False)):raise ValueError('source geometry')
 if any(not isinstance(a,np.ndarray) or a.shape!=SRC_SHAPE or a.dtype!=np.float64 or not np.isfinite(a).all() for a in (native,hs)) or sha(hs)!=CONSUMED_HSURF or raw_hsurf!=RAW_HSURF:raise ValueError('source data')
 dem,support=prepared;T=R.interp(src,native);zm=R.interp(src,hs);old=T+R.taper*.0055*(zm-np.nan_to_num(R.dem));new=T+R.taper*.0055*(zm-np.nan_to_num(dem))
 if not np.array_equal(old[~support].view('u4'),new[~support].view('u4')) or not np.array_equal(np.isfinite(old),np.isfinite(new)) or np.max(abs(new[support]-old[support]))>2.2001:raise ValueError('field invariant')
 return new
