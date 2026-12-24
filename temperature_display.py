'''Display-only bounded temperature interpolation. No physical field mutation.'''
import numpy as np
from scipy.ndimage import map_coordinates

DIRECT_TEMPERATURE_IDS=frozenset(('t2m','t2mr','tsoil','tmax','tmaxr','tmin','tminr'))

def bounded_temperature_display(native, coords, baseline, background, reasons=None):
    '''Use the reviewed 3 C transition and local 2x2 bounds before palette.
    baseline is the authoritative rendered-grid field (including any existing DEM term).
    background is its exact existing order-1 source interpolation before the DEM term.
    Whole-source nonfinite or inadequate halo falls back to the original baseline.
    No new extrema or native sample changes; never change the analytical baseline.
    '''
    def fallback(reason):
        if reasons is not None: reasons[reason]=reasons.get(reason,0)+1
        return baseline
    if any(np.ma.is_masked(v) for v in (native,coords,baseline,background)):
        return fallback("masked_input")
    a=np.asarray(native)
    x=np.asarray(coords)
    f=np.asarray(baseline)
    lin=np.asarray(background)
    if (a.ndim!=2 or min(a.shape)<7 or x.ndim!=3 or x.shape[0]!=2 or
        x.shape[1:]!=f.shape or lin.shape!=f.shape or f.ndim!=2 or
        not np.issubdtype(f.dtype,np.floating) or not np.issubdtype(a.dtype,np.floating) or
        not np.isfinite(a).all() or not np.isfinite(x).all() or not np.isfinite(lin).all()):
        return fallback("invalid_or_nonfinite_source")
    good=np.isfinite(f)
    if not good.any():return fallback("no_finite_baseline")
    y,z=x
    ny,nx=a.shape
    # Three native-cell halo around the displayed cell-edge extent; no extrapolated cubic.
    halo=(y>=2.5)&(y<=ny-3.5)&(z>=2.5)&(z<=nx-3.5)
    if not np.any(halo&good):return fallback("insufficient_native_halo")
    y0=np.floor(np.clip(y,0,ny-1)).astype(np.int32)
    z0=np.floor(np.clip(z,0,nx-1)).astype(np.int32)
    y1=np.minimum(y0+1,ny-1);z1=np.minimum(z0+1,nx-1)
    v00,v01,v10,v11=a[y0,z0],a[y0,z1],a[y1,z0],a[y1,z1]
    lo=np.minimum(np.minimum(v00,v01),np.minimum(v10,v11))
    hi=np.maximum(np.maximum(v00,v01),np.maximum(v10,v11))
    cubic=map_coordinates(a,x,order=3,mode='nearest',prefilter=True)
    # Strong fronts keep the baseline bilinear background; cubic may not overshoot.
    # Taper cubic contribution only in weak-to-strong transition; zero at >=3 C.
    weight=np.where(halo,np.clip((3.0-(hi-lo))/0.5,0.0,1.0),0.0)
    hybrid=lin+weight*(np.clip(cubic,lo,hi)-lin)
    # Snap only exact native centres (small floating round-off allowance).
    yn=np.rint(y);zn=np.rint(z)
    exact=halo & (np.abs(y-yn)<=1e-6)&(np.abs(z-zn)<=1e-6)
    if exact.any():
        samples=a[yn[exact].astype(np.int32),zn[exact].astype(np.int32)]
        if np.max(np.abs(lin[exact]-samples))>1e-3:return fallback("axis_or_background_mismatch")
        hybrid[exact]=samples
    # Preserve the original terrain/other correction exactly at display precision.
    delta=hybrid-lin
    active=good & halo & ~exact & (delta!=0) & np.isfinite(delta)
    if not active.any():return baseline
    # Bounds are raw local bounds shifted by the already existing pointwise correction.
    local_lo=f[active]+(lo[active]-lin[active])
    local_hi=f[active]+(hi[active]-lin[active])
    lo_f=float(f[good].min()); hi_f=float(f[good].max())
    out=f.copy()
    out[active]=np.clip(np.clip(f[active]+delta[active],local_lo,local_hi),lo_f,hi_f)
    # Preserve original corrected-raster extreme anchors and exact native centres.
    out[good & ((f==lo_f)|(f==hi_f))]=f[good & ((f==lo_f)|(f==hi_f))]
    return out

def display_native_for(pid, P, st, D, vt, cache):
    '''Read only the matching native input; reuse one extrema stack per step.
    Called only after Engine.make has succeeded (all its time guards remain authoritative).
    Missing native extrema marker never causes a new display interpolation.
    '''
    key=pid[:-1] if pid in ('t2mr','tmaxr','tminr') else pid
    if key in cache:return cache[key]
    d=D.get('main',{})
    v=None
    if key=='t2m':
        v=d.get('temperature_2m')
    elif key=='tsoil':
        v=d.get('soil_temperature_0_to_7cm',d.get('soil_temperature_0_to_10cm'))
    elif key in ('tmax','tmin'):
        from datetime import timedelta
        ser=st.tser['main'];wd=P.get('win_d',1)
        ts=sorted(t for t in ser if vt-timedelta(hours=24*wd)<t<=vt)
        slot=1 if key=='tmax' else 2
        marker=4 if key=='tmax' else 5
        if ts and all(ser[t][slot] is not None for t in ts):
            if st.model!='ecmwf' or all(len(ser[t])>marker and ser[t][marker] for t in ts):
                if any(np.ma.is_masked(ser[t][slot]) for t in ts):
                    cache[key]=None
                    return None
                op=np.nanmax if key=='tmax' else np.nanmin
                v=op(np.stack([ser[t][slot] for t in ts]),0)
    cache[key]=v
    return v

def temperature_plot_field(pid,P,st,D,R,vt,baseline,cache,reasons=None):
    '''Return only a presentation candidate; masks, point data and model math untouched.'''
    if pid not in DIRECT_TEMPERATURE_IDS or P.get('sc')!='temp':return baseline
    native=display_native_for(pid,P,st,D,vt,cache)
    if native is None:
        if reasons is not None: reasons["missing_native"]=reasons.get("missing_native",0)+1
        return baseline
    if np.ma.is_masked(native) or np.ma.is_masked(baseline):
        if reasons is not None: reasons["masked_input"]=reasons.get("masked_input",0)+1
        return baseline
    src=st.srcs['main']
    background=R.interp(src,native) # same bilinear path used by existing make/lapse
    return bounded_temperature_display(native,R.idx(src),baseline,background,reasons)
