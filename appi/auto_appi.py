"""Reusable local APPI producer from actual inputs, no default network publishing.
Source acquisition may download only ECMWF IFS/CAMS public objects. Store raw
in runner scratch, not host. Invoke as separate bounded step within IFS workflow.
"""
import argparse,base64,gzip,hashlib,json,zipfile
from pathlib import Path
from datetime import timedelta
import numpy as np
from manifest import parse
from acquire_cams import acquire_cams
from acquire_ifs import acquire_ifs
from build_run import build
from regional_pipeline import weather_diagnostics,directional_model_orography
from who_guidance import compared,LIMITS
from concentration import mean24,combine_pm
from publish_local import publish_fixture
from environment_features import environment_features

def native_pack(a,scale,*,compress=False):
 a=np.asarray(a,float);good=np.isfinite(a);q=np.where(good,np.rint(np.where(good,a,0)*scale),0)
 m=np.max(abs(q));dtype='<i2' if m<32767 else '<i4';sentinel=-32768 if dtype=='<i2' else -2147483648
 arr=np.where(good,q,sentinel).astype(dtype)
 raw=arr.tobytes();packed=raw;codec=None
 if not 0<len(raw)<=2_000_000:raise ValueError('native packed field exceeds reader decode bound')
 if compress:
  c=gzip.compress(raw,mtime=0)
  # Keep legacy raw format when compression is not worthwhile.
  if len(c)<len(raw):packed=c;codec='gzip'
 result={'shape':list(arr.shape),'scale':scale,'bytes_per_value':arr.dtype.itemsize,'sentinel':sentinel,'base64':base64.b64encode(packed).decode()}
 if codec:result['codec']=codec
 return result
def diagnostics_bundle(path,ifs_cycle,cams_cycle,cams,weather,static,*,compress_native=False):
 path=Path(path);path.mkdir(parents=True,exist_ok=True);ix={};init=parse(ifs_cycle)
 start=init.isoformat();end=(init+timedelta(hours=72)).isoformat()
 def write(key,source,cycle,res,d,fields,lat='lat',lon='lon',static_src=False):
  out={'source':source,'cycle':cycle,'valid_start':None if static_src else start,'valid_end':None if static_src else end,'resolution':res,
       'lat':d[lat].tolist(),'lon':d[lon].tolist(),'fields':{k:native_pack(d[v],q,compress=compress_native)for k,(v,q) in fields.items()}}
  raw=json.dumps(out,separators=(',',':')).encode()
  if len(raw)>8_000_000:raise ValueError('diagnostics exceeds host and viewer 8 MB asset cap')
  sha=hashlib.sha256(raw).hexdigest()
  name=f'diagnostics-{key}-{init:%Y%m%d%H}-{sha[:12]}.json'
  (path/name).write_bytes(raw);ix[key]={k:out[k]for k in ('source','cycle','valid_start','valid_end','resolution')};ix[key].update(url='./'+name,sha256=sha,bytes=len(raw))
 # Daily pollutant and persistent reference arrays.
 daily=[]
 for day in range(3):
  sl=slice(day*8,(day+1)*8+1);h=np.arange(0,25,3)
  a={k:mean24(cams[k][sl],h)for k in cams if k not in ('lat','lon')}
  ref=combine_pm(a['pm2_5'],a['pm10'])
  g=compared({k:cams[k][sl]for k in LIMITS},h)
  daily.append(dict(a,category=ref['combined_pm_reference'],who_max_ratio=g['max_guideline_ratio'],who_count=g['exceedance_count'],ozone_8h_approx=g['fields']['ozone']))
 cats=np.stack([d['category']for d in daily]);cur=np.zeros(cats.shape[1:],int);mx=cur.copy()
 for c in cats:cur=np.where(np.isfinite(c)&(c>=3),cur+1,0);mx=np.maximum(mx,cur)
 d={k:np.stack([x[k]for x in daily])for k in daily[0]};d.update(lat=cams['lat'],lon=cams['lon'],pm_streak=np.where(np.isfinite(cats).all(axis=0),mx,np.nan))
 write('cams','CAMS',cams_cycle,.4,d,{'pm25':('pm2_5',10),'pm10':('pm10',10),'dust':('dust',10),'co':('carbon_monoxide',1),'no2':('nitrogen_dioxide',10),'so2':('sulphur_dioxide',10),'o3_8h':('ozone_8h_approx',10),'who_ratio':('who_max_ratio',100),'pm_category':('category',1),'who_count':('who_count',1),'pm_streak':('pm_streak',1)})
 for k,res,model in [('iran',.1,'ecmwf9'),('wide',.25,'ecmwf')]:
  if model not in weather:continue
  write(k,'IFS',ifs_cycle,res,weather[model],{'wind10':('mean10',100),'wind100':('mean100',100),'rain':('rain24',10),'stable_hours':('stable_hours',1),'stable_known':('stable_known_hours',1),'inversion_hours':('inversion_hours',1),'inversion_known':('inversion_known_hours',1),'relief':('downstream_relief_mean_m',1),'relief_known':('downstream_relief_known_h',1),'t2_mean':('t2_mean_c',10),'rh_mean':('rh_mean_pct',10),'msl_gradient':('mean_msl_gradient_hpa100km',100),'soil_moisture':('soil_layer1_mean_pct',100),'snow_water':('snow_water_max_mm',10),'rain_rate':('max_sampled_6h_rain_rate',100)})
 p=np.load(Path(static)/'worldpop_iran_2026_grid_01.npz')
 write('population','WorldPop','2026',.1,p,{'population':('population_people',1)},lat='latitude',lon='longitude',static_src=True)
 (path/'diagnostics-index.mjs').write_text('export const diagnosticsIndex='+json.dumps(ix,separators=(',',':'))+';\n')
 return ix

def transfer_zip(stage,out):
 stage=Path(stage);cat=json.loads((stage/'data/appi/catalog.json').read_text())
 with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
  z.writestr('catalog.json',json.dumps(cat,ensure_ascii=False,separators=(',',':')))
  names=set()
  for row in cat['items']:
   names.add(row['f']);names.update(q['url']for q in row['appi']['diagnostic_assets'].values())
  for n in sorted(names):z.write(stage/n,n)
 return {'bytes':Path(out).stat().st_size,'sha256':hashlib.sha256(Path(out).read_bytes()).hexdigest(),'entries':len(names)}
def auto_build(ifs_cycle,cams_cycle,scratch,out,static,*,allow_network=True,compress_native=False,output_models=('ecmwf9','ecmwf'),ifs_fetch_workers=1):
 if tuple(output_models) not in (('ecmwf9','ecmwf'),('ecmwf',),('ecmwf9',)):raise ValueError('unsupported exact model scope')
 init=parse(ifs_cycle);scratch=Path(scratch);out=Path(out);static=Path(static)
 scratch.mkdir(parents=True,exist_ok=True);out.mkdir(parents=True,exist_ok=True)
 proof=json.loads((static/'provenance.json').read_text())
 for k,name in [('terrain','iran_directional_terrain.npz'),('population','worldpop_iran_2026_grid_01.npz')]:
  if hashlib.sha256((static/name).read_bytes()).hexdigest()!=proof[k]['sha256']:raise ValueError('static feature identity mismatch')
 cams,cr=acquire_cams(ifs_cycle,cams_cycle,scratch/('cams-'+parse(cams_cycle).strftime('%Y%m%d%H')),allow_network=allow_network)
 weather={};receipts={}
 for model,res in [('ecmwf9',.1),('ecmwf',.25)]:
  if model=='ecmwf9' and 'ecmwf9' not in output_models:continue
  a,receipt=acquire_ifs(ifs_cycle,cams_cycle,res,scratch/model/'raw',scratch/model/'index',duration=72,include_vertical=True,include_environment=True,allow_network=allow_network,fetch_workers=ifs_fetch_workers)
  receipts[model]=receipt
  if res==.1:
   t=np.load(static/'iran_directional_terrain.npz')
   assert np.array_equal(t['lat'],a['lat'])and np.array_equal(t['lon'],a['lon'])
   sectors=t['sector_p90_relief_m']
  else:sectors=directional_model_orography(a['lat'],a['lon'],a['fields'][0,'z'])
  weather[model]=weather_diagnostics(a,ifs_cycle,range(0,73,6),sectors)
  def fld(n):return np.stack([a['fields'][h,n]for h in range(0,73,6)])
  weather[model].update(environment_features(a['lat'],a['lon'],fld('2t'),fld('2d'),fld('msl'),fld('vsw'),fld('sd'),a['fields'][0,'lsm'],fld('tp')))
  np.savez_compressed(out/(model+'_weather.npz'),**weather[model])
 cat=build(ifs_cycle,cams_cycle,cams,cr,receipts,out/'tile_fixture',output_models=output_models)
 ix=diagnostics_bundle(out/'diagnostics',ifs_cycle,cams_cycle,cams,weather,static,compress_native=compress_native)
 # Local stage uses base catalog fixture only. Server endpoint revalidates real active base run.
 stage=out/'stage';(stage/'data').mkdir(parents=True,exist_ok=True)
 base={'models':{m:{'run':init.strftime('%Y%m%d%H')}for m in ('ecmwf9','ecmwf')},'params':[],'scales':{},'items':[],'items_prev':[]}
 (stage/'data/manifest.json').write_text(json.dumps(base))
 p=publish_fixture(stage,out/'tile_fixture',diagnostics_dir=out/'diagnostics')
 rep=transfer_zip(stage,out/'appi_transfer.zip')
 print(json.dumps({'stage':p,'transfer':rep,'not_published':True},indent=2))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--ifs-cycle',required=True);p.add_argument('--cams-cycle',required=True);p.add_argument('--scratch',required=True);p.add_argument('--out',required=True);p.add_argument('--static',default='static');p.add_argument('--offline',action='store_true');p.add_argument('--compress-native',action='store_true');p.add_argument('--ifs-fetch-workers',type=int,choices=(1,2),default=1);p.add_argument('--output-model',choices=('both','ecmwf','ecmwf9'),default='both');a=p.parse_args()
 auto_build(a.ifs_cycle,a.cams_cycle,a.scratch,a.out,a.static,allow_network=not a.offline,compress_native=a.compress_native,ifs_fetch_workers=a.ifs_fetch_workers,output_models=('ecmwf9','ecmwf') if a.output_model=='both' else (a.output_model,))
