"""Strict native-grid primitives for global basic products. No host writes.

Adapters MUST verify interval boundaries, units and grid orientation against
provider metadata before constructing these records. Missing intervals/cells
are never replaced by zero, an earlier run, interpolation, or inferred snow.
Existing regional engine and palettes are intentionally not modified.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import numpy as np

UTC = timezone.utc

@dataclass(frozen=True)
class Identity:
    model: str
    domain: str
    run: datetime
    # native grid: nx, ny, lon0, lat0, dx, dy, ascending west/east and south/north
    grid: tuple

    def __post_init__(self):
        if self.run.tzinfo is None or self.run.utcoffset() != timedelta(0):
            raise ValueError('initialization must be UTC')
        nx, ny, lon, lat, dx, dy = self.grid
        if type(nx) is not int or type(ny) is not int or nx < 720 or ny < 360:
            raise ValueError('global grid dimensions')
        if not np.isfinite([lon,lat,dx,dy]).all() or dx <= 0 or dy <= 0:
            raise ValueError('grid coordinates')
        if max(abs(lon-dx/2+180),abs(lon+(nx-.5)*dx-180),abs(lat-dy/2+90),abs(lat+(ny-.5)*dy-90)) > .3:
            raise ValueError('grid does not cover globe')

    @property
    def shape(self): return (self.grid[1],self.grid[0])

@dataclass(frozen=True)
class Interval:
    identity: Identity
    variable: str
    unit: str
    start: int
    end: int
    values: np.ndarray


def checked(a, shape, lo=None, hi=None):
    a = np.asarray(a,dtype=np.float32)
    if a.shape != shape or np.isinf(a).any(): raise ValueError('field shape or infinity')
    good = np.isfinite(a)
    if not good.any(): raise ValueError('all data missing')
    if (lo is not None and np.any(a[good]<lo)) or (hi is not None and np.any(a[good]>hi)):
        raise ValueError('unphysical value or wrong unit')
    return a


def sum_window(identity, variable, start, end, intervals):
    """Consume intervals in chronological order; O(one global field) extra RAM.
    Every interval must be complete, same run/domain/grid, native mm of water.
    NaNs propagate per cell. A gap or overlap rejects the entire time window.
    """
    if variable not in ('precipitation','snowfall_water_equivalent'):
        raise ValueError('not a native water-equivalent accumulation')
    if type(start) is not int or type(end) is not int or not 0<=start<end<=384:
        raise ValueError('bad forecast window')
    cursor=start; result=None
    for frame in intervals:
        if frame.identity!=identity or frame.variable!=variable or frame.unit!='mm':
            raise ValueError('mixed run, grid, variable or unit')
        if type(frame.start) is not int or type(frame.end) is not int or frame.start!=cursor or not cursor<frame.end<=end:
            raise ValueError('gap, overlap or invalid interval')
        a=checked(frame.values,identity.shape,0)
        if result is None: result=a.copy()
        else: np.add(result,a,out=result)
        cursor=frame.end
    if cursor!=end or result is None: raise ValueError('incomplete forecast window')
    return result


def cumulative_difference(identity, variable, before, after):
    """Only two verified accumulations from init of the identical run/grid."""
    if variable not in ('precipitation','snowfall_water_equivalent'):
        raise ValueError('not a native water-equivalent accumulation')
    if any(f.identity!=identity or f.variable!=variable or f.unit!='mm' or f.start!=0 for f in (before,after)):
        raise ValueError('mixed cumulative origin, grid, variable or unit')
    start,end=before.end,after.end
    if type(start) is not int or type(end) is not int or not 0<=start<end<=384:
        raise ValueError('bad forecast window')
    a=checked(before.values,identity.shape,0); b=checked(after.values,identity.shape,0)
    result=b-a
    if np.any(result[np.isfinite(result)]<0): raise ValueError('cumulative reset or incompatible fields')
    return result


def due_windows(run, lead, specifications):
    """Use N.PR_WIN or N.SN_WIN unchanged. Long windows end at 06 UTC."""
    if run.tzinfo is None or run.utcoffset()!=timedelta(0) or type(lead) is not int or not 0<=lead<=384:
        raise ValueError('invalid UTC run/lead')
    if not lead:return []
    vt=run+timedelta(hours=lead); result=[]
    for pid,h,every,maxlead,scale in specifications:
        if lead>maxlead or lead<h:continue
        if h>=48:
            if vt.hour!=6:continue
        elif lead%every:continue
        result.append((pid,lead-h if h else 0,lead,'pr_'+scale))
    return result


def t2m_c(identity, values, unit):
    if unit=='K': values=np.asarray(values,dtype=np.float32)-273.15
    elif unit!='degC':raise ValueError('temperature unit')
    return checked(values,identity.shape,-110,65)


def height_dam(identity, values, unit):
    """Absolute 500hPa height; NOT the existing RH+height z500 product."""
    if unit=='m2 s-2':values=np.asarray(values,dtype=np.float32)/9.80665
    elif unit=='dam':values=np.asarray(values,dtype=np.float32)*10
    elif unit!='m':raise ValueError('height/geopotential unit')
    return checked(values,identity.shape,3500,6700)/10


def z500_anomaly(identity, valid, forecast_m, reference_m, reference_grid, reference_valid, reference_period, reference_source):
    """Reference must already have been independently aligned in space/time.
    Same equation as regional z500a; no regional-edge extrapolation or guessed
    climatology. Output is anomaly in dam and absolute contour field in dam.
    """
    if valid.tzinfo is None or valid.utcoffset()!=timedelta(0) or not identity.run<=valid<=identity.run+timedelta(hours=384):
        raise ValueError('invalid forecast validity')
    if reference_grid!=identity.grid or reference_valid!=valid or reference_period!=(1991,2020) or reference_source!='ERA5':
        raise ValueError('climatology contract mismatch')
    z=checked(forecast_m,identity.shape,3500,6700)
    c=checked(reference_m,identity.shape,3500,6700)
    return (z-c)/10,z/10


def merge_iran_correction(identity, variable, native, corrected, iran_mask):
    """Merge independently calculated existing regional correction on the same grid.

    Caller must establish Iran's polygon mask from verified boundaries and
    align native and corrected physical fields, not rendered pixels. This
    does not change the approved regional lapse or precipitation equations.
    Outside Iran, values are copied without elevation correction.
    """
    if variable not in ('temperature_2m','precipitation','snowfall_water_equivalent'):
        raise ValueError('no elevation correction allowed for this variable')
    limits = (-110,65) if variable == 'temperature_2m' else (0,None)
    a = checked(native,identity.shape,*limits)
    b = np.asarray(corrected,dtype=np.float32)
    mask = np.asarray(iran_mask)
    if b.shape != identity.shape or mask.shape != identity.shape or mask.dtype != np.bool_:
        raise ValueError('aligned correction and boolean Iran boundary mask required')
    if not mask.any() or mask.all():
        raise ValueError('invalid Iran mask extent')
    nx,ny,lon0,lat0,dx,dy = identity.grid
    ys,xs = np.nonzero(mask)
    # Broad geographic guard is not the Iran polygon; the verified mask is
    # still mandatory. Reject accidental masks outside the country vicinity.
    if np.any((lon0+xs*dx < 43) | (lon0+xs*dx > 64) |
              (lat0+ys*dy < 24) | (lat0+ys*dy > 41)):
        raise ValueError('mask extends outside Iran geographic guard')
    valid = np.isfinite(a[mask])
    inside = b[mask]
    if not valid.any() or not np.isfinite(inside[valid]).all():
        raise ValueError('incomplete Iran elevation correction')
    good = inside[valid]
    if np.any(good < limits[0]) or (limits[1] is not None and np.any(good > limits[1])):
        raise ValueError('unphysical corrected field')
    out = a.copy()
    out[mask] = np.where(valid,inside,np.nan)
    return out
