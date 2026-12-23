"""Stage exact ECMWF AIFS frames for review; never contact the publisher."""
import argparse,json,sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import time
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import eccodes as ec
import numpy as np
from omfiles import OmFileReader

def check(flag,reason):
    if not flag:raise ValueError(reason)
def digest(b):return sha256(b).hexdigest()
def arr_digest(a):return digest(np.ascontiguousarray(a,dtype='<f4').tobytes())
def strict_delta(a,b,pa,pb):
    d=a.astype(np.float64)-b.astype(np.float64)
    floor=-(pa+pb+1e-8)
    if float(d.min())<floor:raise ValueError(f'negative rain jump {d.min()} outside packing envelope {floor}')
    return np.maximum(d,0).astype(np.float32),int((d<0).sum())
def decode(file,run,p,h):
    data=file.read_bytes()
    check(data[:4]==b'GRIB' and data[-4:]==b'7777' and int.from_bytes(data[8:16],'big')==len(data),'bad GRIB framing')
    g=ec.codes_new_from_message(data)
    try:
        keys='shortName units typeOfLevel level stepType startStep endStep dataDate dataTime Ni Nj numberOfMissing'.split()
        typ={'tp':['tp','kg m**-2','surface',0,'accum',0],'2t':['2t','K','heightAboveGround',2,'instant',h],'z':['z','m**2 s**-2','isobaricInhPa',500,'instant',h]}[p]
        vals=[ec.codes_get(g,k) for k in keys]
        check(vals==typ+[h,int(run.strftime('%Y%m%d')),run.hour*100,1440,721,0],repr(vals))
        x=(ec.codes_get_array(g,'longitudes')+180)%360*4
        y=(ec.codes_get_array(g,'latitudes')+90)*4
        i=np.rint(x).astype(int);j=np.rint(y).astype(int);ix=j*1440+i
        check(max(abs(x-i))<1e-6 and max(abs(y-j))<1e-6 and ix.min()==0 and ix.max()==1440*721-1
            and np.bincount(ix,minlength=1440*721).min()==1 and ix.size==1440*721,'source grid invalid')
        a=np.empty((721,1440),np.float64)
        a[j,i]=ec.codes_get_values(g)
        check(np.isfinite(a).all(),'missing source cell')
        if p=='tp':check(a.min()>=0,'negative native precipitation')
        tolerance=ec.codes_get(g,'packingError') if p=='tp' else 0.0
        check(np.isfinite(tolerance) and tolerance>=0,'invalid packing error')
        return a,float(tolerance),digest(data)
    finally:ec.codes_release(g)
def rgba(z,s):
    lut=np.asarray([list(bytes.fromhex(c[1:]))+[255] for c in s['c']],np.uint8)
    steps=s['e'][1:-1]
    check(len(steps)+1==len(lut) and all(a<b for a,b in zip(steps,steps[1:])),'ambiguous public palette')
    visible=np.isfinite(z);out=np.zeros(z.shape+(4,),np.uint8)
    out[visible]=lut[np.digitize(z[visible],steps)]
    return out
def long_window_slots(run, horizon, span):
    return {h for h in range(span,horizon+1,6) if (run+timedelta(hours=h)).hour==6}

def main(args):
    legacy=args.legacy.resolve();sys.path.insert(0,str(legacy))
    from world_core_products import Identity,t2m_c
    from world_iran_adapter import correct_iran,polygon_mask
    from stage_render_only import save_webp
    import nwp_maps as m
    t=datetime.strptime(args.cycle,'%Y%m%d%H').replace(tzinfo=timezone.utc)
    ident=Identity('aifsw','ecmwf_aifs025_single',t,(1440,721,-180,-90,.25,.25))
    d=args.output; (d/'world').mkdir(parents=True,exist_ok=True); (d/'iran').mkdir(exist_ok=True)
    b=legacy/'assets/iran_boundary_site.json';db=legacy/'assets/dem_iran.npz'
    bh=digest(b.read_bytes());dh=digest(db.read_bytes())
    check(bh=='f5baf7608cfd306ab1ccbcf982ab0664f7a3b854b441d4d78c5d9ebe630b2264' and dh=='8ba8bd4e254db887992b1885ca343c3dfc419dd2476365b01460efa0fcc5b94d','unreviewed DEM or mask')
    poly=json.loads(b.read_bytes())['polygons']
    f=OmFileReader(str(args.orog));oro=(f if f.is_array else f.get_child_by_index(0))[:]
    o=digest(b'{"dtype":"<f4","shape":[721,1440]}\n'+np.ascontiguousarray(oro,dtype='<f4').tobytes())
    check(o=='edb705c0cc7a13ec0ce9103dd45d0f9586a8e2107337a3c7dd164aa67d129f0e','unreviewed source orography')
    base=m.Region('iran');rm=np.isfinite(base.dem)&polygon_mask(base.lon,base.lat,poly)
    lat=-90+np.arange(721)*.25;lon=-180+np.arange(1440)*.25
    ii=np.flatnonzero((lon>=43)&(lon<=64));jj=np.flatnonzero((lat>=24)&(lat<=41));wm=np.zeros(ident.shape,bool)
    wm[np.ix_(jj,ii)]=polygon_mask(*np.meshgrid(lon[ii],lat[jj]),poly)
    check(wm.sum()==2490 and rm.sum()==221398 and (base.lat[0]>base.lat[-1]).all(),'wrong Iran geometry')
    grid=SimpleNamespace(dom=ident.domain,lo0=-180,la0=-90,dx=.25,dy=.25,i0=0,j0=0)
    fac,rf,origin=correct_iran(ident,'precipitation',np.ones(ident.shape,np.float32),oro,poly)
    check(origin['complete_iran_correction'] and origin['outside_iran_unchanged'],'incomplete legacy terrain correction')
    bounds=[float(base.lon.min()),float(base.lat.min()),float(base.lon.max()),float(base.lat.max())] # centres; registry derives footprint edges
    cc=json.loads(args.catalog.read_bytes()); scale=cc['scales']
    code=digest((legacy/'world_iran_adapter.py').read_bytes())
    rain={0:(np.zeros(ident.shape,np.float32),0.,None)}; frames=[];held=[]
    def wait_file(path):
        stop=time.monotonic()+100
        while not path.exists() and time.monotonic()<stop:time.sleep(.25)
        return path
    def save(p,h,s,a,source,clipped=0):
        a=np.asarray(a,dtype=np.float32)
        if p=='t2m':
            w,r,qa=correct_iran(ident,'temperature_2m',a,oro,poly)
            check(qa['complete_iran_correction'],'incomplete temperature correction')
        else:
            w=a*fac
            r=(base.interp(grid,a)*rf).astype(np.float32)
            check((w[a==0]==0).all(),'terrain changed zeros')
        check(np.array_equal(w[~wm],a[~wm]) and np.array_equal(np.isfinite(r),rm),'correction mask changed physical footprint')
        if h in {6,24,120,240,360} and p=='pacc':
            w2,r2,qa=correct_iran(ident,'precipitation',a,oro,poly)
            check(np.max(abs(w-w2))<1e-4 and np.array_equal(r,r2,equal_nan=True),'optimized correction differs')
        pal='temp' if p=='t2m' else 'pr_h24';valid=(t+timedelta(hours=h)).strftime('%Y%m%d%H')
        file=f'{p}_{valid}.webp';wp=d/'world'/file;rp=d/'iran'/file
        # World arrays are south-first; Iran modelling canvas is already north-first.
        wh=save_webp(np.flipud(rgba(w,scale[pal])),wp);rh=save_webp(rgba(r,scale[pal]),rp)
        frames.append(dict(product=p,lead=h,valid=valid,interval_start_hours=s,interval_end_hours=h,
          file=file,units='°C' if p=='t2m' else 'mm',palette=pal,sha256=wh,bytes=wp.stat().st_size,
          source_array_sha256=arr_digest(a),origin='ECMWF Open Data production endpoint; exact range verified',
          producer='ECMWF',source_messages=[
              dict(native_sha256=sh,lead=lead,init=args.cycle,
                   short_name='2t' if p=='t2m' else 'tp',
                   interval_start_hours=lead if p=='t2m' else 0,interval_end_hours=lead,
                   step_type='instant' if p=='t2m' else 'accum',
                   units='K' if p=='t2m' else 'kg m**-2',
                   packing_error_mm=None if p=='t2m' else rain[lead][1])
              for sh,lead in zip(source,([s,h] if len(source)==2 else [h]),strict=True)],
          official_precip_sha256=(source[0] if len(source)==1 else digest(''.join(source).encode())) if p!='t2m' else None,
          source_message_sha256=source,quantization_residual_cells=clipped,corrected=True,
          finite_fraction=1.0,outside_iran_exact=True,iran_sha256=rh,iran_bytes=rp.stat().st_size,
          iran_supported_pixels=int(rm.sum()),iran_size=[r.shape[1],r.shape[0]]))
    long_slots={n:long_window_slots(t,args.horizon,n) for n in (48,120)}
    with ThreadPoolExecutor(max_workers=3) as wait:
        pending=[]
        for h in range(6,args.horizon+1,6):
            a,pa,ha=rain[h]=decode(wait_file(args.source/f'tp_{h:03}.grib2'),t,'tp',h)
            pending.append(wait.submit(save,'pacc',h,0,a,[ha]))
            for p,n in [('p6',6),('p24',24),('p48',48),('p120',120)]:
                if h<n or (n>=48 and h not in long_slots[n]):continue
                s=h-n;b,pb,hb=rain[s]
                try:z,clips=strict_delta(a,b,pa,pb)
                except ValueError as e:
                    held.append(dict(product=p,lead=h,start=s,reason=str(e))); continue
                pending.append(wait.submit(save,p,h,s,z,[ha] if s==0 else [hb,ha],clips))
            # Avoid pinning many matrices while slower WebP encodes run.
            while len(pending)>9:pending.pop(0).result()
            if h%24==0:print('reviewed precipitation to +',h,flush=True)
        for h in sorted({0,6,12,18,*range(24,args.horizon+1,24)}):
            a,_,g=decode(wait_file(args.source/f'2t_{h:03}.grib2'),t,'2t',h)
            pending.append(wait.submit(save,'t2m',h,h,t2m_c(ident,a,'K'),[g]))
            while len(pending)>9:pending.pop(0).result()
        for f in pending:f.result()
    frames.sort(key=lambda f:(f['lead'],f['product']))
    summary=dict(model='aifsw',run=args.cycle,source_domain=ident.domain,requested_lead_hours=args.horizon,published=False,publish_attempted=False,
      local_review_only=True,grid=ident.grid,iran_bounds=bounds,dem_sha256=dh,boundary_sha256=bh,
      orography_sha256=o,correction_version_sha256=code,counts=dict(Counter(x['product'] for x in frames)),
      source_grid_iran_cells=int(wm.sum()),frames=frames,withheld=held,
      scientific_window_policy='Exact same-run native cumulative endpoints, no gap fill; clip only bounded negative GRIB packing residuals')
    (d/'evidence.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(summary['counts'],len(held),flush=True)
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('cycle');a.add_argument('source',type=Path);a.add_argument('output',type=Path)
    a.add_argument('--legacy',type=Path,required=True);a.add_argument('--catalog',type=Path,required=True);a.add_argument('--orog',type=Path,required=True)
    a.add_argument('--horizon',type=int,choices=(24,360),default=360)
    main(a.parse_args())
