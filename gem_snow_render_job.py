"""Render-only GEM snow job. No Engine.step(), no general uploader fallback.
Requires exact live assets/verified producer binding for production; fixtures use
archive assets and never call a live destination.
"""
from __future__ import annotations
import hashlib,json,math
from pathlib import Path
from datetime import timedelta
import numpy as np
from gem_pending_contract import Product,EndpointProof
from gem_snow_atomic_client import Payload

def sha_bytes(x):return hashlib.sha256(x).hexdigest()
def arr_sha(a):
    a=np.ascontiguousarray(a);return sha_bytes(memoryview(a).cast('B'))

def endpoint(module,st,h):
    """Capture proof with the exact paired fields; cache immutable copies by run/lead.
    A stale source object's discovery may be replaced, but its hashes and product
    fields cannot be mixed with another run or a changed native endpoint.
    """
    t=st.run+timedelta(hours=h);key=('main',t)
    if not hasattr(st,'gem_snow_proofs'):st.gem_snow_proofs={}
    if not hasattr(st,'gem_snow_native'):st.gem_snow_native={}
    prior=st.gem_snow_proofs.get(key)
    if prior is not None and key in st.gem_snow_native:return prior
    src=getattr(st,'gem_snow_src',None)
    if src is None or not module.gem_bind_native_source(st,src):return None
    pair=src.snow_pair_endpoint(st.run,h);proof=src.snow_endpoint_proof(st.run,h)
    if pair is None or proof is None:return None
    snow,precip=pair
    if not np.isfinite(snow).all() or not np.isfinite(precip).all() or np.any(snow<0) or np.any(precip<0) or np.any(snow>precip+.01):return None
    a=np.array(snow,dtype=np.float32,copy=True);b=np.array(precip,dtype=np.float32,copy=True);a.flags.writeable=b.flags.writeable=False
    e=EndpointProof(st.run.strftime('%Y%m%d%H'),h,*proof)
    st.gem_snow_native[key]=(a,b);st.gem_snow_proofs[key]=e
    return e

def revision(module,eng,st,R,P,id_pts,crc):
    # Bind actual numerical and cartographic inputs to the staged bytes, not a
    # nominal resolution string. Runtime source/asset revision varies by region.
    src=st.srcs['main'];cache=getattr(st,'gem_snow_revision_cache',None)
    if cache is None:cache=st.gem_snow_revision_cache={}
    k=(R.key,bool(P.get('raw')))
    if k in cache:return cache[k]
    files=[Path(module.__file__),Path(module.styles.__file__),Path(module.id_points.__file__),Path(module.dem150.__file__),Path(__file__)]
    for f in files:
        if not f.is_file():raise ValueError('missing renderer dependency')
    data={'program':{p.name:sha_bytes(p.read_bytes()) for p in files},'grid':[src.lo0,src.la0,src.dx,src.dy,src.i0,src.i1,src.j0,src.j1], 'region':R.key,'geometry':list(R.geo),'DEM_shape':list(R.dem.shape),'DEM_sha':arr_sha(R.dem),'raw':bool(P.get('raw'))}
    if not P.get('raw'):data['factor_sha']=arr_sha(eng.precip_factor(st,R))
    if R.key=='me':data['id_bank_sha']=sha_bytes(json.dumps(id_pts,ensure_ascii=False,separators=(',',':')).encode());data['id_crc']=crc
    else:
        logo=Path(module.ASSETS)/'logo.png'
        if not logo.is_file():raise ValueError('production logo unavailable')
        data['logo_sha']=sha_bytes(logo.read_bytes());data['overlay_sha']=arr_sha(np.asarray(R.overlay))
    v=sha_bytes(json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False).encode());cache[k]=v;return v

def build(module,eng,st,R,key:Product,*,id_pts,crc,revision_override_for_test=None):
    """Exact product-key render, no general model step or multimodel/other field.
    Caller schedules if native source absent, no generic uploader fallback."""
    if st.model!='gem' or st.run.strftime('%Y%m%d%H')!=key.run or R.key!=key.region or eng.a.mock:return None
    P=module.PARAMS.get(key.pid)
    if not P or P.get('var')!='snow' or P.get('h')!=key.window:return None
    if key.region=='me' and (not id_pts or crc!=module.id_points.crc16(id_pts)):return None
    ep=[]
    for h in key.leads:
        p=endpoint(module,st,h)
        if p is None:return None
        ep.append(p)
    vt=st.run+timedelta(hours=key.lead)
    # For lead equal to window, implicit run zero must be handled independently.
    if key.window and key.lead==key.window:
        t=st.run;sample=st.gem_snow_native[('main',vt)][0];st.gem_snow_native.setdefault(('main',t),(np.zeros_like(sample),np.zeros_like(sample)))
    o=eng.make(P,key.pid,st,{},R,vt,key.lead,3)
    if o is None:return None
    field,extra=o
    if not np.isfinite(field).all() or np.any(field<0):return None
    rev=revision_override_for_test or revision(module,eng,st,R,P,id_pts,crc)
    if R.key=='me':
        mo=P.get('me') or {};field=field*mo.get('k',1.0);raster,_=module.render_me(R,field,mo.get('sc',P['sc']));val=module.id_points.encode(field,id_pts,crc)
        c,num,values=module.id_points.decode(val);actual=module.id_points.sample(field,id_pts)
        if c!=crc or num!=len(id_pts) or not np.isfinite(values).all() or np.max(np.abs(values-actual))>.05001:return None
    else:
        M=module.MODELS['gem'];sc=module.styles.SC[P['sc']];m=dict(v=1,p=key.pid,m=M['name'],r=key.run,t=key.valid,g=key.region,h=key.window,s=P['sc'],u=P['unit'],n=P['fa'],e=module.edges_txt(sc['edges']),src='eccc-gdps-snow-swe')
        title=P['en']+(f', {key.lead}h' if key.window==0 else '')
        raster=module.render(R,field,P['sc'],title,vt,st.run,M,P['unit'],m);val=None
    return Payload(key,rev,raster,val,tuple(ep))
