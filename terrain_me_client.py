"""Explicit one-cycle immutable ME T2M transaction; never silently falls back."""
from pathlib import Path
import hashlib,json,os,time
import numpy as np
import guard_runtime as g
CAP='terrain-me-t2m-atomic-v1'
APPROVAL='dem150-me-hydro-v2'
def sha(b):return hashlib.sha256(b).hexdigest()
def canonical(o):return json.dumps(o,sort_keys=True,separators=(',',':')).encode()
def selected(st,engine,lead=None,force=False):
    return getattr(st,'_terrain_me_admitted',False) and st.model=='ecmwf9' and st.run.strftime('%Y%m%d%H')==os.getenv('METSTAT_TERRAIN_ME_CYCLE') and os.getenv('METSTAT_TERRAIN_ME_APPROVAL')==APPROVAL and not engine.a.mock and not engine.sink_only and not force and (lead is None or str(lead)==os.getenv('METSTAT_TERRAIN_ME_LEAD','24'))
def admit(st,engine,reply,force=False):
    rid=st.run.strftime('%Y%m%d%H')
    # Require exact natural fresh begin, never resume an already populated run.
    # Only eligible future cycles explicitly selected by the operator.
    return bool(st.model=='ecmwf9' and rid>='2026122912' and rid==os.getenv('METSTAT_TERRAIN_ME_CYCLE') and os.getenv('METSTAT_TERRAIN_ME_APPROVAL')==APPROVAL and not engine.a.mock and not engine.sink_only and not force and engine.up.host=='https://wtafkik.ir/online' and isinstance(reply,dict) and reply.get('run')==rid and reply.get('have')==[] and CAP in reply.get('caps',[]))
def pinned_bank(module,up,bank_path,*,get=None):
    """Independent exact live bank for ME pair; never use or mutate global ID_PTS."""
    from gem_snow_runtime import load_pinned_bank
    if up.host!='https://wtafkik.ir/online':raise ValueError('point bank host')
    getter=get if get is not None else up._sess().get
    result=load_pinned_bank(module,up.host,get=getter,bank_path=bank_path)
    if result is None:raise ValueError('pinned point bank unavailable')
    pts,crc=result
    if len(pts)!=1093 or crc!=47174 or module.id_points.crc16(pts)!=47174:raise ValueError('point bank mismatch')
    # Verify exact reader bytes as well as the active root SRI, using only the
    # pinned same-origin asset. One bounded GET for the single future canary.
    meta=json.loads(Path(bank_path).read_bytes());url='https://wtafkik.ir/'+meta['reader_asset']
    r=getter(url,timeout=(10,25),allow_redirects=False,stream=True)
    if r.status_code!=200:raise ValueError('reader bytes unavailable')
    chunks=bytearray()
    try:
        for b in r.iter_content(65536):
            chunks.extend(b)
            if len(chunks)>8_000_000:raise ValueError('reader bytes too large')
    finally:
        close=getattr(r,'close',None)
        if close:close()
    if sha(chunks)!=meta['reader_sha256']:raise ValueError('reader bytes mismatch')
    return pts,crc
def read_capture(src,run,valid,shape,field):
    src._terrain_t2m=(run,valid,shape,getattr(src,'orient',None),g.sha(field))
def hsurf_capture(src,node):
    raw=np.asarray(node[:]);src._terrain_hsurf=(g.sha(raw) if raw.shape==g.NATIVE and raw.dtype==np.float32 else None)
def compute(R,src,D,st,vt,source_class,assets):
    native=D.get('main',{}).get('temperature_2m')
    hs=src.hsurf()
    if native is None or hs is None:raise ValueError('missing native')
    prepared=g.ready(assets,R)
    field=g.candidate(R=R,src=src,native=native,hs=hs,raw_hsurf=getattr(src,'_terrain_hsurf',None),t2m_capture=getattr(src,'_terrain_t2m',None),run=st.run,valid=vt,allowed_cycle=st.run,model=st.model,product='t2m',full=False,source_class=source_class,prepared=prepared)
    proof={'guard':g.GUARD[1],'static':g.STATIC[1],'raw_hsurf':getattr(src,'_terrain_hsurf',None),'consumed_hsurf':g.sha(hs),'native_t2m':g.sha(native),'field':g.sha(field),'legacy_dem':g.OLD,'legacy_taper':g.TAPER,'bank_crc':47174,'bank_count':1093}
    return field,prepared[1],proof
def request(up,action,*,js=None,data=None,files=None):
    if not up.host or CAP not in up.gem_caps or up.dead or (up.deadline and time.time()>up.deadline) or time.time()<up.cool_until:return None
    try:
        time.sleep(float(os.environ.get('NWP_UP_GAP','0.4')))
        with up.lock:up.reqs+=1
        r=up._sess().post(up.host+'/nwp_upload.php?a='+action,json=js,data=data,files=files,headers={'X-Upload-Key':up.key},timeout=(10,35),allow_redirects=False)
        j=r.json() if r.status_code in (200,409,422,507,503) else None
        return j if isinstance(j,dict) else None
    except Exception:return None
def publish(up,run,vt,lead,raster,value,proof,revision,log):
    rid,valid=run.strftime('%Y%m%d%H'),vt.strftime('%Y%m%d%H')
    id=dict(model='ecmwf9',run=rid,region='me',pid='t2m',lead=lead)
    staged={'me/t2m_'+valid+'.webp':sha(raster),'me/t2mV_'+valid+'.webp':sha(value)}
    version=sha(canonical(dict(lead=lead,model='ecmwf9',p='t2m',producer=revision,proof=proof,r='me',run=rid,staged=sorted([list(x) for x in staged.items()]))))
    def good(r):return bool(r and r.get('ok') and r.get('tv')==version and r.get('manifest_tv')==version and r.get('manifest_verified') is True and r.get('readback_verified') is True and r.get('readback')==staged and r.get('run')==rid and r.get('valid')==valid and r.get('lead')==lead)
    st=request(up,'terrainStatus',js=id)
    if good(st):return True
    if not st or not st.get('ok') or st.get('run')!=rid or st.get('valid')!=valid or (st.get('exists') and st.get('tv')!=version):return False
    def commit(s):
        cas=s.get('state_sha256',''); 
        if len(cas)!=64:return None
        data={**id,'lead':str(lead),'expected_state_sha256':cas,'expected_existing_tv':s.get('tv') or '', 'producer_revision_sha':revision,'expected_version':version,'raster_sha256':sha(raster),'value_sha256':sha(value),'proof_json':canonical(proof).decode()}
        return request(up,'terrainCommit',data=data,files={'raster':('t2m.webp',raster,'image/webp'),'value':('t2mV.webp',value,'image/webp')})
    r=commit(st)
    if good(r):return True
    st=request(up,'terrainStatus',js=id)
    if good(st):return True
    # One exact idempotent retry, only after status reconciles ambiguous first attempt.
    if not st or not st.get('ok') or st.get('run')!=rid or st.get('valid')!=valid or (st.get('exists') and st.get('tv')!=version):return False
    r=commit(st)
    if good(r):return True
    return good(request(up,'terrainStatus',js=id))
