"""JMA precipitation staging arithmetic with exact-campaign evidence.

The independent producer values are comparison-only. Render the public
intermediary arrays, never export, copy, or redistribute the comparisons.
"""
from datetime import timedelta
import math
import numpy as np


def qualify_window(run, starts, ends, intervals):
    """Return bounded intermediary rain and audit, or fail closed.

    Each endpoint is (run, lead_h, millimetres, grib_packing_error_mm).
    Each intermediate is (run, 6h_end_h, signed_mm). Fetchers independently
    verify producer and intermediary grid/cycle/provenance before this gate.
    """
    srun, start, before, e0 = starts
    erun, end, after, e1 = ends
    if run.tzinfo is None or run.utcoffset()!=timedelta(0) or srun!=run or erun!=run:
        raise ValueError('same exact UTC source run required')
    if any(type(h) is not int or h%6 or not 0<=h<=264 for h in (start,end)) or start>=end:
        raise ValueError('invalid native endpoints')
    if any(not isinstance(e,(int,float)) or not math.isfinite(e) or e<0 for e in (e0,e1)):
        raise ValueError('invalid producer packing error')
    x,y = np.asarray(before,dtype=np.float64),np.asarray(after,dtype=np.float64)
    if x.shape!=y.shape or not x.size or any(not np.all(np.isfinite(a)&(a>=0)) for a in (x,y)):
        raise ValueError('invalid native cumulative values')
    if start==0 and (e0!=0 or np.any(x!=0)):
        raise ValueError('precipitation must start at exact zero at initialization')
    intervals=list(intervals)
    expected=list(range(start+6,end+1,6))
    if [(r,h) for r,h,_ in intervals]!=[(run,h) for h in expected]:
        raise ValueError('missing, duplicate, reordered or different-run intermediary spans')
    raw=np.zeros_like(x)
    for _,_,frame in intervals:
        a=np.asarray(frame,dtype=np.float64)
        if a.shape!=x.shape or not np.isfinite(a).all():
            raise ValueError('invalid intermediary precipitation field')
        raw += a
    native=y-x
    native_err=e0+e1
    # Open-Meteo precipitation packing shown by its OM field scale factor 10.
    # Allow at most a half-step per derived signed input plus roundoff.
    tolerance=native_err+0.0501*len(expected)
    if not math.isfinite(tolerance) or not np.isfinite(raw).all():
        raise ValueError('invalid/intermediate overflow')
    worst=float(np.max(np.abs(raw-native)))
    n_bad=int(np.count_nonzero(native < -(native_err+1e-7)))
    o_bad=int(np.count_nonzero(raw < -(tolerance+1e-7)))
    if n_bad or o_bad or worst>tolerance:
        raise ValueError('negative or cross-source disagreement exceeded exact packing bounds')
    out=raw.copy()
    out[out<0]=0
    return out, {'start':start,'end':end,'native_error_mm':native_err,
                 'intermediary_error_mm':tolerance,'disagreement_mm':worst,
                 'negative_intermediary_cells':int(np.count_nonzero(raw<0)),
                 'intermediary_minimum_mm':float(raw.min())}
