"""Reusable source planning for future ECMWF runs. No network or publishing side effects."""
from datetime import timedelta
from manifest import parse,validate_windows
BASE_CAM='https://openmeteo.s3.amazonaws.com/data_spatial/cams_global'
BASE_IFS='https://data.ecmwf.int/forecasts'
def source_plan(ifs_cycle,cams_cycle,resolution,*,duration=72,step_h=6,start=None):
 init=parse(ifs_cycle);cam=parse(cams_cycle);s=parse(start) if start else init
 if duration not in (24,72) or step_h not in (3,6):raise ValueError('unsupported duration/cadence')
 if resolution not in (.1,.25):raise ValueError('unsupported IFS resolution')
 ifs={'cycle':ifs_cycle,'resolution':resolution,'cadence_h':step_h,'times':[(s+timedelta(hours=h)).isoformat() for h in range(0,duration+1,step_h)]}
 cams={'cycle':cams_cycle,'resolution':.4,'cadence_h':3,'times':[(s+timedelta(hours=h)).isoformat() for h in range(0,duration+1,3)]}
 w=validate_windows(ifs,cams,duration_h=duration)
 # IFS 0p1/0p25 split pressure/surface index is confirmed for open-data 0p1; official 0p25 uses combined index.
 prefix=f'{BASE_IFS}/{init:%Y%m%d}/{init:%H}z/ifs/'+('0p1' if resolution==.1 else '0p25')+f'/oper/{init:%Y%m%d%H}0000'
 result=[]
 for ts in ifs['times']:
    lead=int((parse(ts)-init).total_seconds()/3600)
    base=prefix+f'-{lead}h-oper-fc'
    if resolution==.1:result.append({'lead':lead,'sfc_index':base+'-sfc.index','pl_index':base+'-pl.index'})
    else:result.append({'lead':lead,'index':base+'.index'})
 cam_base=f'{BASE_CAM}/{cam:%Y/%m/%d/%H%M}Z'
 campaths=[cam_base+'/'+parse(ts).strftime('%Y-%m-%dT%H%M.om') for ts in cams['times']]
 return dict(window=w,ifs=ifs,cams=cams,ifs_index_plan=result,cams_object_plan=campaths)
