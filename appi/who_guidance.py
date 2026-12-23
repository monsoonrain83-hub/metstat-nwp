"""WHO 2021 guideline comparison, separate from EPA PM severity and official AQI.
Ratio is concentration relative to guideline, not a clinically calibrated severity
scale. Ozone uses approximated maximum rolling 8h from native 3h forecast samples.
"""
import numpy as np
from concentration import mean24
LIMITS={'pm2_5':15.,'pm10':45.,'carbon_monoxide':4000.,'nitrogen_dioxide':25.,'sulphur_dioxide':40.,'ozone':100.}
def ozone_max8_approx(values,times):
    a=np.asarray(values,float);t=np.asarray(times,float)
    # Native 3h window must be complete. No extrapolation at forecast edges.
    valid=np.isfinite(mean24(a,t))
    # Piecewise-linear integration, hourly candidate starts; no claim hourly source.
    windows=[]
    for start in np.arange(t[0],t[-1]-8+1,1):
        knots=np.r_[start,t[(t>start)&(t<start+8)],start+8]
        values=[]
        for u in knots:
            j=int(np.searchsorted(t,u,side='right')-1)
            if u==t[-1]:values.append(a[-1]);continue
            v=(u-t[j])/(t[j+1]-t[j]);values.append(a[j]*(1-v)+a[j+1]*v)
        arr=np.stack(values);dt=np.diff(knots).reshape((-1,)+(1,)*(a.ndim-1))
        windows.append(np.sum((arr[1:]+arr[:-1])*.5*dt,axis=0)/8.)
    return np.where(valid,np.max(np.stack(windows),axis=0),np.nan)

def compared(native,times):
    if set(native)!=set(LIMITS):raise ValueError('all six relevant pollutants required')
    fields={}
    for k in LIMITS:
        fields[k]=ozone_max8_approx(native[k],times) if k=='ozone' else mean24(native[k],times)
    ratios=np.stack([fields[k]/LIMITS[k] for k in LIMITS])
    complete=np.isfinite(ratios).all(axis=0)
    # Exposure ratios not comparable health-impact scores. No sums.
    peak=np.where(complete,np.max(ratios,axis=0),np.nan)
    dominant=np.where(complete,np.argmax(np.where(np.isfinite(ratios),ratios,-np.inf),axis=0),-1)
    count=np.where(complete,np.sum(ratios>1,axis=0),np.nan)
    return dict(fields=fields,ratios_by_species=ratios,max_guideline_ratio=peak,dominant_species_index=dominant,exceedance_count=count,complete=complete)
