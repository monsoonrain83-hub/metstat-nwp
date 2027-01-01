"""Regional DEM150 T2M input replacement, gated per model, region and run."""
import os, io, json, re, hashlib, zlib
from pathlib import Path
import numpy as np
from scipy.ndimage import binary_erosion
import dem150_candidate as old
MARK='dem150-canary-v2'
VERSION='dem150-v2'
CUTOFF='2026122906'
ENV='METSTAT_DEM150_REGIONAL_V2_FROM'
MODELS={'icon':'ICON','ecmwf':'ECMWF 28km','ecmwf9':'ECMWF 9km','gfs':'GFS 13km','gfs25':'GFS 28km','gem':'GEM','ukmo':'UKMO'}
PINS={
'fars':('67b2bcc0dc0bd6f4bb9b025bb07ab328eb7cb3bd18c3ed3d06066725d4e1fa4b','36d159934e7e0219a0018c13737e0444866cf87fa155e45655271e6310905a53','d9187401473c42968343f95e9bb6f4be1c407339113350d63cb40b23aa6f8e21','da3305c76634ceeb52cedc729710ced47c3ce80147f59d80f1347adbd01c45c3',303017),
'iran':('54ba146422c3565235508a7817e6400f6e3f4211141ae40be380ab89f2144e19','09032425510bf91df971c2176b0b0eefbcf1dfb8de27c6f097d452df7797e4e2','23960d2e2a80e281332937a3ef90e6e8c25548be09cf7e5be9577a5fde875b46','e07077a942d5b1f5c5798796e2dcff03942dcb3c2c78843bb424f71cae24fa8b',186922)}
# Explicitly opt-in future-run source revision; prior V2 remains unchanged.
ASTER_ENV='METSTAT_DEM150_ASTER_V3_FROM'
ASTER_MARK='dem150-aster-canary-v3'
ASTER_VERSION='dem150-aster-v3'
ASTER_MODELS=frozenset(('gem','icon'))
ASTER_PINS={'iran': ('541bf22b30dac6cbd305cd3a88a20b721763e29b229282615756ac3ac7f89c20', '5704952f4f8c021c6d033167e26672caebd73ca3034e0c5bbff9ab014c9db173', '8213ecd3cd7a09362dc3e61f6b9f00f651b71a480ebc69372bb44da43c93e974', 30), 'fars': ('86ea2f45b4fbe07903d0128626a67d856dfa8fe0ed2d2d680be39a779437390a', 'b2cbaed1fb1d8f1224b74f865e4fc8ef5afb8e05f092f5d40b8690d7ae945638', '953baa843b327da7cac90e5c292d28259b8845589965300787b95e26ede47b5a', 32)}
def sha(x):
    return hashlib.sha256(np.ascontiguousarray(x).tobytes() if isinstance(x,np.ndarray) else x).hexdigest()
def enabled():
    return os.environ.get(ENV)==CUTOFF
def aster_from():
    cutoff=old.run_id(os.environ.get(ASTER_ENV,''))
    return cutoff if enabled() and cutoff is not None and cutoff>=CUTOFF else None
def aster_selected(st):
    rid=old.run_id(getattr(st,'run',None)); cutoff=aster_from()
    return cutoff is not None and rid is not None and rid>=cutoff and getattr(st,'model',None) in ASTER_MODELS
def data_for(region,terrain_mode):
    return getattr(region,'_dem150_v3' if terrain_mode=='v3' else '_dem150_v2',None)
def mark_for_mode(terrain_mode):
    if terrain_mode=='v3':return dict(dg=ASTER_MARK,dv=ASTER_VERSION)
    if terrain_mode=='v2':return dict(dg=MARK,dv=VERSION)
    raise ValueError('invalid terrain marker mode')
def selected(st,region,product):
    rid=old.run_id(getattr(st,'run',None))
    return enabled() and rid is not None and rid>=CUTOFF and getattr(st,'model',None) in MODELS and region.key in PINS and product=='t2m'
def mode(st,region,product):
    if not selected(st,region,product):return 'off'
    return getattr(st,'_dem150_v2_modes',{}).get(region.key,'hold')
def require(ok):
    if not ok:raise ValueError("invalid regional terrain proof")
def load(region,asset_dir,log):
    if not enabled() or region.key not in PINS:return None
    try:
        op,tp,zp,rp,count=PINS[region.key]
        d=region.dem
        require(d.shape==(613,756) and d.dtype==np.float32 and sha(d)==op and sha(region.taper)==tp)
        def read(name,limit,digest):
            with (Path(asset_dir)/name).open('rb') as f:b=f.read(limit+1)
            if len(b)>limit or sha(b)!=digest:raise ValueError('asset pin')
            return b
        b=read(f'dem150_{region.key}_v1.npz',3_000_000,old.DIGESTS[region.key])
        with np.load(io.BytesIO(b),allow_pickle=False) as z:
            require(set(z.files)=={'dem','mask','lon','lat'})
            n,m,x,y=(z[k] for k in ('dem','mask','lon','lat'))
        require(n.shape==m.shape==d.shape and n.dtype==np.float32 and m.dtype==np.uint8 and ((m==0)|(m==1)).all())
        require(np.array_equal(x,region.lon[0]) and np.array_equal(y,region.lat[:,0]))
        require(np.array_equal(n[~m.astype(bool)],d[~m.astype(bool)],equal_nan=True))
        b=read(f'dem150_{region.key}_regional_v2.zlib',200_000,zp)
        b=zlib.decompress(b)
        require(len(b)==(d.size+7)//8 and sha(b)==rp)
        guard=np.unpackbits(np.frombuffer(b,'u1'),bitorder='little',count=d.size).reshape(d.shape).astype(bool)
        base=binary_erosion(m.astype(bool)&np.isfinite(d)&np.isfinite(n)&(d>=100)&(n>=100))
        require(guard.sum()==count and not (guard&~base).any())
        return n,guard
    except Exception as ex:
        log(f'DEM150 V2 {region.key}: HOLD ({type(ex).__name__})');return None
def load_aster(region,asset_dir,log):
    if aster_from() is None or region.key not in ASTER_PINS:return None
    try:
        prior,guard=region._dem150_v2
        digest,arr_digest,fall_digest,fall_count=ASTER_PINS[region.key]
        with (Path(asset_dir)/f'dem150_{region.key}_aster_v3_review.npz').open('rb') as f:b=f.read(3_000_001)
        require(len(b)<=3_000_000 and sha(b)==digest)
        with np.load(io.BytesIO(b),allow_pickle=False) as z:
            require(set(z.files)=={'dem','guard','fallback','lon','lat'})
            n,g,fb,x,y=(z[k] for k in ('dem','guard','fallback','lon','lat'))
        require(n.shape==g.shape==fb.shape==region.dem.shape and n.dtype==np.float32 and g.dtype==fb.dtype==np.uint8)
        require(sha(n)==arr_digest and sha(fb)==fall_digest and ((g==0)|(g==1)).all() and ((fb==0)|(fb==1)).all())
        require(np.array_equal(g.astype(bool),guard) and fb.sum()==fall_count and not (fb.astype(bool)&~guard).any())
        require(np.array_equal(x,region.lon[0]) and np.array_equal(y,region.lat[:,0]))
        keep=(~guard)|fb.astype(bool)
        require(np.array_equal(n[keep],prior[keep],equal_nan=True) and np.isfinite(n[guard]).all() and (n[guard]>=100).all())
        # Static preflight only; the existing per-field 4 C guard still runs unchanged.
        require(np.max(np.abs(region.taper[guard]*np.float32(.0055)*(n[guard]-region.dem[guard])))<4.0)
        return n,guard
    except Exception as ex:
        log(f'DEM150 ASTER V3 {region.key}: HOLD ({type(ex).__name__})');return None
def marker(raw,st,region,valid):
    from PIL import Image
    if not isinstance(raw,bytes) or not 8<len(raw)<=2_000_000 or raw[:8]!=b'\x89PNG\r\n\x1a\n':return 'hold'
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format!='PNG' or im.size!=(760,760):return 'hold'
            pix=np.asarray(im.convert('RGB'))[-2:].reshape(-1,3)
        lookup={(16*k+8,0x3c,(16*k+8)^0xa5):k for k in range(16)}
        vals=[lookup.get(tuple(k),-1) for k in pix]
        def dec(n):
            if 2*n>len(vals) or any(x<0 for x in vals[:2*n]):raise ValueError('marker')
            return bytes((vals[i]<<4)|vals[i+1] for i in range(0,2*n,2))
        hd=dec(5); n=int.from_bytes(hd[3:5],'big')
        if hd[:3]!=b'MS2' or not 2<=n<=755:return 'hold'
        v=json.loads(dec(5+n)[5:])
        if not isinstance(v,dict) or v.get('r')!=old.run_id(st.run) or v.get('t')!=valid or v.get('m')!=MODELS[st.model] or v.get('p')!='t2m' or v.get('g')!=region.key:return 'hold'
        if 'dg' not in v and 'dv' not in v:return 'legacy'
        if v.get('dg')==MARK and v.get('dv')==VERSION:return 'v2'
        if v.get('dg')==ASTER_MARK and v.get('dv')==ASTER_VERSION:return 'v3'
    except Exception:pass
    return 'hold'
def admit(st,region,host,reply,force,log,getter=None):
    if not selected(st,region,'t2m'):return 'off'
    rid=old.run_id(st.run)
    if force or host!='https://wtafkik.ir/online' or not isinstance(reply,dict) or reply.get('run')!=rid or not isinstance(reply.get('have'),list):return 'hold'
    have=reply['have']
    if len(have)>100_000 or any(not isinstance(v,str) for v in have):return 'hold'
    prefix=f'{region.key}/t2m_'; pat=re.compile(re.escape(prefix)+r'([0-9]{10})\.png')
    frames=sorted(set(v for v in have if v.startswith(prefix)))
    if any(not pat.fullmatch(f) for f in frames):return 'hold'
    seen=set()
    try:
        for f in frames:
            valid=pat.fullmatch(f).group(1)
            if old.run_id(valid) is None or valid<rid:return 'hold'
            getter=getter or old.fetch_canary_png
            seen.add(marker(getter(f'{host}/data/nwp/{st.model}/{rid}/{f}'),st,region,valid))
            if len(seen)>1 or 'hold' in seen:return 'hold'
    except Exception:return 'hold'
    if seen=={'legacy'}:return 'legacy'
    # Existing frames determine the version for that run, so no partial version change.
    if seen=={'v2'} and data_for(region,'v2') is not None:
        log(f'DEM150 V2 {st.model}/{region.key}/{rid}: existing V2 run; continue V2');return 'v2'
    if seen=={'v3'}:
        return 'v3' if aster_selected(st) and data_for(region,'v3') is not None else 'hold'
    if not seen:
        wanted='v3' if aster_selected(st) else 'v2'
        if data_for(region,wanted) is not None:
            log(f'DEM150 {wanted} {st.model}/{region.key}/{rid}: new run');return wanted
    return 'hold'
def apply(legacy,T,zm,region,lapse,log,terrain_mode='v2'):
    region._dem150_v2_used=False
    region._dem150_v2_legacy=legacy
    try:
        require(terrain_mode in ('v2','v3'))
        new,guard=data_for(region,terrain_mode)
        valid=guard&np.isfinite(legacy)
        if not valid.any() or not np.isfinite(zm[valid]).all():return legacy
        candidate=T+region.taper*lapse*(zm-np.nan_to_num(new))
        if not np.isfinite(candidate[valid]).all() or np.max(np.abs(candidate[valid]-legacy[valid]))>4.0:return legacy
        result=np.where(valid,candidate,legacy)
        if not np.array_equal(result[~valid],legacy[~valid],equal_nan=True) or not np.array_equal(np.isnan(result),np.isnan(legacy)):return legacy
        region._dem150_v2_used=True
        return result
    except Exception as ex:
        log(f'DEM150 V2 {region.key}: field HOLD ({type(ex).__name__})');return legacy
