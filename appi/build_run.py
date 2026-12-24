"""Date-parameterized APPI product builder, validated source receipts.
Local output only; no network except explicitly enabled source acquisition.
"""
from pathlib import Path
from datetime import timedelta
import numpy as np,json,hashlib,re
from manifest import parse,validate_windows,publishable_metadata,VIEWS
from source_plan import source_plan
from acquire_cams import acquire_cams
from concentration import mean24,combine_pm
from who_guidance import LIMITS,compared
from tile_engine import render_grid
from catalog_bridge import merge_fixture
WEATHER_FIELDS=('10u','10v','100u','100v','u','v','tp','sp')
def verify_weather_receipts(receipts,cycle,res,leads):
 d=parse(cycle);actual={}
 for r in receipts:
  k=r.get('param',r.get('key'));h=int(r['lead'])
  if k not in WEATHER_FIELDS or h not in leads:continue
  # Generic acquisition emits metadata; retained legacy receipts use decoded_meta.
  md=r.get('metadata',r.get('decoded_meta'))
  if not isinstance(md,dict) or ('metadata' in r and 'decoded_meta' in r and r['metadata']!=r['decoded_meta']):raise ValueError('invalid or conflicting decoded field metadata')
  if (h,k) in actual:raise ValueError('duplicate field')
  if md['dataDate']!=int(d.strftime('%Y%m%d')) or md['dataTime']!=int(d.strftime('%H%M')) or md['endStep']!=h or md['iDirectionIncrementInDegrees']!=res or md['jDirectionIncrementInDegrees']!=res:raise ValueError('wrong metadata')
  if md['shortName']!=k or not re.fullmatch('[a-f0-9]{64}',r['sha256']):raise ValueError('field receipt')
  if k in ('u','v') and (md['typeOfLevel']!='isobaricInhPa' or md['level']!=500):raise ValueError('wrong wind level')
  if k=='tp' and (md['startStep']!=0 or md['units']!='m' or md['stepType']!='accum'):raise ValueError('rain units/window')
  actual[h,k]=r['sha256']
 if set(actual)!={(h,k)for h in leads for k in WEATHER_FIELDS}:raise ValueError('incomplete IFS receipt')
 return hashlib.sha256(json.dumps(sorted((h,k,v)for(h,k),v in actual.items())).encode()).hexdigest()
def build(ifs_cycle,cams_cycle,cams_arrays,cams_receipts,weather_receipts,out,*,duration=72,output_models=('ecmwf9','ecmwf')):
 if tuple(output_models) not in (('ecmwf9','ecmwf'),('ecmwf',),('ecmwf9',)):raise ValueError('unsupported exact model scope')
 init=parse(ifs_cycle);root=Path(out);root.mkdir(parents=True,exist_ok=True);leads=tuple(range(0,duration+1,6));nd=duration//24
 expected=source_plan(ifs_cycle,cams_cycle,.1,duration=duration)
 if [r['source_url'] for r in cams_receipts]!=expected['cams_object_plan']:raise ValueError('CAMS source URLs mismatch')
 for r,t in zip(cams_receipts,expected['cams']['times']):
  if parse(r['reference_time'])!=parse(cams_cycle) or parse(r['valid_time'])!=parse(t) or not re.fullmatch('[a-f0-9]{64}',r['sha256']):raise ValueError('CAMS source receipt')
 daily=[]
 for day in range(nd):
  sl=slice(day*8,(day+1)*8+1);times=np.arange(0,25,3)
  a={n:mean24(v[sl],times)for n,v in cams_arrays.items() if n not in ('lat','lon')}
  c=combine_pm(a['pm2_5'],a['pm10'])
  g=compared({n:cams_arrays[n][sl] for n in LIMITS},times)
  daily.append({'appiaq24':g['max_guideline_ratio'],'appipm24':c['combined_pm_reference'],'appidust24':a['dust']})
 cat=np.stack([x['appipm24']for x in daily]);streak=np.zeros(cat.shape[1:],int);mx=streak.copy()
 for x in cat:
  streak=np.where(np.isfinite(x)&(x>=3),streak+1,0);mx=np.maximum(streak,mx)
 pm_streak=np.where(np.isfinite(cat).all(axis=0),mx,np.nan)
 entries=[];files={};run=init.strftime('%Y%m%d%H');models={}
 for model,res in [('ecmwf9',.1),('ecmwf',.25)]:
  if model not in output_models:continue
  proof=verify_weather_receipts(weather_receipts[model],ifs_cycle,res,leads);models[model]={'run':run}
  plan=source_plan(ifs_cycle,cams_cycle,res,duration=duration)
  for view,bbox in VIEWS.items():
   for day in range(nd+(1 if duration==72 else 0)):
    if day<nd:
     w=validate_windows(dict(plan['ifs'],times=plan['ifs']['times'][day*4:(day+1)*4+1]),dict(plan['cams'],times=plan['cams']['times'][day*8:(day+1)*8+1]))
     products=daily[day]
    else:w=plan['window'];products={'appiper72':pm_streak}
    w.update(weather_diagnostic_bbox=[43,64,24.5,40] if res==.1 else [-14,80,8,64],verified_weather_receipt_sha256=proof)
    for pid,grid in products.items():
     m=publishable_metadata(model,pid,w,view)
     m['map_native_values']='nearest display of original CAMS 0.4° cells'
     m['weather_diagnostic_available_in_full_view']=view=='iran' or res==.25
     if pid=='appiaq24':m.update(warning_type='WHO maximum individual guidance ratio; not AQI or calibrated health risk',guidance_breakpoints=[1,2,3,5,10])
     if pid=='appiper72':m.update(warning_type='Longest consecutive days with modeled PM reference unhealthy or worse; no severity escalation')
     ts=parse(w['valid_end']).strftime('%Y%m%d%H');f=f'data/nwp/{model}/{run}/{view}/{pid}_{ts}.'+('webp' if view=='me' else 'png')
     m.update(render_grid(grid,pid,cams_arrays['lat'],cams_arrays['lon'],bbox,root/f))
     files[f]=root/f;entries.append(m)
 base={'models':models,'params':[],'items':[],'items_prev':[]}
 catout=merge_fixture(base,entries,files)
 (root/'catalog.json').write_text(json.dumps(catout,ensure_ascii=False,indent=2));(root/'source_receipts.json').write_text(json.dumps({'cams':cams_receipts,'weather_receipts':weather_receipts},indent=2))
 return catout
if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser();p.add_argument('--ifs-cycle',required=True);p.add_argument('--cams-cycle',required=True);p.add_argument('--cams-cache',required=True);p.add_argument('--ifs9-receipt',required=True);p.add_argument('--ifs9-vertical-receipt',required=True);p.add_argument('--wide-receipt',required=True);p.add_argument('--out',required=True);p.add_argument('--offline',action='store_true');a=p.parse_args()
 j9=json.loads(Path(a.ifs9_receipt).read_text());z9=json.loads(Path(a.ifs9_vertical_receipt).read_text())
 j25=json.loads(Path(a.wide_receipt).read_text())
 receipts={'ecmwf9':j9['receipts']+[r for r in z9['receipts'] if r['param']=='sp'],'ecmwf':sum((j25[k] for k in ('new_receipts','reused_receipts','new_sp_receipts','reused_sp_receipts')),[])}
 cams,cr=acquire_cams(a.ifs_cycle,a.cams_cycle,a.cams_cache,allow_network=not a.offline)
 out=build(a.ifs_cycle,a.cams_cycle,cams,cr,receipts,a.out)
 print('built',len(out['items']),'verified APPI items')
