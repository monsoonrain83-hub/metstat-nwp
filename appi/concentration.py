"""CAMS pollutant-specific references, not inferred concentrations or official Iranian AQI.
US EPA May 2024 PM breakpoints, as an explicitly labelled comparison.
No synthetic severity from static susceptibility or wind.
"""
import numpy as np
PALETTE=('#d8e9dc','#f9e443','#f59334','#d93d39','#853d91','#7b1937')
LABELS=('Good','Moderate','Unhealthy for sensitive groups','Unhealthy','Very unhealthy','Hazardous reference')
def pm_category(concentration,*,species):
    """0..5 PM24 reference categories; missing invalid stays NaN.
    EPA 2024 concentration truncation before breakpoints; top category open ended."""
    c=np.asarray(concentration,float)
    # Round only tiny machine precision noise, do not round actual measurements.
    if species=='pm2_5':
        x=np.floor(c*10+1e-8)/10
        bounds=[9.0,35.4,55.4,125.4,225.4]
    elif species=='pm10':
        x=np.floor(c+1e-8)
        bounds=[54,154,254,354,424]
    else:
        raise ValueError("unsupported pollutant or averaging period")
    return np.where(np.isfinite(c)&(c>=0),np.searchsorted(bounds,x,side='left'),np.nan)

def mean24(values, timestamps_h, *, native_interval_h=3):
    a=np.asarray(values,float);t=np.asarray(timestamps_h,float)
    # Exact 24h time window; preserve native samples, no extrapolation.
    if a.ndim<1 or a.shape[0]!=len(t) or len(t)<2 or t[-1]-t[0]!=24 or not np.all(np.diff(t)==native_interval_h):
        raise ValueError("24h complete, regularly sampled native forecast required")
    good=np.isfinite(a).all(axis=0)&(a>=0).all(axis=0)
    avg=np.sum((a[1:]+a[:-1])*.5,axis=0)*native_interval_h/24
    return np.where(good,avg,np.nan)

def combine_pm(pm25,pm10):
    a=pm_category(pm25,species='pm2_5');b=pm_category(pm10,species='pm10')
    if a.shape!=b.shape: raise ValueError("PM shape mismatch")
    # Both sources required for complete combined reference; do not silently accept gaps.
    complete=np.isfinite(a)&np.isfinite(b)
    return {'pm25_category':a,'pm10_category':b,
            'combined_pm_reference':np.where(complete,np.maximum(a,b),np.nan),
            'combined_pm_complete':complete}

def present(pm25,pm10,*,dust=None,retention=None,source_cycle,valid_start,valid_end):
    out=combine_pm(pm25,pm10)
    out.update(source='CAMS global atmospheric composition forecast',
               source_cycle=source_cycle,valid_start=valid_start,valid_end=valid_end,
               native_grid_degrees=.4,reference='US EPA 2024 PM comparison only, not full AQI')
    # Dust overlaps PM and can be defined differently by particle size.
    if dust is not None: out['dust_mass_concentration_ug_m3']=np.asarray(dust,float)
    if retention is not None: out['meteorological_retention_diagnostic']=retention
    return out
