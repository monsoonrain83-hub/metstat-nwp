"""Regional ventilation predictors, not a fitted AQI or an arbitrary wind threshold.

All time arrays are same-run on the same weather grid. DEM sector descriptors
are static relative relief (m), in the transport azimuth clockwise from north.
The output is a set of physically interpretable predictors for local calibration.
"""
import numpy as np

def ordered_directional_relief(u, v, relief):
    """Wind vector points TO the destination. Interpolate circular sectors."""
    u,v=np.asarray(u,float),np.asarray(v,float)
    r=np.asarray(relief,float)
    if u.shape != v.shape or r.shape != (8,)+u.shape[1:]:
        raise ValueError("wind/8-sector DEM geometry mismatch")
    speed=np.hypot(u,v)
    az=(np.degrees(np.arctan2(u,v))%360)/45.
    az=np.where(np.isfinite(az),az,0.)
    i=np.floor(az).astype(int)%8
    frac=az-np.floor(az)
    rr=np.broadcast_to(r[:,None,...],(8,)+u.shape)
    def interp(idx):
        a=np.take_along_axis(rr,idx[None,...]%8,axis=0)[0]
        b=np.take_along_axis(rr,(idx[None,...]+1)%8,axis=0)[0]
        return np.where(frac==0,a,a*(1-frac)+b*frac)
    # Calm air has no well-defined downstream direction.
    ok=(speed>0)&np.isfinite(speed)
    return np.where(ok,interp(i),np.nan),np.where(ok,interp(i+4),np.nan)

def near_surface_stability(sp_pa,t2_k,z_surface_m,levels):
    """Closest eligible measured PL above ground by >10hPa, height 0–1000m.
    levels maps pressure hPa --> (temperature K, geopotential HEIGHT in m).
    Missing shallow eligible record remains unknown; no silent deeper substitute.
    """
    sp,t2,z=np.broadcast_arrays(np.asarray(sp_pa,float),np.asarray(t2_k,float),np.asarray(z_surface_m,float))
    tl,pl,dz=np.full(sp.shape,np.nan),np.full(sp.shape,np.nan),np.full(sp.shape,np.nan)
    reserved=np.zeros(sp.shape,bool)
    for p in sorted(levels,reverse=True):
        tk,zh=(np.asarray(a,float) for a in levels[p])
        if tk.shape!=sp.shape or zh.shape!=sp.shape: raise ValueError("pressure level shape mismatch")
        cand=(~reserved)&(sp>p*100+1000)
        # If eligible but data missing, reserve; do not conceal missing sample.
        reserved|=cand
        dh=zh-z
        ok=cand&np.isfinite(tk)&np.isfinite(dh)&(dh>0)&(dh<=1000)
        tl=np.where(ok,tk,tl);pl=np.where(ok,p*100,pl);dz=np.where(ok,dh,dz)
    good=np.isfinite(t2)&(t2>0)&np.isfinite(sp)&(sp>50000)
    dt=np.where(good,tl-t2,np.nan)
    dtheta=tl*(100000/pl)**(287.05/1004.0)-t2*(100000/sp)**(287.05/1004.0)
    return dict(delta_t_k=dt,delta_theta_k=np.where(good,dtheta,np.nan),
                theta_gradient_k_per_km=np.where(good,dtheta/dz*1000,np.nan),
                depth_m=dz,pressure_pa=pl)

def ventilation(u,v,*,blh_m=None,relief=None,temperature_k=None,
                rain_cumulative_mm=None,leads=None):
    """Ventilation coefficient only with real boundary-layer height.
    Rain intensity is a graded predictor (never a universal zero-risk gate).
    """
    u,v=np.asarray(u,float),np.asarray(v,float)
    if u.shape!=v.shape:raise ValueError("wind shape mismatch")
    speed=np.hypot(u,v)
    out={'wind_speed_m_s':speed}
    if blh_m is not None:
        h=np.asarray(blh_m,float)
        if h.shape!=u.shape:raise ValueError("BLH shape mismatch")
        out['ventilation_proxy_m2_s']=np.where(h>=0,h*speed,np.nan)
        # U10 or U100 times true BLH is a proxy; not mean mixed-layer wind.
    if relief is not None:
        down,up=ordered_directional_relief(u,v,relief)
        out['downstream_relief_m']=down;out['upstream_relief_m']=up
        out['basin_relief_p90_m']=np.nanpercentile(relief,90,axis=0)
    if temperature_k is not None:
        t=np.asarray(temperature_k,float)
        if t.shape!=u.shape: raise ValueError("temperature shape mismatch")
        out['temperature_k']=t
    if rain_cumulative_mm is not None:
        rain=np.asarray(rain_cumulative_mm,float)
        dh=np.diff(np.asarray(leads,float))
        if rain.shape!=u.shape or len(dh)!=len(u)-1 or (dh<=0).any(): raise ValueError("rain/time mismatch")
        dr=np.diff(rain,axis=0)
        out['rain_rate_mm_h']=np.where(dr>=0,dr/dh.reshape((-1,)+(1,)*(u.ndim-1)),np.nan)
    return out

def predictors_for_calibration(m, *, month, emissions=None, dust=None):
    """Do not fabricate missing emissions, seasonal norms or dust. 
    Keep physical emissions flux and actual ambient concentration distinct."""
    if not 1<=month<=12: raise ValueError("calendar month required")
    out=dict(m)
    out['month_sin']=np.sin(2*np.pi*(month-1)/12)
    out['month_cos']=np.cos(2*np.pi*(month-1)/12)
    if emissions is not None:
        out['emission_flux_by_species']=emissions
    if dust is not None:
        out['dust_concentration_ug_m3']=np.asarray(dust,float)
    return out

def pressure_stability_approx(sp_pa,t2_k,levels):
    """Dry hypsometric depth proxy between surface and nearest eligible PL.
    Use when true model-surface geopotential is unavailable; not measured depth,
    inversion strength/profile, PBLH, or actual mixing depth.
    """
    sp,t2=np.broadcast_arrays(np.asarray(sp_pa,float),np.asarray(t2_k,float))
    chosen=np.full(sp.shape,np.nan);pres=np.full(sp.shape,np.nan)
    reserved=np.zeros(sp.shape,bool)
    for p in sorted(levels,reverse=True):
        tk=np.asarray(levels[p],float)
        if tk.shape!=sp.shape:raise ValueError("pressure level shape mismatch")
        candidate=(~reserved)&(sp>p*100+1000.)
        reserved|=candidate
        chosen=np.where(candidate,tk,chosen);pres=np.where(candidate,p*100.,pres)
    with np.errstate(divide='ignore',invalid='ignore'):
        depth=287.05/9.80665*(chosen+t2)/2*np.log(sp/pres)
        valid=(sp>50000)&(t2>0)&(chosen>0)&np.isfinite(depth)&(depth>0)&(depth<=1000)
        dtheta=chosen*(100000/pres)**(287.05/1004.)-t2*(100000/sp)**(287.05/1004.)
        return {'estimated_depth_m':np.where(valid,depth,np.nan),
          'delta_t_k':np.where(valid,chosen-t2,np.nan),'delta_theta_k':np.where(valid,dtheta,np.nan),
          'pressure_pa':np.where(valid,pres,np.nan)}
