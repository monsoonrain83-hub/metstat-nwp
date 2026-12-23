"""Date-independent native weather diagnostic pipeline, not a calibrated health alert."""
import numpy as np
from scipy.ndimage import map_coordinates
from regional import near_surface_stability,ordered_directional_relief
from appi import Window,daily
from manifest import parse
def directional_model_orography(lat,lon,model_surface_height_m):
 """Wide 0.25° proxy: model-surface relief 50–100km, not high-res DEM or real airflow."""
 y,x=np.meshgrid(lat,lon,indexing='ij');z=np.asarray(model_surface_height_m,float)
 if z.shape!=y.shape:raise ValueError('orography grid mismatch')
 dlat=np.diff(lat);dlon=np.diff(lon)
 if not np.allclose(dlat,dlat[0]) or not np.allclose(dlon,dlon[0]):raise ValueError('regular grid required')
 good=np.isfinite(z)
 def sample(yy,xx):
  c=[(yy-lat[0])/dlat[0],(xx-lon[0])/dlon[0]]
  a=map_coordinates(np.where(good,z,0),c,order=1,mode='constant',cval=0,prefilter=False)
  b=map_coordinates(good.astype(float),c,order=1,mode='constant',cval=0,prefilter=False)
  return np.where(b>=.999,a/np.maximum(b,1e-12),np.nan)
 phi,lam=np.deg2rad(y),np.deg2rad(x)
 sectors=[]
 for az in range(0,360,45):
  stack=[]
  for km in (50,75,100):
   for angle in np.linspace(az-20,az+20,7):
    t=np.deg2rad(angle);delta=km/6371.
    yy=np.arcsin(np.sin(phi)*np.cos(delta)+np.cos(phi)*np.sin(delta)*np.cos(t))
    xx=lam+np.arctan2(np.sin(t)*np.sin(delta)*np.cos(phi),np.cos(delta)-np.sin(phi)*np.sin(yy))
    stack.append(sample(np.rad2deg(yy),np.rad2deg(xx))-z)
  a=np.stack(stack);full=np.isfinite(a).sum(axis=0)>=17
  import warnings
  with warnings.catch_warnings():
   warnings.filterwarnings('ignore',message='All-NaN slice')
   r=np.nanpercentile(a,90,axis=0)
  sectors.append(np.where(full,r,np.nan))
 return np.stack(sectors)
def weather_diagnostics(bundle,cycle,leads,terrain_sectors=None):
    lat,lon=bundle['lat'],bundle['lon']; a=bundle['fields'];leads=tuple(leads)
    if len(leads)<5 or leads[0]!=0 or leads[-1] not in (24,72) or not np.all(np.diff(leads)==6):raise ValueError('exact 6h windows')
    shape=(len(lat),len(lon))
    def field(n):
        v=np.stack([a[(h,n)] for h in leads]);assert v.shape==(len(leads),)+shape;return v
    u10,v10,u100,v100,u500,v500,tp,sp=[field(x) for x in ('10u','10v','100u','100v','u','v','tp','sp')]
    def partial(n):return np.stack([a.get((h,n),np.full(shape,np.nan))for h in leads])
    if (0,'z') in a:
        s=near_surface_stability(sp,partial('2t'),np.broadcast_to(a[0,'z'],sp.shape),{p:(partial('t_'+str(p)),partial('gh_'+str(p)))for p in (1000,925,850,700)})
    else:s={'delta_t_k':np.full(sp.shape,np.nan),'delta_theta_k':np.full(sp.shape,np.nan)}
    if terrain_sectors is None:down=np.full(sp.shape,np.nan)
    else:
        down,_=ordered_directional_relief(u10,v10,terrain_sectors)
        down=np.where(np.hypot(u10,v10)>=.2,down,np.nan)
    def duration(x,limit):
        good=np.isfinite(x);both=good[:-1]&good[1:]
        return (np.sum(both&(x[:-1]>=limit)&(x[1:]>=limit),axis=0)*6,np.sum(both,axis=0)*6)
    days=[]
    for k in range(leads[-1]//24):
        sl=slice(k*4,(k+1)*4+1);window=leads[sl]
        q=daily(Window(cycle,window[0],window),window,u10[sl],v10[sl],u500[sl],v500[sl],tp[sl],
                u100=u100[sl],v100=v100[sl],sp_pa=sp[sl])
        sh,sk=duration(s['delta_theta_k'][sl],np.finfo(float).eps);ih,ik=duration(s['delta_t_k'][sl],.5)
        a=down[sl];both=np.isfinite(a[:-1])&np.isfinite(a[1:]);cov=both.sum(axis=0)*6
        D=np.where(cov>0,np.sum(np.where(both,(a[:-1]+a[1:])*.5*6,0),axis=0)/np.maximum(cov,1),np.nan)
        ws=np.hypot(u100[sl],v100[sl])
        days.append({'mean10':q['mean10'],'mean100':np.sum((ws[:-1]+ws[1:])*.5,axis=0)/4,'rain24':q['rain_mm'],'stable_hours':sh,'stable_known_hours':sk,'inversion_hours':ih,'inversion_known_hours':ik,
                     'downstream_relief_mean_m':D,'downstream_relief_known_h':cov,'asi':q['asi'],'calm_hours':q['calm_hours']})
    return {'lat':lat,'lon':lon,**{k:np.stack([x[k]for x in days])for k in days[0]}}
