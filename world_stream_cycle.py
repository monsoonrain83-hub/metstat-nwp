"""Single-cycle streaming world renderer. All computation on external runners.

Reuse the verified native interval once; retain at most the longest rolling
window and a float64 cumulative field. No host access, no new geography or
palette; no partial promotion. This is the generation module for a later
full-cycle publication contract, independent of the installed nine-frame pilot.
"""
import argparse
import hashlib
import json
from collections import deque
from datetime import datetime,timedelta,timezone
from pathlib import Path
import numpy as np
import nwp_maps as N
from world_core_products import Identity,checked,due_windows,merge_iran_correction
from world_iran_adapter import correct_iran,polygon_mask
from world_accumulation_stage import schedule,evidence_array_sha256,correction_version_sha256
from global_new_models_probe import SOURCES,field_stats,raw_orography,orography_stats
from global_nwp_stage import resolve_cycle
from render_global_stage import scale_rgba,save_webp
from release_aifs_cycle import protected_boundary
import styles

class Windows:
    """Exact chronological intervals; missing boundary is never interpolated."""
    def __init__(self,shape,retain=120):
        self.shape=shape
        self.retain=retain
        self.end=0
        self.total=np.zeros(shape,np.float64)
        self.items=deque()
    def add(self,start,end,values):
        if type(start) is not int or type(end) is not int or start!=self.end or end<=start:
            raise ValueError('non-contiguous native interval')
        a=checked(values,self.shape,0)
        if not np.isfinite(a).all():raise ValueError('missing native precipitation')
        self.total+=a
        self.items.append((start,end,a.copy()))
        self.end=end
        while self.items and self.items[0][1]<=end-self.retain:self.items.popleft()
    def get(self,start,end):
        if end!=self.end or not 0<=start<end:raise ValueError('window end mismatch')
        if start==0:return self.total.astype(np.float32)
        cursor=start;out=np.zeros(self.shape,np.float64)
        for a,b,v in self.items:
            if b<=start:continue
            if a!=cursor:raise ValueError('native window unavailable')
            out+=v;cursor=b
        if cursor!=end:raise ValueError('native window incomplete')
        return out.astype(np.float32)

def native_mask(identity,polys):
    nx,ny,lo,la,dx,dy=identity.grid
    xs=np.flatnonzero((lo+np.arange(nx)*dx>=43)&(lo+np.arange(nx)*dx<=64))
    ys=np.flatnonzero((la+np.arange(ny)*dy>=24)&(la+np.arange(ny)*dy<=41))
    x,y=np.meshgrid(lo+xs*dx,la+ys*dy)
    m=np.zeros(identity.shape,bool);m[np.ix_(ys,xs)]=polygon_mask(x,y,polys)
    return m

def factor(identity,oro,polys):
    w,_,q=correct_iran(identity,'precipitation',np.ones(identity.shape,np.float32),oro,polys)
    m=native_mask(identity,polys)
    if not q['complete_iran_correction'] or q['unsupported_iran_cells'] or not np.all(w[~m]==1):
        raise ValueError('incomplete static correction')
    if not np.isfinite(w).all() or np.any(w<=0):raise ValueError('invalid correction factor')
    return w,m,q

def apply_factor(identity,native,f,m):
    a=checked(native,identity.shape,0)
    return merge_iran_correction(identity,'precipitation',a,a*f,m)

def select_leads(times,max_lead,temperature_only=False):
    selected=[h for h in times if h<=max_lead and (not temperature_only or h%6==0)]
    if len(selected)<2 or selected[0]!=0:raise ValueError('no complete source horizon')
    if temperature_only and selected!=list(range(0,selected[-1]+1,6)):
        raise ValueError('missing six-hour temperature frame')
    return selected

def acquire(out,boundary,model='aifs',max_lead=360,temperature_only=False,retain_arrays=False):
    import s3fs
    if type(max_lead) is not int or not 6<=max_lead<=384:raise ValueError('forecast horizon')
    raw_boundary=boundary.read_bytes()
    protected_boundary(raw_boundary)
    polys=json.loads(raw_boundary)['polygons']
    dom,grid=SOURCES[model]
    N.GRIDS[dom]=grid
    src=N.S3Source(dom,s3fs.S3FileSystem(anon=True,default_block_size=262144))
    src.i0=src.j0=0;src.i1=src.nx;src.j1=src.ny
    meta=src.jget('latest.json')
    run=resolve_cycle(meta)
    if not timedelta(0)<=datetime.now(timezone.utc)-run<=timedelta(hours=36):raise ValueError('stale source')
    times=schedule(meta,run,dom)
    nx,ny,la,lo,dx,dy=grid
    ident=Identity(model,dom,run,(nx,ny,lo,la,dx,dy))
    raw_oro=raw_orography(src)
    oro,oq=orography_stats(src,raw_oro)
    if temperature_only:
        f=None;mask=native_mask(ident,polys);qa=None
    else:
        f,mask,qa=factor(ident,oro,polys)
    out.mkdir(parents=True,exist_ok=False)
    imgs=out/'world';imgs.mkdir()
    accum=None if temperature_only else Windows(ident.shape)
    if retain_arrays:(out/'arrays').mkdir()
    frames=[];intervals=[];unavailable=[];crosscheck=None;crosscheck_last=None
    def emit(pid,h,a,scale,start,unit,native):
        if not np.isfinite(a).all():raise ValueError('missing corrected data')
        valid=(run+timedelta(hours=h)).strftime('%Y%m%d%H')
        name=f'{pid}_{valid}.webp'
        digest=save_webp(scale_rgba(a,scale),imgs/name)
        row={'product':pid,'lead_hours':h,'valid':valid,'interval_start_hours':start,
          'unit':unit,'palette':scale,'sha256':digest,'array_sha256':evidence_array_sha256(a),
          'file':'world/'+name,'bytes':(imgs/name).stat().st_size,'min':float(a.min()),'max':float(a.max()),'native_array_sha256':evidence_array_sha256(native)}
        if retain_arrays:
            rel='arrays/'+name.replace('.webp','.npz')
            np.savez_compressed(out/rel,native=native,world=a)
            row.update(array_file=rel,array_file_sha256=hashlib.sha256((out/rel).read_bytes()).hexdigest())
        frames.append(row)
    selected=select_leads(times,max_lead,temperature_only)
    for h in selected:
        valid=run+timedelta(hours=h)
        requested=['temperature_2m']+(['precipitation'] if h and not temperature_only else [])
        data=src.read(run,valid,requested)
        if 'temperature_2m' not in data:raise ValueError('missing T2m at '+str(h))
        t,_=field_stats(src,'temperature_2m',data['temperature_2m'])
        w,_,tq=correct_iran(ident,'temperature_2m',t,oro,polys)
        if not tq['complete_iran_correction'] or not np.array_equal(t[~mask],w[~mask]):
            raise ValueError('temperature correction incomplete')
        if temperature_only:
            qa=tq
        emit('t2m',h,w,'temp',h,'°C',t)
        if temperature_only or not h:continue
        if 'precipitation' not in data:raise ValueError('missing precipitation at '+str(h))
        p,stats=field_stats(src,'precipitation',data['precipitation'])
        start=accum.end
        accum.add(start,h,p)
        intervals.append({'start':start,'end':h,'sha256':evidence_array_sha256(p),'stats':stats})
        # Compare the reused factor with the original adapter at both ends
        # of this run, not just with a synthetic field.
        if crosscheck is None or h==selected[-1]:
            direct,_,q=correct_iran(ident,'precipitation',p,oro,polys)
            err=float(np.max(np.abs(direct-apply_factor(ident,p,f,mask))))
            if not q['complete_iran_correction'] or err>1e-6:raise ValueError('factor replay differs')
            if crosscheck is None:crosscheck=err
            if h==selected[-1]:crosscheck_last=err
        for pid,a,b,scale in due_windows(run,h,N.PR_WIN):
            if a not in times:
                unavailable.append({'product':pid,'lead':h,'reason':'native source has no exact window boundary'})
                continue
            native=accum.get(a,b)
            world=apply_factor(ident,native,f,mask)
            if not np.array_equal(native[~mask],world[~mask]) or np.any((native==0)&(world!=0)):
                raise ValueError('scope or zero precipitation changed')
            emit(pid,h,world,scale,a,'mm',native)
    result={'schema':1,'model':model,'domain':dom,'init_utc':run.isoformat(),'grid':ident.grid,
       'projection':'EPSG:4326','image_order':'north_to_south,west_to_east',
       'product_scope':'temperature_only' if temperature_only else 'temperature_and_precipitation',
       'requested_max_lead':max_lead,'source_max_lead':times[-1],'last_rendered_lead':selected[-1],
       'source_schedule_hours':times,'rendered_leads':selected,'native_intervals_read':len(intervals),
       'intervals':intervals,'boundary_sha256':hashlib.sha256(raw_boundary).hexdigest(),
       'dem_sha256':hashlib.sha256((Path(N.ASSETS)/'dem_iran.npz').read_bytes()).hexdigest(),
       'orography_sha256':evidence_array_sha256(raw_oro),'correction_version_sha256':correction_version_sha256(),
       'static_terrain_qa':qa,'first_factor_replay_max_abs_mm':crosscheck,'last_factor_replay_max_abs_mm':crosscheck_last,
       'frames':frames,'unavailable':unavailable,'image_bytes':sum(x['bytes'] for x in frames),
       'publication_ready':False}
    (out/'manifest.json').write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
    print(json.dumps({k:v for k,v in result.items() if k not in ('frames','intervals','unavailable','static_terrain_qa','source_schedule_hours','rendered_leads')},ensure_ascii=False))
    print(json.dumps({'frame_count':len(frames),'by_product':{p:sum(x['product']==p for x in frames) for p in sorted({x['product'] for x in frames})},'unsupported_windows':len(unavailable)}))
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--boundary',type=Path,required=True)
    p.add_argument('--max-lead',type=int,default=360);p.add_argument('--model',choices=['aifs','arpege','jma'],default='aifs')
    p.add_argument('--temperature-only',action='store_true');p.add_argument('--retain-arrays',action='store_true')
    a=p.parse_args();acquire(a.out,a.boundary,a.model,a.max_lead,a.temperature_only,a.retain_arrays)
