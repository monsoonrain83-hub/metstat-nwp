"""Regional environmental predictors from actual IFS 2m dewpoint, MSL pressure,
soil-layer volumetric moisture, snow water equivalent, and land mask.
These are source/dispersion covariates, not calibrated dust activation or health risk.
"""
import numpy as np,json
from pathlib import Path
def environment_features(lat,lon,temperature_k,dewpoint_k,msl_pa,soil,sd_m_water,land,tp_cum_mm):
    lat=np.asarray(lat);lon=np.asarray(lon);t=np.asarray(temperature_k,float);td=np.asarray(dewpoint_k,float)
    m=np.asarray(msl_pa,float);q=np.asarray(soil,float);sn=np.asarray(sd_m_water,float);land=np.asarray(land,float);tp=np.asarray(tp_cum_mm,float)
    if not all(a.shape==t.shape for a in (td,m,q,sn,tp))or t.shape[1:]!=land.shape or t.shape[0] not in (5,13):raise ValueError('invalid environmental grid')
    # Magnus saturation pressure relative to water; not a diagnosed RH observation.
    c=t-273.15;dc=td-273.15;rh=100*np.exp(17.625*dc/(243.04+dc)-17.625*c/(243.04+c))
    rh=np.where(np.isfinite(rh)&(t>180)&(td>180)&(rh>=0)&(rh<=110),rh,np.nan)
    dy=6371000*np.deg2rad(lat[1]-lat[0]);dx=6371000*np.cos(np.deg2rad(lat))*np.deg2rad(lon[1]-lon[0])
    gy=np.gradient(m,axis=1)/dy;gx=np.gradient(m,axis=2)/dx[None,:,None]
    gradient=np.hypot(gx,gy)*1000 # hPa per 100km
    # Only modeled land, not sea pixels whose soil fields may be zero.
    landmask=np.isfinite(land)&(land>=.5)
    q=np.where(landmask[None,:,:]&(q>=0)&(q<=1),q,np.nan)
    sn=np.where(landmask[None,:,:]&(sn>=0),sn*1000,np.nan)
    def avg(a):return np.sum((a[:-1]+a[1:])*.5,axis=0)/4
    output=[]
    for i in range(t.shape[0]//4):
      sl=slice(i*4,i*4+5);p=np.diff(tp[sl],axis=0)
      output.append(dict(t2_mean_c=avg(c[sl]),rh_mean_pct=avg(rh[sl]),mean_msl_gradient_hpa100km=avg(gradient[sl]),
          soil_layer1_mean_pct=avg(q[sl])*100,snow_water_max_mm=np.max(sn[sl],axis=0),
          max_sampled_6h_rain_rate=np.where((p>=0).all(axis=0),np.max(p,axis=0)/6,np.nan)))
    return {k:np.stack([x[k]for x in output])for k in output[0]}
if __name__=='__main__':
 a=np.load('ifs_environment_72h.npz');v=np.load('ifs_iran_01_vertical_72h.npz');w=np.load('ifs_iran_01_72h.npz')
 assert np.array_equal(a['lat'],v['lat'])and np.array_equal(a['lon'],v['lon'])
 s=environment_features(a['lat'],a['lon'],v['2t'],a['2d'],a['msl'],a['vsw'],a['sd'],a['lsm'],w['tp'])
 np.savez_compressed('regional_environment_features_72h.npz',lat=a['lat'],lon=a['lon'],**s)
 report={'source':'actual native IFS 0.1° 06Z 23 Dec 2026 72h','units':{'t2_mean_c':'°C','rh_mean_pct':'% over water','mean_msl_gradient_hpa100km':'hPa/100km','soil_layer1_mean_pct':'volumetric percent in model first soil layer (land only)','snow_water_max_mm':'mm snow-water equivalent (land only)','max_sampled_6h_rain_rate':'mm/h over 6-hour interval'},'samples':{}}
 for name,(y,x)in {'Tehran':(35.7,51.4),'Isfahan':(32.7,51.7),'Shiraz':(29.6,52.6),'Ahvaz':(31.3,48.7),'Zahedan':(29.5,60.9),'Zabol':(31.0,61.5)}.items():
  i=np.argmin(abs(a['lat']-y));j=np.argmin(abs(a['lon']-x));report['samples'][name]={k:np.round(v[:,i,j],2).tolist()for k,v in s.items()}
 Path('regional_environment_features_72h.json').write_text(json.dumps(report,indent=2));print(json.dumps(report['samples'],indent=2))
