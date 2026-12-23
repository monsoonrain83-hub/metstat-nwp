"""ECMWF-only experimental meteorological pollution-retention potential.

Not an AQI, pollutant concentration forecast, health warning, or calibrated
Iranian operational danger scale. No producer/network side effects.
"""
from dataclasses import dataclass
import numpy as np

# Horton et al. (2012), classic daily ASI, originally calibrated over the US.
W10, W500, RAIN_MM = 3.2, 13.0, 1.0
# Experimental diagnostic thresholds, not authoritative health breakpoints.
LOW100, INVERSION_K = 4.0, 0.5
PALETTE = dict(
    colors=['#ffffff','#f3d447','#f49b29','#d73a34','#73268e'],
    names=['No elevated potential','Elevated','High','Very high','Persistent extreme potential'],
    fa=['بدون پتانسیل افزوده','افزوده','زیاد','بسیار زیاد','فوق‌العاده پایدار'],
    edges=[-.5,.5,1.5,2.5,3.5,4.5],
)

@dataclass(frozen=True)
class Window:
    run: str
    start: int
    leads: tuple[int,...]
    def validate(self, expected):
        if self.leads != tuple(expected) or self.leads[0] != self.start or self.leads[-1] != self.start + 24:
            raise ValueError("complete same-run 24h lead contract required")
        dt = np.diff(self.leads)
        if not np.isin(dt,[3,6]).all():
            raise ValueError("missing or unsupported time interval")
        return dt.astype(np.float64)

def _arr(x,shape=None):
    a=np.asarray(x,dtype=np.float64)
    if a.ndim<1 or (shape is not None and a.shape!=shape):
        raise ValueError("grid/time shape mismatch")
    return a

def _avg(x,dt):
    dt=dt.reshape((-1,)+(1,)*(x.ndim-1))
    return np.sum((x[:-1]+x[1:])*0.5*dt,axis=0)/24.

def _hours(x,dt):
    # Count only intervals whose two bounding samples satisfy the diagnostic.
    # This is conservative and does not infer conditions between missing samples.
    dt=dt.reshape((-1,)+(1,)*(x.ndim-1))
    return np.sum((x[:-1]&x[1:])*dt,axis=0)

def _optional_speed(u,v,shape):
    if u is None or v is None: return None
    return np.hypot(_arr(u,shape),_arr(v,shape))

def daily(window,expected,u10,v10,u500,v500,tp_cum_mm, *,
          u100=None,v100=None,t2_k=None,sp_pa=None,t925_k=None,t850_k=None):
    dt=window.validate(expected)
    u10=_arr(u10); shape=u10.shape
    if shape[0]!=len(window.leads): raise ValueError("time axis mismatch")
    v10,u500,v500,tp=map(lambda a:_arr(a,shape),(v10,u500,v500,tp_cum_mm))
    s10,s500=np.hypot(u10,v10),np.hypot(u500,v500)
    tp_diff=np.diff(tp,axis=0)
    valid=(np.isfinite(s10).all(axis=0)&np.isfinite(s500).all(axis=0)&
           np.isfinite(tp).all(axis=0)&(tp>=0).all(axis=0)&(tp_diff>=0).all(axis=0))
    if sp_pa is not None:
        sp=_arr(sp_pa,shape)
        valid&=np.isfinite(sp).all(axis=0)&(sp>50000).all(axis=0)
    else: sp=None
    w10,w500=_avg(s10,dt),_avg(s500,dt)
    rain=tp[-1]-tp[0]
    dry=rain<RAIN_MM
    asi=valid&dry&(w10<W10)&(w500<W500)
    calm_hours=_hours(s10<W10,dt)
    # Real 100m wind is a near-ground wind proxy, not a BLH or ventilation coefficient.
    s100=_optional_speed(u100,v100,shape)
    if s100 is None:
        weak_mix_hours=np.full(shape[1:],np.nan)
    else:
        weak_mix_hours=np.where(np.isfinite(s100).all(axis=0),_hours((s10<W10)&(s100<LOW100),dt),np.nan)
    # Nearest pressure level strictly above ground (+10 hPa safety margin).
    # Temperature increasing with height is inversion evidence at these coarse levels,
    # not a measurement of the height or strength of a shallow boundary-layer inversion.
    inversion_hours=np.full(shape[1:],np.nan)
    theta_delta=np.full(shape[1:],np.nan)
    if sp is not None and t2_k is not None and (t925_k is not None or t850_k is not None):
        t2=_arr(t2_k,shape)
        z925=_arr(t925_k,shape) if t925_k is not None else np.full(shape,np.nan)
        z850=_arr(t850_k,shape) if t850_k is not None else np.full(shape,np.nan)
        # Only choose 850 if 925 is below ground; never hide missing valid 925 with 850.
        use925=sp>93500.; use850=(~use925)&(sp>86000.)
        tl=np.where(use925,z925,np.where(use850,z850,np.nan))
        pl=np.where(use925,92500.,np.where(use850,85000.,np.nan))
        inv=(tl-t2)>=INVERSION_K
        ok=np.isfinite(tl).all(axis=0)&np.isfinite(t2).all(axis=0)
        inversion_hours=np.where(ok,_hours(inv,dt),np.nan)
        theta=tl*(100000./pl)**(287.05/1004.0)-t2*(100000./sp)**(287.05/1004.0)
        theta_delta=np.where(ok,_avg(theta,dt),np.nan)
    # Local retention potential can be nonzero even when upper-level winds
    # defeat the binary ASI. Class thresholds are an experimental visualization.
    # No high class based on a single instant or a missing field.
    retention=valid&dry&(calm_hours>=12)
    corroborated=asi|(weak_mix_hours>=6)|(inversion_hours>=6)
    base=np.where(valid,0.,np.nan)
    base=np.where(valid&dry&(calm_hours>=6),1.,base)
    base=np.where(retention|asi,2.,base)
    strong=retention&(calm_hours>=18)&corroborated
    base=np.where(strong,3.,base)
    return dict(run=window.run,start=window.start,valid=valid,mean10=w10,mean500=w500,
                rain_mm=rain,asi=asi,calm_hours=calm_hours,
                weak_mix_hours=weak_mix_hours,inversion_hours=inversion_hours,
                theta_delta_k=theta_delta,retention=retention,base=base)

class Persistence:
    """No gap bridging or mixed-cycle continuation. Unknown days reset streak."""
    def __init__(self): self.run=None; self.last=None; self.streak=None
    def update(self,d):
        valid=np.asarray(d['valid'],bool); retention=np.asarray(d['retention'],bool)
        base=np.asarray(d['base'],float)
        if self.run!=d['run'] or self.last!=d['start']-24:
            self.streak=np.zeros(valid.shape,np.int16)
        if self.streak.shape!=valid.shape: raise ValueError("grid shape changed")
        self.streak=np.where(valid&retention,self.streak+1,0)
        # Escalate only on sustained dry/weak-wind conditions. Extreme purple is
        # at least 3 consecutive complete days AND strong evidence in present day.
        level=np.where(valid,base,np.nan)
        level=np.where(valid&retention&(self.streak>=2),np.maximum(level,3),level)
        level=np.where(valid&retention&(self.streak>=3)&(base>=3),4.,level)
        self.run,self.last=d['run'],d['start']
        return dict(level=level,streak=np.where(valid,self.streak,np.nan))
