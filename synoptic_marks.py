"""True data-field contours. Never infer an absolute contour from anomaly colors."""
import numpy as np
from scipy.ndimage import gaussian_filter
BLUE='#164DBB'
RED='#CC292C'
MARKS={540:BLUE,579:RED}
FIELDS={'z500','z500a','z500h','z500an','thk','thk1000'}
def contour_marks(product):
    return dict(MARKS) if product in FIELDS else {}
def known_bounds(data):
    z=np.asarray(data,dtype=float)
    keep=np.isfinite(z)
    if z.ndim!=2 or min(z.shape)<2 or np.count_nonzero(keep)<4:return None
    if np.ptp(z[keep])<=1e-8:return None
    return z,keep
def smoothed_field(data,sigma):
    """Use normalized support; no globally filled holes are treated as data."""
    bounds=known_bounds(data)
    if bounds is None:return None
    n,valid=bounds
    if sigma>0 and not valid.all():
        support=gaussian_filter(valid.astype(float),sigma)
        smooth=gaussian_filter(np.where(valid,n,0),sigma)
        smooth=np.divide(smooth,support,out=np.zeros_like(smooth),where=support>0)
        valid=valid&(support>.85)
    else:smooth=gaussian_filter(n,sigma) if sigma>0 else n
    return np.ma.array(smooth,mask=~valid)
def draw_marks(ax, x,y,data,levels,blur):
    z=smoothed_field(data,blur)
    if z is None or not z.count():return {}
    from matplotlib import patheffects
    result={}
    for value,color in sorted((levels or {}).items()):
        if not float(z.min())<value<float(z.max()):continue
        cs=ax.contour(x,y,z,levels=[value],colors=[color],linewidths=[2.5],linestyles='solid',zorder=6)
        if not any(len(v)>1 for seg in cs.allsegs for v in seg):continue
        s=[patheffects.withStroke(linewidth=3.8,foreground=(1,1,1,.88))]
        for artist in getattr(cs,'collections',[cs]):
            artist.set_path_effects(s)
        labels=ax.clabel(cs,fmt='%d',fontsize=8,colors=[color],inline=True,inline_spacing=4)
        for label in labels:
            label.set_fontweight('bold')
            label.set_path_effects([patheffects.withStroke(linewidth=2,foreground='white')])
        result[value]=cs
    return result
